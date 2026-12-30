"""
Unit Test Suite for PISI (Predictive Instant Settlement Intelligence)
"""
import unittest
import sys
import os
from datetime import datetime, timedelta

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.ingestion.error_stream import ErrorStreamIngestor
from src.ingestion.capture_stream import CaptureStreamIngestor
from src.features.bank_vitality import BankVitalityEngine
from src.models.downtime_classifier import DowntimeClassifier, DurationPredictor
from src.decision.pisi_engine import PISIDecisionEngine
from src.decision.bridge_key_id import BridgeKeyIDSystem
from src.execution.instant_settlement import InstantSettlementExecutor, MerchantNotifier
from tests.fixtures.synthetic_data import SyntheticDataGenerator


class TestBankVitalityEngine(unittest.TestCase):
    def setUp(self):
        self.error_stream = ErrorStreamIngestor()
        self.vitality = BankVitalityEngine(error_stream=self.error_stream)
        self.sim_time = datetime(2026, 8, 22, 2, 30, 0)

    def test_healthy_bank_score(self):
        score = self.vitality.compute_composite_health('SBI', self.sim_time)
        self.assertGreaterEqual(score['composite_health'], 80.0)
        self.assertEqual(score['status'], 'healthy')

    def test_degraded_bank_score(self):
        for _ in range(15):
            self.vitality.ingest_error('HDFC', 'CBS_TIMEOUT', self.sim_time, 2499.0, 'gateway')
        score = self.vitality.compute_composite_health('HDFC', self.sim_time)
        self.assertLess(score['composite_health'], 90.0)


class TestPISIDecisionEngine(unittest.TestCase):
    def setUp(self):
        self.error_stream = ErrorStreamIngestor()
        self.vitality = BankVitalityEngine(error_stream=self.error_stream)
        self.classifier = DowntimeClassifier()
        self.duration_predictor = DurationPredictor()
        self.pisi = PISIDecisionEngine(
            self.vitality, self.classifier, self.duration_predictor, corporate_capital=50_000_000.00
        )
        self.sim_time = datetime(2026, 8, 22, 2, 30, 0)

    def test_standby_decision(self):
        captures = [
            {'tx_id': 'tx_1', 'order_id': 'ord_1', 'amount': 1000.0,
             'settlement_path_bank': 'ICICI', 'merchant_bank': 'HDFC', 'captured_at': self.sim_time.isoformat()}
        ]
        decision = self.pisi.evaluate_leg_a('ICICI', captures, self.sim_time)
        self.assertEqual(decision['decision'], 'STANDBY')

    def test_activate_decision(self):
        gen = SyntheticDataGenerator(seed=42)
        error_events = gen.generate_sbi_outage_error_stream(start_time=self.sim_time)
        for e in error_events:
            self.vitality.ingest_error(e['bank_code'], e['error_type'], e['timestamp'], e['amount'], e['error_source'])
        
        captures = gen.generate_reconciled_sbi_scenario(count=10, avg_amount=2000.0, start_time=self.sim_time)
        decision = self.pisi.evaluate_leg_a('SBI', captures, self.sim_time)
        self.assertIn(decision['decision'], ['ACTIVATE', 'MONITOR'])


class TestBridgeKeyIDSystem(unittest.TestCase):
    def setUp(self):
        self.bridge_system = BridgeKeyIDSystem()

    def test_bridge_record_creation_and_closing(self):
        tx = {
            'tx_id': 'tx_test_001',
            'order_id': 'ord_test_001',
            'amount': 5000.0,
            'settlement_path_bank': 'SBI',
            'merchant_bank': 'HDFC'
        }
        decision = {
            'decision_id': 'dec_test_001',
            'decision': 'ACTIVATE',
            'confidence': 0.95,
            'bridge_fee_rate': 0.001
        }
        record = self.bridge_system.create_bridge_record(tx, decision, vitality_score=30.0, confidence=0.95)
        self.assertIn('BRIDGE-SBI-', record['bridge_id'])
        self.assertEqual(len(record['audit_hash_sha256']), 64)
        self.assertEqual(record['status'], 'ACTIVE')

        closed_record = self.bridge_system.close_bridge_record(record['bridge_id'], standard_settlement_arrived=True)
        self.assertEqual(closed_record['status'], 'CLOSED')

    def test_hash_chain_links_and_verifies(self):
        """Two records chain together and the chain verifies clean."""
        for i in range(3):
            tx = {'tx_id': f'tx_{i}', 'amount': 1000.0 + i, 'settlement_path_bank': 'SBI',
                  'merchant_bank': 'HDFC', 'captured_at': datetime.now().isoformat()}
            self.bridge_system.create_bridge_record(tx, {'decision': 'ACTIVATE'})
        self.assertTrue(self.bridge_system.verify_hash_chain())

    def test_tamper_is_detected(self):
        """Mutating a hashed field after the fact must break verification."""
        tx = {'tx_id': 'tx_tamper', 'amount': 1000.0, 'settlement_path_bank': 'SBI',
              'merchant_bank': 'HDFC', 'captured_at': datetime.now().isoformat()}
        rec = self.bridge_system.create_bridge_record(tx, {'decision': 'ACTIVATE'})
        self.assertTrue(self.bridge_system.verify_hash_chain())
        # Tamper: change the recorded amount after the digest was computed
        self.bridge_system.bridge_records[rec['bridge_id']]['transaction_amount'] = 999999.0
        self.assertFalse(self.bridge_system.verify_hash_chain())

    def test_books_balance(self):
        """Double-entry ledger balances at creation and after close."""
        tx = {'tx_id': 'tx_bal', 'amount': 5000.0, 'settlement_path_bank': 'SBI',
              'merchant_bank': 'HDFC', 'captured_at': datetime.now().isoformat()}
        rec = self.bridge_system.create_bridge_record(tx, {'decision': 'ACTIVATE'})
        self.assertTrue(self.bridge_system.books_balanced())
        self.bridge_system.close_bridge_record(rec['bridge_id'])
        self.assertTrue(self.bridge_system.books_balanced())


