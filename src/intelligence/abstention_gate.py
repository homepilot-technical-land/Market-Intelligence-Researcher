import logging
from typing import Dict, Any, Tuple, Optional

logger = logging.getLogger(__name__)

class AbstentionGate:
    """Zero-hallucination cognitive firewall enforcing strict statutory and physical
    domain bounds for Irish mortgage and housing claims.
    
    If an extracted claim violates statutory bounds or has confidence < 0.85,
    the gate triggers ABSTAIN, preventing unverified or hallucinated data from
    entering the Sovereign Knowledge Graph.
    """

    MIN_CONFIDENCE_THRESHOLD = 0.85

    # Known statutory parameter ranges in Ireland
    # Note: help_to_buy_maximum upper bound is dynamically refreshed from StatutoryBenchmarkSyncService
    DOMAIN_BOUNDS = {
        "ltv_ratio": (0.10, 0.95),                     # Min 10%, Max 95%
        "lti_ratio": (1.00, 4.75),                     # Central Bank baseline 4.0x, max exemption 4.75x
        "lahl_interest_rate": (1.00, 10.00),           # LAHL rates historically 2.0% - 4.5%
        "grant_vacant_refurbishment": (0, 50000.0),    # Vacant property ceiling €50k
        "grant_derelict_topup": (0, 70000.0),          # Derelict top-up ceiling €70k
        "help_to_buy_maximum": (0, 35000.0),           # Dynamically resolved via StatutoryBenchmarkSyncService
        "first_home_equity_maximum": (0.0, 0.30)       # First Home Scheme max equity share 30%
    }

    @classmethod
    def _get_dynamic_bounds(cls, pred_key: str) -> Optional[Tuple[float, float]]:
        if pred_key == "help_to_buy_maximum":
            try:
                from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
                htb = StatutoryBenchmarkSyncService().get_htb_rules()
                live_max = htb.get("current_max_relief_eur")
                if isinstance(live_max, (int, float)) and live_max > 0:
                    return (0.0, float(live_max))
            except Exception:
                pass
        return cls.DOMAIN_BOUNDS.get(pred_key)

    @classmethod
    def evaluate_claim(
        cls,
        predicate: str,
        value: Any,
        confidence: float
    ) -> Tuple[bool, str]:
        """Evaluates whether a claim is safe to assert or must be ABSTAINED.
        
        Returns:
            Tuple[is_accepted, reason]
        """
        # 1. Confidence Gate
        if confidence < cls.MIN_CONFIDENCE_THRESHOLD:
            return False, f"Abstained: Confidence ({confidence:.2f}) below threshold ({cls.MIN_CONFIDENCE_THRESHOLD})"

        # 2. Domain Bounds Gate
        pred_key = predicate.lower().strip()
        bounds = cls._get_dynamic_bounds(pred_key)

        if bounds is not None:
            min_val, max_val = bounds
            try:
                num_val = float(value)
                if not (min_val <= num_val <= max_val):
                    return False, f"Abstained: Value {num_val} violates statutory bounds [{min_val}, {max_val}] for '{predicate}'"
            except (ValueError, TypeError):
                return False, f"Abstained: Value '{value}' cannot be converted to float for bounded predicate '{predicate}'"

        return True, "Accepted: Satisfies statutory bounds and confidence threshold"
