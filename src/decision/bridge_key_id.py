"""
Bridge Key ID System — Immutable Audit Trail & Tamper-Evident Hash Chain · v2.1
Generates full 64-character SHA-256 digests and maintains a double-entry ledger
that actually balances, with cryptographic hash chaining that is actually verified.
Track 3: AI Revenue Recovery

Double-entry model (balances at every state — total debits == total credits):

  CREATION (advance funded from corporate pool)
    Debit  SETTLEMENT_RECEIVABLE_<bank>   = amount        (bank owes us at T+1/T+2)
    Credit CORPORATE_CAPITAL_POOL         = amount - fee  (cash advanced to merchant)
    Credit PISI_FEE_REVENUE               = fee           (retained bridge fee)

  CLOSE (standard settlement arrives, receivable collected)
    Debit  CORPORATE_CAPITAL_POOL         = amount        (cash restored)
    Credit SETTLEMENT_RECEIVABLE_<bank>   = amount        (receivable cleared)
"""
import sys
import os
import json
import hashlib
from datetime import datetime

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

GENESIS_HASH = "0" * 64


class BridgeKeyIDGenerator:
    @staticmethod
    def generate_bridge_id(bank_code, timestamp=None, suffix=None):
        if timestamp is None:
            ts_str = datetime.now().strftime('%Y%m%d%H%M%S')
        elif isinstance(timestamp, str):
            ts_str = timestamp.replace('-', '').replace(':', '').replace('T', '')[:14]
        else:
            ts_str = timestamp.strftime('%Y%m%d%H%M%S')

        if not suffix:
            suffix = hashlib.sha256(f"{bank_code}{ts_str}".encode()).hexdigest()[:6]
        return f"BRIDGE-{bank_code}-{ts_str}-{suffix}"

    @staticmethod
    def compute_sha256_audit_hash(bridge_id, tx_id, bank, amount, timestamp, prev_hash=GENESIS_HASH):
        """
        Computes an authentic 64-character SHA-256 digest linked to the previous
        hash in the chain for tamper-evident cryptographic verification.

        The exact same field ordering and formatting is used at creation time and
        at verification time, so any post-hoc mutation of a hashed field changes
        the recomputed digest and breaks verification.
        """
        payload = f"{prev_hash}|{bridge_id}|{tx_id}|{bank}|{float(amount):.2f}|{str(timestamp)}"
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()