class TestSafetyGates(unittest.TestCase):
    def setUp(self):
        self.vitality = BankVitalityEngine()
        self.engine = PISIDecisionEngine(self.vitality)

    def test_per_transaction_cap_excludes_large_tx(self):
        """A capture above the Rs 50,000 per-transaction cap is excluded."""
        payments = [{'tx_id': 'big', 'amount': 90000.0}, {'tx_id': 'ok', 'amount': 2499.0}]
        res = self.engine.settlement_gate.evaluate_settlement_batch(
            'SBI', vitality_score=34.0, confidence=0.91, pending_payments=payments
        )
        self.assertEqual(res['excluded_by_safety_gates'], 1)
        self.assertEqual(res['decision'], 'ACTIVATE')

    def _activate(self, bank, payments):
        res = self.engine.settlement_gate.evaluate_settlement_batch(
            bank, vitality_score=34.0, confidence=0.91, pending_payments=payments
        )
        for tx in self.engine.protectable(payments):
            self.engine.activate_bridge_protection(tx, res, f"BR-{tx['tx_id']}")
        return res

    def test_execution_never_advances_a_capture_over_the_cap(self):
        """The cap holds at execution, not just in the decision summary."""
        payments = [{'tx_id': 'big', 'amount': 90000.0, 'settlement_path_bank': 'SBI'},
                    {'tx_id': 'ok', 'amount': 2499.0, 'settlement_path_bank': 'SBI'}]
        self._activate('SBI', payments)
        protected = {b['tx_id'] for b in self.engine.settlement_gate.active_bridges.values()}
        self.assertEqual(protected, {'ok'})
        with self.assertRaises(ValueError):
            self.engine.activate_bridge_protection(payments[0], {'decision_id': 'x'}, 'BR-forced')

    def test_capital_cap_is_never_exceeded(self):
        gate = self.engine.settlement_gate
        gate.deployed_capital = gate.deployable_cap - 3000.0
        payments = [{'tx_id': f't{i}', 'amount': 2000.0, 'settlement_path_bank': 'SBI'} for i in range(3)]
        chosen = self.engine.protectable(payments)
        self.assertEqual(len(chosen), 1)
        self.assertLessEqual(gate.deployed_capital + sum(t['amount'] for t in chosen), gate.deployable_cap)

    def test_concurrency_counts_incidents_not_payments(self):
        """One incident may protect many payments; the 11th open incident is refused."""
        gate = self.engine.settlement_gate
        many = [{'tx_id': f'a{i}', 'amount': 1000.0, 'settlement_path_bank': 'SBI'} for i in range(25)]
        first = self._activate('SBI', many)
        self.assertEqual(first['decision'], 'ACTIVATE')
        self.assertEqual(len(gate.active_bridges), 25)
        for n in range(gate.max_concurrent - 1):
            self._activate('SBI', [{'tx_id': f'i{n}', 'amount': 1000.0, 'settlement_path_bank': 'SBI'}])
        blocked = gate.evaluate_settlement_batch('SBI', 34.0, 0.91, [{'tx_id': 'late', 'amount': 1000.0}])
        self.assertEqual(blocked['decision'], 'STANDBY')
        self.assertEqual(blocked['active_concurrent_incidents'], gate.max_concurrent)

    def test_decision_ids_are_unique(self):
        gate = self.engine.settlement_gate
        ids = {gate.evaluate_settlement_batch('SBI', 34.0, 0.91, [])['decision_id'] for _ in range(50)}
        self.assertEqual(len(ids), 50)

    def test_bridge_record_carries_the_real_prediction(self):
        """No hardcoded 34.0 / 0.91 in the audit record."""
        bridges = BridgeKeyIDSystem()
        decision = {'decision_id': 'd', 'vitality_score': 41.5, 'confidence': 0.77}
        rec = bridges.create_bridge_record(
            {'tx_id': 'tx_1', 'amount': 1000.0, 'settlement_path_bank': 'ICICI'}, decision
        )
        self.assertEqual(rec['predicted_bank_health'], 41.5)
        self.assertEqual(rec['prediction_confidence'], 0.77)


if __name__ == '__main__':
    unittest.main()
