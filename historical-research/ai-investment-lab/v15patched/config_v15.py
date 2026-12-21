VERSION = "1.5"
MARKETS = ["India", "US"]
HORIZONS = [20, 40, 60]
TOP_N = 5
COST_BPS = 10
START = "2023-01-01"
END = "2026-09-28"

HEALTH_MULTIPLIERS = {
    "HEALTHY": 1.00,
    "WATCH": 0.70,
    "WEAK": 0.35,
    "INSUFFICIENT_EVIDENCE": 0.75,
}

RECOVERY_PROTOCOLS = {
    "conservative": {
        "positive_streak_required": 4,
        "recovery_weight": [0.50, 0.65, 0.80, 1.00],
    },
    "balanced": {
        "positive_streak_required": 3,
        "recovery_weight": [0.50, 0.70, 0.85, 1.00],
    },
    "fast": {
        "positive_streak_required": 2,
        "recovery_weight": [0.60, 0.80, 1.00],
    },
}

ARMS = [
    "baseline",
    "health_aware",
    "lifecycle_conservative",
    "lifecycle_balanced",
    "lifecycle_fast",
]