class BridgeKeyIDSystem:
    def __init__(self):
        self.ledger = []
        self.bridge_records = {}
        self.chain_order = []          # bridge_ids in creation order (the hash chain sequence)
        self.last_hash = GENESIS_HASH  # Genesis hash

    def create_bridge_record(self, tx, decision_result, vitality_score=None, confidence=None):
        """
        Create an immutable Bridge Key ID record with cryptographic hash chaining
        and a balancing double-entry booking.

        Health and confidence default to the values the decision was made on, so
        the audit record always reflects the real prediction.
        """
        if vitality_score is None:
            vitality_score = decision_result.get('vitality_score', 0.0)
        if confidence is None:
            confidence = decision_result.get('confidence', 0.0)
        tx_id = tx['tx_id']
        settlement_bank = tx.get('settlement_path_bank', tx.get('merchant_bank', 'SBI'))
        merchant_bank = tx.get('merchant_bank', 'HDFC')
        amount = float(tx['amount'])
        fee_rate = 0.0010  # 0.10%
        bridge_fee = round(amount * fee_rate, 2)
        instant_settlement_amount = round(amount - bridge_fee, 2)

        timestamp_str = tx.get('captured_at', datetime.now().isoformat())
        if isinstance(timestamp_str, datetime):
            timestamp_str = timestamp_str.isoformat()

        # Suffix is derived from the tx_id (not just bank+second) so two captures
        # on the same bank within the same second get distinct Bridge IDs.
        uniq_suffix = hashlib.sha256(
            f"{tx_id}|{settlement_bank}|{timestamp_str}".encode()
        ).hexdigest()[:6]
        bridge_id = BridgeKeyIDGenerator.generate_bridge_id(settlement_bank, timestamp_str, suffix=uniq_suffix)
        # Extremely unlikely 6-hex collision guard — keep every record addressable.
        _n = 1
        while bridge_id in self.bridge_records:
            bridge_id = BridgeKeyIDGenerator.generate_bridge_id(
                settlement_bank, timestamp_str, suffix=f"{uniq_suffix}{_n}"
            )
            _n += 1

        # Hash chain computation over the exact fields we persist for verification
        prev_hash = self.last_hash
        audit_hash = BridgeKeyIDGenerator.compute_sha256_audit_hash(
            bridge_id, tx_id, settlement_bank, amount, timestamp_str, prev_hash=prev_hash
        )
        self.last_hash = audit_hash

        explanation = (
            f"{tx_id} was already captured. Because {settlement_bank}'s settlement-path health "
            f"was predicted to drop to {vitality_score} ({confidence:.0%} confidence), "
            f"Razorpay pre-approved instant settlement instead of the standard T+1/T+2 cycle. "
            f"Bridge fee: Rs {bridge_fee:.2f} (0.10%)."
        )

        record = {
            "bridge_id": bridge_id,
            "original_transaction_id": tx_id,
            "order_id": tx.get('order_id', 'N/A'),
            "settlement_path_bank": settlement_bank,
            "merchant_bank": merchant_bank,
            "merchant_id": tx.get('merchant_id', 'M-1000'),
            "transaction_amount": amount,
            "bridge_fee": bridge_fee,
            "instant_settlement_amount": instant_settlement_amount,
            "predicted_bank_health": float(vitality_score),
            "prediction_confidence": float(confidence),
            "status": "ACTIVE",
            "prev_hash": prev_hash,
            "audit_hash_sha256": audit_hash,
            # The exact timestamp string that was hashed — persisted so verification
            # recomputes the identical digest (not a different runtime timestamp).
            "hash_timestamp": timestamp_str,
            "explanation": explanation,
            "activated_at": datetime.now().isoformat(),
            "audit_entries": []
        }

        # Double-entry: CREATION (balances — debit == credit)
        entry1 = {
            'entry_id': f"{bridge_id}-CREATION-RECEIVABLE",
            'type': 'CREATION',
            'account': f"SETTLEMENT_RECEIVABLE_{settlement_bank}",
            'debit': amount,
            'credit': 0.0,
            'timestamp': datetime.now().isoformat()
        }
        entry2 = {
            'entry_id': f"{bridge_id}-CREATION-ADVANCE",
            'type': 'CREATION',
            'account': 'CORPORATE_CAPITAL_POOL',
            'debit': 0.0,
            'credit': instant_settlement_amount,
            'timestamp': datetime.now().isoformat()
        }
        entry3 = {
            'entry_id': f"{bridge_id}-FEE_REVENUE",
            'type': 'FEE_REVENUE',
            'account': 'PISI_FEE_REVENUE',
            'debit': 0.0,
            'credit': bridge_fee,
            'timestamp': datetime.now().isoformat()
        }
        record['audit_entries'].extend([entry1, entry2, entry3])
        self.ledger.extend([entry1, entry2, entry3])

        self.bridge_records[bridge_id] = record
        self.chain_order.append(bridge_id)
        return record

    def close_bridge_record(self, bridge_id, standard_settlement_arrived=True):
        """
        Close a bridge on arrival of standard settlement, collecting the receivable.
        The closing entries keep total debits == total credits.
        """
        if bridge_id not in self.bridge_records:
            return None

        record = self.bridge_records[bridge_id]
        if record['status'] == 'CLOSED':
            return record

        record['status'] = 'CLOSED'
        record['closed_at'] = datetime.now().isoformat()

        amount = record['transaction_amount']

        # REPLENISHMENT: bank settles, receivable collected, cash restored (balances)
        entry4 = {
            'entry_id': f"{bridge_id}-REPLENISHMENT-CASH",
            'type': 'REPLENISHMENT',
            'account': 'CORPORATE_CAPITAL_POOL',
            'debit': amount,
            'credit': 0.0,
            'timestamp': datetime.now().isoformat()
        }
        entry5 = {
            'entry_id': f"{bridge_id}-REPLENISHMENT-RECEIVABLE",
            'type': 'REPLENISHMENT',
            'account': f"SETTLEMENT_RECEIVABLE_{record['settlement_path_bank']}",
            'debit': 0.0,
            'credit': amount,
            'timestamp': datetime.now().isoformat()
        }
        record['audit_entries'].extend([entry4, entry5])
        self.ledger.extend([entry4, entry5])

        record['books_balanced'] = self.books_balanced()
        return record

    def books_balanced(self, tol=0.01):
        """
        Real reconciliation: total debits must equal total credits across the ledger.
        Returns True only when the books actually balance.
        """
        total_debit = sum(e['debit'] for e in self.ledger)
        total_credit = sum(e['credit'] for e in self.ledger)
        return abs(total_debit - total_credit) < tol

    def verify_hash_chain(self):
        """
        Genuinely verify the tamper-evident chain. Walks records in creation order,
        recomputes each digest from the persisted fields + the running previous hash,
        and confirms (a) the stored digest matches the recomputation and (b) each
        record's prev_hash links to the actual previous digest.

        Any mutation of a hashed field (amount, bank, tx_id, timestamp) or a reordering
        makes a recomputed digest diverge, and this returns False.
        """
        prev = GENESIS_HASH
        for bridge_id in self.chain_order:
            rec = self.bridge_records.get(bridge_id)
            if rec is None:
                return False

            stored = rec.get('audit_hash_sha256', '')
            if len(stored) != 64:
                return False

            # (a) prev_hash linkage
            if rec.get('prev_hash') != prev:
                return False

            # (b) recompute digest from persisted fields and compare
            expected = BridgeKeyIDGenerator.compute_sha256_audit_hash(
                rec['bridge_id'],
                rec['original_transaction_id'],
                rec['settlement_path_bank'],
                rec['transaction_amount'],
                rec.get('hash_timestamp', ''),
                prev_hash=prev
            )
            if expected != stored:
                return False

            prev = stored
        return True

    def verify_hash_chain_detailed(self):
        """Verification result plus the first broken link (for audit reporting)."""
        prev = GENESIS_HASH
        for idx, bridge_id in enumerate(self.chain_order):
            rec = self.bridge_records.get(bridge_id)
            if rec is None:
                return {"valid": False, "broken_at": bridge_id, "reason": "missing_record"}
            if rec.get('prev_hash') != prev:
                return {"valid": False, "broken_at": bridge_id, "reason": "prev_hash_mismatch", "index": idx}
            expected = BridgeKeyIDGenerator.compute_sha256_audit_hash(
                rec['bridge_id'], rec['original_transaction_id'], rec['settlement_path_bank'],
                rec['transaction_amount'], rec.get('hash_timestamp', ''), prev_hash=prev
            )
            if expected != rec.get('audit_hash_sha256', ''):
                return {"valid": False, "broken_at": bridge_id, "reason": "digest_mismatch", "index": idx}
            prev = rec['audit_hash_sha256']
        return {"valid": True, "broken_at": None, "records_verified": len(self.chain_order)}

    def get_bridge_statement(self, bridge_id):
        return self.bridge_records.get(bridge_id)

    def get_all_statements(self):
        return list(self.bridge_records.values())
