"""
PISI Batch Evaluation Script — REAL ENGINE
Track 3: AI Revenue Recovery — Razorpay AI Buildathon 2026

Replays N synthetic incidents (raw telemetry) through the ACTUAL pipeline —
BankVitalityEngine -> DowntimeClassifier (XGBoost) -> PISIDecisionEngine — and
measures precision/recall/F1 against ground-truth labels. The engine makes every
ACTIVATE/STANDBY call itself; nothing here reads back a pre-baked confidence.

Because these are synthetic incidents, the numbers describe how the engine behaves
against controlled ground truth, not production Razorpay performance. They are
reproducible for a fixed seed.

Run:
    python scripts/batch_eval.py                # defaults to n=1000, seed=42
    python scripts/batch_eval.py --n 100        # runs 100 incidents
    python scripts/batch_eval.py --n 1000 --seed 7
"""
import sys
import os
import json
import argparse
from datetime import datetime

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from tests.fixtures.synthetic_data import SyntheticDataGenerator
from src.ingestion.error_stream import ErrorStreamIngestor
from src.features.bank_vitality import BankVitalityEngine
from src.models.downtime_classifier import DowntimeClassifier, DurationPredictor
from src.decision.pisi_engine import PISIDecisionEngine

try:
    from config.settings import (
        PREDICTIVE_FEE_RATE as FEE_RATE,
        REACTIVE_FEE_RATE as REACTIVE_RATE,
        COST_OF_CAPITAL_ANNUAL as ANNUAL_COC,
    )
except Exception:  # pragma: no cover
    FEE_RATE, REACTIVE_RATE, ANNUAL_COC = 0.0010, 0.0030, 0.12

BRIDGE_DAYS = 2  # T+2 standard settlement float


def _evaluate_incident(inc, classifier, duration_predictor):
    """Replay one incident's raw telemetry through the real engine and return
    (predicted_activate, decision_dict)."""
    error_stream = ErrorStreamIngestor()
    vitality = BankVitalityEngine(error_stream=error_stream)
    engine = PISIDecisionEngine(vitality, classifier=classifier, duration_predictor=duration_predictor)

    bank = inc['bank_code']
    now = inc['now']

    for e in inc['errors']:
        vitality.ingest_error(
            bank_code=bank, error_type=e['error_type'], timestamp=e['timestamp'],
            amount=e['amount'], error_source=e['error_source'],
        )
    if inc.get('settlement'):
        s = inc['settlement']
        vitality.ingest_settlement(bank, s['expected_hours'], s['actual_hours'], s['timestamp'])

    decision = engine.evaluate_leg_a(bank, inc['captures'], now)
    predicted = decision['decision'] == 'ACTIVATE'
    return predicted, decision


