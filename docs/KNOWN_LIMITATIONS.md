# Known Limitations

Written deliberately, because Track 3's own evaluation bar asks for the exception list, not just the wins. This reflects the **current** state of the code (verified against the repo), not an earlier draft.

## What's real

- **The decision engine runs and enforces its gates.** `pisi_engine.py` computes the 5-dimension vitality score, calls the trained classifier, applies the 3-tier matrix, and enforces the stopping rules — including the **per-transaction ₹50,000 cap**, which now excludes oversized captures from the protected batch (`excluded_by_safety_gates`), the 30% portfolio capital cap, and the cap of 10 concurrent protected incidents per bank. All three are re-checked at execution (`select_protectable` / `activate_bridge_protection`), so no API path can advance a payment the gates rejected.
- **The ML model is real.** A trained XGBoost classifier (Platt-calibrated) is persisted in `models/` and loaded at runtime. Standalone held-out F1 ≈ **0.6965** vs a naive rule's **0.1379** (`train_classifier.py`, seed=42). Feature-importance validation plants 3 noise features to check the model learns signal.
- **The batch metrics come from the real pipeline.** `batch_eval.py` replays synthetic incidents (raw error/capture telemetry) through `BankVitalityEngine → XGBoost → PISIDecisionEngine`. It does **not** read back a pre-assigned confidence. n=1000/seed=42 → Precision 96.2%, Recall 94.1%, F1 0.9511, with 7 real false positives and 11 real false negatives documented in `output/batch_eval_results.json`.
- **The SHA-256 audit chain is genuinely verified.** `verify_hash_chain()` walks the chain, recomputes each digest from the persisted fields, and compares — mutating any hashed field returns `False`. This is covered by `test_tamper_is_detected`.
- **The double-entry ledger actually balances.** `books_balanced()` sums debits and credits from the real entries; the booking model keeps them equal at creation and after close (`test_books_balance`).
- **Webhook HMAC verification is required** when a secret is configured (missing/invalid signature → HTTP 400); it cannot be bypassed by omitting the header.

## What isn't real yet

- **All data is synthetic.** Both the training features and the batch-evaluation incidents are generated, not sourced from production Razorpay traffic. The metrics describe engine behaviour against controlled ground truth. Real-world precision/recall must be re-measured on production telemetry and will differ.
- **The model must be retrained for production.** It is trained on synthetic distributions chosen to be plausible, not calibrated to real error-code frequencies, seasonal patterns (Diwali, salary week), or bank-specific maintenance schedules. The feature pipeline is built to plug into live event streams unchanged.
- **`base_rate=0.17` and the incident severity mix are illustrative.** They are chosen to produce a believable, reproducible batch — not derived from measured downtime frequencies.
- **Protected volume in the batch is cumulative** across independent incidents over ~20 simulated days; it is not a single point-in-time deployment. The per-incident 30% capital cap (₹1.5 Cr) still holds on every incident.
- **`cost_of_capital = 0.12` is an illustrative placeholder.** The 0.30% reactive fee rate, by contrast, is Razorpay's published On-Demand Settlement rate.
- **Regional/geographic risk is an inference layer.** Razorpay downtime signals may lack the granularity for a true regional map. The dashboard therefore shows a **live all-corridor vitality board** from the real engine instead of fabricated state-level figures.
- **Leg B (authorization warning) has no outcome tracking.** It only sends a notification and never moves money, so — unlike Leg A, which is auditable through the Bridge Key ID ledger — there is no way in this prototype to measure whether a warning actually helped a merchant.
- **Instant Settlement money movement** is subject to Razorpay account permissions and test/production environment constraints; the integration is authenticated and implemented but real payouts depend on those.
