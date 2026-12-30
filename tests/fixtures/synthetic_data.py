"""
Synthetic Data Generator
Generates dual streams (captures and errors), the reconciled 312-tx SBI scenario,
and 100-incident batches with ground-truth labels for batch evaluation.
Track 3: AI Revenue Recovery
"""
import random
from datetime import datetime, timedelta

class SyntheticDataGenerator:
    def __init__(self, seed=42):
        self.seed = seed
        self.rng = random.Random(seed)
        self.banks = {
            'SBI':   {'base_health': 78, 'maintenance_windows': [(2, 4), (14, 15)], 'failure_spike_prob': 0.12},
            'HDFC':  {'base_health': 92, 'maintenance_windows': [(2, 4)],           'failure_spike_prob': 0.05},
            'ICICI': {'base_health': 88, 'maintenance_windows': [(1, 3)],           'failure_spike_prob': 0.06},
            'AXIS':  {'base_health': 82, 'maintenance_windows': [(3, 5)],           'failure_spike_prob': 0.08},
            'KOTAK': {'base_health': 85, 'maintenance_windows': [(1, 2)],           'failure_spike_prob': 0.07},
            'PNB':   {'base_health': 70, 'maintenance_windows': [(9, 11)],          'failure_spike_prob': 0.15},
        }
        self.merchants = [f"M-{1000+i}" for i in range(50)]
        self.methods = ['upi', 'card', 'netbanking']

    # ------------------------------------------------------------------
    # 312-tx reconciled SBI scenario
    # ------------------------------------------------------------------

    def generate_reconciled_sbi_scenario(self, count=312, avg_amount=2499.0, start_time=None):
        """
        Generates the single reconciled benchmark scenario:
        312 captured payments pending settlement on SBI, average ~2499.
        """
        if start_time is None:
            start_time = datetime(2026, 8, 22, 2, 30, 0)

        captures = []
        for i in range(count):
            noise = self.rng.randint(-150, 150)
            amount = round(float(avg_amount + noise), 2)
            merchant = self.rng.choice(self.merchants)
            m_bank = self.rng.choice(['HDFC', 'ICICI', 'AXIS', 'KOTAK'])
            minute = self.rng.randint(0, 59)
            tx_time = start_time + timedelta(minutes=minute)

            tx = {
                'tx_id': f"tx_sbi_{i+1:04d}",
                'order_id': f"order_sbi_{i+1:04d}",
                'amount': amount,
                'method': self.rng.choice(self.methods),
                'settlement_path_bank': 'SBI',
                'merchant_bank': m_bank,
                'merchant_id': merchant,
                'status': 'captured_pending_settlement',
                'captured_at': tx_time.isoformat(),
                'expected_settlement_hours': 48,
                'pisi_protected': False
            }
            captures.append(tx)

        return captures

    def generate_sbi_outage_error_stream(self, start_time=None):
        """Generates the telemetry error stream for the SBI degradation demo."""
        if start_time is None:
            start_time = datetime(2026, 8, 22, 2, 30, 0)

        errors = []
        for i in range(4):
            errors.append({
                'bank_code': 'SBI',
                'error_type': 'gateway_technical_error',
                'error_code': 'gateway_technical_error',
                'error_source': 'gateway',
                'amount': 2499.0,
                'timestamp': (start_time - timedelta(minutes=35 - i*8)).isoformat()
            })

        for i in range(8):
            errors.append({
                'bank_code': 'SBI',
                'error_type': 'bank_technical_error',
                'error_code': 'bank_technical_error',
                'error_source': 'issuing_bank',
                'amount': 2499.0,
                'timestamp': (start_time - timedelta(minutes=20 - i*2)).isoformat()
            })

        return errors

    # ------------------------------------------------------------------
    # Raw-telemetry incidents for the REAL-ENGINE batch evaluation
    # ------------------------------------------------------------------

    def generate_engine_incidents(self, num_incidents=1000, base_rate=0.17):
        """
        Generate independent incidents as **raw telemetry** (error events +
        captured payments) plus a ground-truth label — NOT a pre-baked confidence.

        Each incident is meant to be replayed through the real pipeline
        (BankVitalityEngine -> DowntimeClassifier -> PISIDecisionEngine). The
        engine decides ACTIVATE/STANDBY on its own; whether that matches
        ``actual_risk`` is what batch_eval measures. This makes precision/recall
        genuine engine metrics rather than a property of the generator.

        Ground truth:
          actual_risk = True  -> a real settlement-path degradation was injected
                                 (error surge, often a maintenance window, and a
                                  settlement delay), with variable severity so
                                  borderline cases can legitimately be missed.
          actual_risk = False -> normal operation; occasionally a transient
                                 gateway-only spike that a good model should NOT
                                 escalate (but might — a real false-positive risk).
        """
        bank_list = list(self.banks.keys())
        base_time = datetime(2026, 8, 1, 0, 0, 0)
        incidents = []

        for i in range(num_incidents):
            bank = self.rng.choice(bank_list)
            spike_prob = self.banks[bank]['failure_spike_prob']
            windows = self.banks[bank]['maintenance_windows']

            genuine = self.rng.random() < base_rate

            if genuine:
                # Bias genuine incidents toward maintenance windows when the bank has one
                if windows and self.rng.random() < 0.55:
                    start, end = self.rng.choice(windows)
                    hour = start
                else:
                    hour = self.rng.randint(0, 23)
            else:
                hour = self.rng.randint(0, 23)

            day_offset = self.rng.randint(0, 20)
            now = base_time + timedelta(days=day_offset, hours=hour, minutes=self.rng.randint(0, 59))

            errors = []
            settlement = None

            if genuine:
                # severity spectrum: some strong, some borderline (harder to catch)
                severity = self.rng.random()
                if severity > 0.35:
                    n_bank_err = self.rng.randint(9, 20)     # strong core-banking failure
                    settle_delay = self.rng.uniform(18, 40)
                else:
                    n_bank_err = self.rng.randint(5, 8)      # borderline
                    settle_delay = self.rng.uniform(6, 16)
                # leading gateway timeouts before core failure
                for _ in range(self.rng.randint(2, 6)):
                    errors.append({
                        'error_type': 'gateway_technical_error', 'error_source': 'gateway',
                        'amount': self.rng.uniform(1500, 6000),
                        'timestamp': (now - timedelta(minutes=self.rng.randint(20, 45))).isoformat(),
                    })
                for _ in range(n_bank_err):
                    errors.append({
                        'error_type': 'bank_technical_error', 'error_source': 'issuing_bank',
                        'amount': self.rng.uniform(1500, 8000),
                        'timestamp': (now - timedelta(minutes=self.rng.randint(0, 55))).isoformat(),
                    })
                settlement = {'expected_hours': 48, 'actual_hours': 48 + settle_delay,
                              'timestamp': (now - timedelta(hours=1)).isoformat()}
            else:
                # normal: light noise; occasional transient gateway-only spike (false-alarm bait)
                transient = self.rng.random() < spike_prob
                n_noise = self.rng.randint(6, 10) if transient else self.rng.randint(0, 3)
                for _ in range(n_noise):
                    errors.append({
                        'error_type': 'gateway_technical_error', 'error_source': 'gateway',
                        'amount': self.rng.uniform(1000, 4000),
                        'timestamp': (now - timedelta(minutes=self.rng.randint(0, 55))).isoformat(),
                    })

            # Captured payments pending settlement on this bank (the exposure at risk)
            n_caps = self.rng.randint(40, 260)
            captures = []
            for c in range(n_caps):
                amt = round(self.rng.uniform(800, 6500), 2)
                captures.append({
                    'tx_id': f"tx_{i:04d}_{c:04d}",
                    'order_id': f"ord_{i:04d}_{c:04d}",
                    'amount': amt,
                    'settlement_path_bank': bank,
                    'merchant_bank': self.rng.choice(['HDFC', 'ICICI', 'AXIS', 'KOTAK']),
                    'merchant_id': self.rng.choice(self.merchants),
                    'method': self.rng.choice(self.methods),
                    'captured_at': (now - timedelta(minutes=self.rng.randint(0, 120))).isoformat(),
                })

            incidents.append({
                'incident_id': f"INC-{i+1:04d}",
                'bank_code': bank,
                'now': now.isoformat(),
                'actual_risk': genuine,
                'errors': errors,
                'settlement': settlement,
                'captures': captures,
                'volume': round(sum(c['amount'] for c in captures), 2),
            })

        return incidents
