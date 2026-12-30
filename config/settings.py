"""
PISI Configuration · v2.0
Track 3: AI Revenue Recovery — Razorpay AI Buildathon 2026
"""

# Corporate Capital Pool (Razorpay Balance Sheet)
CORPORATE_CAPITAL_TOTAL = 50_000_000.00  # ₹5 Crore total corporate pool
MAX_CAPITAL_DEPLOYMENT_RATIO = 0.30      # 30% cap = ₹1.5 Crore max deployable
CORPORATE_CAPITAL_DEPLOYABLE_CAP = CORPORATE_CAPITAL_TOTAL * MAX_CAPITAL_DEPLOYMENT_RATIO  # ₹1.5 Crore

# Safety Gates (Stopping Rules)
MAX_PER_TRANSACTION = 50_000.00          # ₹50K cap per single bridge (modeled on Razorpay entry tier)
MAX_CONCURRENT_PER_BANK = 10             # Concentration limit per bank
MIN_MERCHANT_HEALTH = 20                 # Floor merchant health score
MIN_PREDICTION_CONFIDENCE = 0.70         # Decision threshold for Leg A & B

# Fee Structure & Unit Economics
PREDICTIVE_FEE_RATE = 0.0010             # 0.10% (PISI pre-approved rate)
REACTIVE_FEE_RATE = 0.0030               # 0.30% (Razorpay published On-Demand Settlement baseline)
COST_OF_CAPITAL_ANNUAL = 0.12            # 12% per annum corporate capital cost

# Settlement Timing
STANDARD_SETTLEMENT_HOURS = 48           # T+2 days standard cycle
EXPECTED_INSTANT_SETTLEMENT_SECONDS = 10

# Supported Corridor Banks
SUPPORTED_BANKS = ['SBI', 'HDFC', 'ICICI', 'AXIS', 'KOTAK', 'PNB']

# ---------------------------------------------------------------------------
# Bank corridor profiles — single source of truth loaded from banks.yaml.
# Everything downstream (vitality engine maintenance windows, bank list) reads
# from here, so config and code can no longer silently drift.
# ---------------------------------------------------------------------------
import os as _os

_DEFAULT_MAINTENANCE_WINDOWS = {
    'SBI':   [(2, 4), (14, 15)],
    'HDFC':  [(2, 4)],
    'ICICI': [(1, 3)],
    'AXIS':  [(3, 5)],
    'KOTAK': [(1, 2)],
    'PNB':   [(9, 11)],
}
_DEFAULT_BASE_HEALTH = {
    'SBI': 78, 'HDFC': 92, 'ICICI': 88, 'AXIS': 82, 'KOTAK': 85, 'PNB': 70,
}


def load_bank_profiles():
    """Load bank names, base health, and maintenance windows from banks.yaml.

    Falls back to the built-in defaults if PyYAML or the file is unavailable, so
    the system never hard-fails on a missing config file.
    """
    names, base_health, windows = {}, {}, {}
    yaml_path = _os.path.join(_os.path.dirname(__file__), 'banks.yaml')
    try:
        import yaml
        with open(yaml_path, 'r', encoding='utf-8') as fh:
            data = yaml.safe_load(fh) or {}
        for code, cfg in (data.get('banks') or {}).items():
            names[code] = cfg.get('name', code)
            base_health[code] = cfg.get('base_health', 85)
            windows[code] = [
                (w['start_hour'], w['end_hour']) for w in (cfg.get('maintenance_windows') or [])
            ]
        if windows:
            return names, base_health, windows
    except Exception:
        pass
    return (
        {b: b for b in SUPPORTED_BANKS},
        dict(_DEFAULT_BASE_HEALTH),
        dict(_DEFAULT_MAINTENANCE_WINDOWS),
    )


BANK_NAMES, BANK_BASE_HEALTH, MAINTENANCE_WINDOWS = load_bank_profiles()
