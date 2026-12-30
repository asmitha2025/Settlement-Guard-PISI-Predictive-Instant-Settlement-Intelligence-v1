<div align="center">

# Settlement Guard

**PISI · Predictive Instant Settlement Intelligence**

If Smart Routing decides *where* to send a payment, Settlement Guard decides *when* to protect its settlement.

[![Tests](https://github.com/Hariharan-1828/settlement_guard_agent/actions/workflows/tests.yml/badge.svg)](https://github.com/Hariharan-1828/settlement_guard_agent/actions/workflows/tests.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![XGBoost](https://img.shields.io/badge/model-XGBoost-4f46e5)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**[Live demo on Hugging Face](https://huggingface.co/spaces/hariharan1828/settlement-guard)** · [API docs](https://hariharan1828-settlement-guard.hf.space/docs)

<sub>Razorpay AI Buildathon 2026 · Track 3: AI Revenue Recovery</sub>

![Settlement Guard dashboard: a medium outage drops PNB to 40.8 health and the engine activates at 79% confidence, then a high-severity SBI outage activates protection with SHA-256 audit bridges](docs/assets/dashboard-demo.gif)

<sub>The dashboard on the live engine: a medium outage on PNB, a high-severity outage on SBI, and the audit trail they produce. Every number comes from the API.</sub>

</div>

---

## The problem

When a bank has an outage, a payment can fail in two different places:

| | What happens | Who handles it |
| --- | --- | --- |
| **Authorization** | The payment itself fails | Smart Routing picks a healthier gateway |
| **Settlement** | The payment succeeded, but the settlement leg stalls and merchant cash flow freezes | **Settlement Guard** |

Instant Settlement already fixes the second case, but only when the merchant notices and asks. Settlement Guard predicts the stall and triggers Instant Settlement first, using corporate capital rather than merchant funds, inside hard limits, with every advance written to a tamper-evident audit trail.

## How it works

```
PERCEIVE          REASON                  DECIDE              ACT                     LEARN
Razorpay      ─►  5-dimension vitality ─► 3-tier escalation ─► Instant Settlement ─►  drift monitor
webhooks          + 47-feature XGBoost     + safety gates       + BridgeKeyID audit     + retraining
(HMAC-verified)   + Isolation Forest                            + double-entry ledger
```

### Decision tiers

These are the thresholds in `src/decision/pisi_engine.py`, checked in order:

| Tier | Model confidence | Bank health | Decision |
| --- | --- | --- | --- |
| HIGH · auto | ≥ 0.85 | < 50 | **ACTIVATE** automatically |
| HIGH | 0.70 – 0.85 | < 50 | **ACTIVATE** |
| MEDIUM | 0.60 – 0.70 | < 60 | **ESCALATE** for merchant confirmation |
| LOW | ≥ 0.50 | < 70 | **MONITOR**, no capital |
| — | otherwise | — | **STANDBY** |

Leg B (authorization early-warning) warns merchants when health is below 50 and confidence is at least 0.70. It is informational only and never moves money.

### Safety gates, enforced at execution

| Gate | Limit |
| --- | --- |
| Capital | At most 30% of the corporate pool deployed at once (₹1.5 Cr of ₹5 Cr) |
| Per payment | No single advance above ₹50,000; larger captures are excluded |
| Concurrency | At most 10 concurrently protected incidents per bank |

The engine applies these in the decision, and `select_protectable` / `activate_bridge_protection` re-check them when bridges are created, so no API path can advance a payment the gates rejected. All limits live in [`config/settings.py`](config/settings.py).

### Audit trail

Every advance gets a **BridgeKeyID**: a SHA-256 hash chained to the previous record, plus a double-entry booking.

```
CREATION                                   CLOSE (standard settlement arrives)
  Dr SETTLEMENT_RECEIVABLE   = amount        Dr CORPORATE_CAPITAL_POOL = amount
  Cr CORPORATE_CAPITAL_POOL  = amount − fee  Cr SETTLEMENT_RECEIVABLE  = amount
  Cr PISI_FEE_REVENUE        = fee
```

`verify_hash_chain()` recomputes every digest and walks the links, so editing or reordering any record breaks verification. `books_balanced()` sums the real entries. Both are covered by tests, and the dashboard shows them live.

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env                    # optional: Razorpay test keys and webhook secret

uvicorn src.api.main:app --port 8000    # API + dashboard at http://127.0.0.1:8000 · docs at /docs
python -m pytest tests                  # 16 tests
python scripts/batch_eval.py --n 1000 --seed 42
python scripts/demo_scenario.py         # full agent loop in the terminal
```

`xgboost` is pinned to 3.2.0 because the saved model gives different predictions under newer releases (CI checks the published numbers on every push). Without Razorpay credentials, settlement execution runs in simulation mode. With `RAZORPAY_WEBHOOK_SECRET` set, webhooks must carry a valid HMAC-SHA256 signature (missing or invalid → HTTP 400).

## Measured results

Synthetic incidents (raw error and capture telemetry) replayed through the real pipeline: `BankVitalityEngine → XGBoost → PISIDecisionEngine`. The engine makes every decision; nothing reads back a pre-assigned answer.

**`python scripts/batch_eval.py --n 1000 --seed 42`**

| Metric | Result |
| --- | --- |
| Real settlement-risk incidents | 186 of 1,000 |
| True / false positives | 175 / 7 |
| False / true negatives | 11 / 807 |
| **Precision · Recall · F1** | **96.2% · 94.1% · 0.951** |
| Protected volume (cumulative, all incidents) | ₹9.66 Cr |
| Fee revenue at 0.10% | ₹96,644.84 |
| Net fee profit after 2-day capital cost at 12% | ₹33,097.55 |
| Merchant savings vs 0.30% reactive rate | ₹1,93,289.68 |

The dashboard runs the faster n=100 version live (95.8% precision and recall). Every false positive and false negative is listed by incident ID in the output and in the dashboard.

**Classifier on its own** (`scripts/train_classifier.py`, held-out test set, threshold 0.5):

| Model | Precision | Recall | F1 |
| --- | --- | --- | --- |
| Trained XGBoost | 74.5% | 65.4% | **0.697** |
| Naive rule (high errors and maintenance window) | 88.9% | 7.5% | 0.138 |

**Learning loop** (`scripts/learning_loop_demo.py`): retraining on accumulated data improved F1 in **4 of 5** seeds and regressed slightly in one (−0.009), for an average gain of **+0.037**.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/webhook/razorpay` | Razorpay events, HMAC-verified, processed in the background |
| `GET` | `/banks/vitality` | Vitality for every corridor |
| `POST` | `/pisi/evaluate-settlement` | Leg A decision and execution |
| `POST` | `/pisi/evaluate-authorization` | Leg B early-warning |
| `GET` | `/bridge/{id}` · `/bridge/ledger/summary` | Audit record, ledger and chain verification |
| `GET` | `/pisi/metrics` · `/pisi/monitoring` | Capital, bridges, drift |
| `POST` | `/api/simulate/downtime` · `/api/simulate/reset` | Demo outage injection |
| `GET` | `/api/batch_eval` | Live n=100 evaluation |
| `GET` | `/` · `/methodology` | Dashboard and methodology |

## Deploy

The live demo runs on **Hugging Face Spaces** from the included `Dockerfile` (port 7860, non-root user). The same image runs anywhere Docker does.

`render.yaml` deploys the API and dashboard as a single Render web service instead. Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET` in the service's environment, and optionally `CORS_ALLOW_ORIGINS`.

## Project layout

```
config/            settings.py (limits, fees, thresholds), banks.yaml (corridors, maintenance windows)
src/ingestion/     capture and error streams
src/features/      bank_vitality.py: 5-dimension score and 47 features
src/models/        XGBoost classifier, Isolation Forest, training data
src/decision/      pisi_engine.py (tiers + gates), bridge_key_id.py (hash chain + ledger)
src/execution/     Instant Settlement integration and merchant notifier
src/monitoring/    metrics and drift detection
src/api/main.py    FastAPI app, also serves the dashboard
dashboard/         index.html (dashboard), methodology.html
scripts/           batch eval, demo, training, learning loop, live demo, integration checks
tests/             16 tests, including tamper detection and safety-gate enforcement
models/            trained model, scaler, metadata
```

## Limitations

- **Synthetic data.** All metrics come from synthetic incidents with known ground truth. They describe engine behaviour, not production Razorpay performance, and must be re-measured on real telemetry.
- **The model needs production retraining.** It is trained on plausible synthetic distributions, not real error-code frequencies or seasonality.
- **Money movement** depends on Razorpay account permissions and environment.

More in [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Authors

**Asmitha M** and **Hariharan** · [GitHub](https://github.com/Hariharan-1828)

MIT licensed. Built for the Razorpay AI Buildathon 2026.