def run_batch_evaluation(num_incidents=1000, seed=42):
    print("=" * 80)
    print("  PISI BATCH EVALUATION SUITE · REAL ENGINE · Track 3 AI Revenue Recovery")
    print(f"  {num_incidents} synthetic incidents replayed through the live pipeline · seed={seed}")
    print("=" * 80)

    gen = SyntheticDataGenerator(seed=seed)
    incidents = gen.generate_engine_incidents(num_incidents=num_incidents)

    # Load the trained model ONCE (stateless across incidents)
    classifier = DowntimeClassifier()
    duration_predictor = DurationPredictor()
    engine_backed = "trained XGBoost" if classifier.is_trained else "sigmoid fallback"
    print(f"\n  Classifier: {engine_backed}")

    tp = fp = fn = tn = 0
    total_protected_volume = 0.0
    total_fee_revenue = 0.0
    total_capital_cost = 0.0
    fp_capital_cost = 0.0
    missed_exposure = 0.0
    exceptions = []

    genuine_risk_count = sum(1 for inc in incidents if inc['actual_risk'])
    print(f"  Genuine settlement-risk incidents: {genuine_risk_count} / {num_incidents}\n")

    for inc in incidents:
        predicted, decision = _evaluate_incident(inc, classifier, duration_predictor)
        actual = inc['actual_risk']
        vol = decision.get('protected_volume', 0.0) if predicted else inc['volume']
        conf = decision.get('confidence', 0.0)

        fee = vol * FEE_RATE
        cap_cost = vol * (ANNUAL_COC / 365.0) * BRIDGE_DAYS

        if predicted and actual:
            tp += 1
            total_protected_volume += vol
            total_fee_revenue += fee
            total_capital_cost += cap_cost
        elif predicted and not actual:
            fp += 1
            total_protected_volume += vol
            total_fee_revenue += fee
            total_capital_cost += cap_cost
            fp_capital_cost += cap_cost
            exceptions.append({
                'incident_id': inc['incident_id'], 'bank_code': inc['bank_code'],
                'error_type': 'FALSE_POSITIVE', 'decision': decision['decision'],
                'confidence': round(conf, 4), 'volume': round(vol, 2),
                'cost_impact': round(cap_cost, 2),
                'root_cause': 'Transient gateway spike escalated without a genuine core-banking failure',
            })
        elif not predicted and actual:
            fn += 1
            missed_exposure += inc['volume']
            exceptions.append({
                'incident_id': inc['incident_id'], 'bank_code': inc['bank_code'],
                'error_type': 'FALSE_NEGATIVE', 'decision': decision['decision'],
                'confidence': round(conf, 4), 'volume': round(inc['volume'], 2),
                'cost_impact': 0.0,
                'root_cause': f"Engine held back ({decision['decision']}) — signal below the ACTIVATE boundary",
            })
        else:
            tn += 1

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = (2 * precision * recall) / max(1e-9, precision + recall)
    net_fee = total_fee_revenue - total_capital_cost
    merchant_savings = total_protected_volume * (REACTIVE_RATE - FEE_RATE)

    print(f"  True Positives (correctly protected):   {tp}")
    print(f"  True Negatives (correctly passed):      {tn}")
    print(f"  False Positives (protected needlessly): {fp}")
    print(f"  False Negatives (missed):               {fn}")
    print(f"  ---------------------------------------------------")
    print(f"  Precision:            {precision:.1%}")
    print(f"  Recall:               {recall:.1%}")
    print(f"  F1 Score:             {f1:.4f}")

    print(f"\n  Protected volume:                 Rs {total_protected_volume:,.2f}")
    print(f"  Missed exposure (FN volume):      Rs {missed_exposure:,.2f}")
    print(f"  Fee revenue (0.10%):              Rs {total_fee_revenue:,.2f}")
    print(f"  Capital cost ({BRIDGE_DAYS}-day float @ {ANNUAL_COC:.0%}):  Rs {total_capital_cost:,.2f}")
    print(f"  Net fee profit:                   Rs {net_fee:,.2f}")
    print(f"  Merchant fee savings vs 0.30%:    Rs {merchant_savings:,.2f}")

    if exceptions:
        print(f"\n  DOCUMENTED EXCEPTION LIST ({len(exceptions)} cases):")
        for ex in exceptions[:25]:
            print(f"    [{ex['incident_id']}] {ex['bank_code']} {ex['error_type']}: "
                  f"decision={ex['decision']}, confidence={ex['confidence']:.4f}, volume=Rs {ex['volume']:,.0f}")
            print(f"      Root cause: {ex['root_cause']}")
        if len(exceptions) > 25:
            print(f"    ... and {len(exceptions) - 25} more (see output/batch_eval_results.json)")
    else:
        print("\n  No exceptions (0 FP, 0 FN).")

    output_dir = os.path.join(project_root, 'output')
    result_obj = {
        'evaluation_timestamp': datetime.now().isoformat(),
        'engine': 'real_pipeline',
        'classifier': engine_backed,
        'seed': seed,
        'num_incidents': num_incidents,
        'genuine_risk_count': genuine_risk_count,
        'true_positives': tp,
        'true_negatives': tn,
        'false_positives': fp,
        'false_negatives': fn,
        'precision': round(precision, 4),
        'recall': round(recall, 4),
        'f1_score': round(f1, 4),
        'total_protected_volume': round(total_protected_volume, 2),
        'missed_exposure': round(missed_exposure, 2),
        'total_fee_revenue': round(total_fee_revenue, 2),
        'total_capital_cost': round(total_capital_cost, 2),
        'fp_capital_cost': round(fp_capital_cost, 2),
        'net_fee_profit': round(net_fee, 2),
        'merchant_fee_savings': round(merchant_savings, 2),
        'exceptions': exceptions,
    }
    try:
        os.makedirs(output_dir, exist_ok=True)
        with open(os.path.join(output_dir, 'batch_eval_results.json'), 'w') as f:
            json.dump(result_obj, f, indent=2)
        print(f"\n  Full results saved to: output/batch_eval_results.json")
    except Exception as e:
        print(f"\n  Note: Could not write output file ({e}), continuing in-memory")
    print("=" * 80)
    return result_obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PISI Batch Evaluation (real engine)")
    parser.add_argument("--n", type=int, default=1000, help="Number of incidents (default: 1000)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    args = parser.parse_args()
    run_batch_evaluation(num_incidents=args.n, seed=args.seed)
