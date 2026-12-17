import os
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

DEFAULT_POLICY = {
    "test_mode_only": True,
    "idempotency_required": True,
    "standard_window_days": 14,
    "window_days": 14,
    "late_window_days": 60,
    "defect_window_days": 365,
    "approval_limit_usd": 300.0,
    "fee_usd": 0.0,
    "label_fee_usd": 0.0,
    "incomplete_deduction_pct": 0.0,
    "deduction_pct": 0.0,
    "late_credit_bonus_pct": 0.0,
    "bonus_pct": 0.0,
    "max_history_count": 3,
    "approval_channel": "#it-ops",
    "reply_signature": "— Automated Refund Bot",
    "loan_max_duration_days": 14,
    "hardware_approval_amount_usd": 300.0,
    "use_idempotency_key": True,
    "schedule_overdue_check": "daily",
    "virtual_now": "2026-12-15T11:00:00Z",
    "refund_amount_limit_usd": None,
    "refund_product_categories_excluded": [],
    "refund_time_window_days": 14,
    "escalation_channels": ["#it-ops"]
}

class PolicyManager:
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or os.getenv("POLICY_CONFIG_PATH", "policy_config.json")
        self.policy: Dict[str, Any] = dict(DEFAULT_POLICY)
        self.load_policy()

    def load_policy(self) -> None:
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    updates = json.load(f)
                    if isinstance(updates, dict):
                        self.policy.update(updates)
            except Exception:
                pass

    def get(self, key: str, default: Any = None) -> Any:
        self.load_policy()
        return self.policy.get(key, default)

    def get_all(self) -> Dict[str, Any]:
        self.load_policy()
        return dict(self.policy)

    def update(self, new_policy: Dict[str, Any]) -> None:
        self.policy.update(new_policy)
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.policy, f, indent=2)
        except Exception:
            pass
