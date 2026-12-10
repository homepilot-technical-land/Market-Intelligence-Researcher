import os
import json
import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timezone
from pydantic import BaseModel, Field

from src.storage.repository import IntelligenceRepository
from src.observability.posthog_client import PostHogTelemetry

logger = logging.getLogger(__name__)


class MonthlyBudgetBurn(BaseModel):
    billing_month: str  # e.g. "2026-12"
    active_tier: str = "hobby"
    firecrawl_credits_used: int = 0
    firecrawl_credit_limit: int = 5000
    xai_cost_usd: float = 0.0
    xai_budget_limit_usd: float = 27.0
    exa_cost_usd: float = 0.0
    exa_queries_used: int = 0
    exa_budget_limit_usd: float = 54.0
    pages_processed_free_hash: int = 0
    estimated_dollars_saved_by_cache: float = 0.0
    last_updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BudgetGovernanceTracker:
    """Real-Time Budget & Quota Governance Tracker across Firecrawl, Exa AI, and xAI Grok.

    Supports both:
    - Legacy Hobby Tier (default when HOMEPILOT_BUDGET_TIER is unset): Firecrawl 5,000 credits, xAI $27 USD
    - Standard Tier (`tier="standard"` or `HOMEPILOT_BUDGET_TIER=standard`):
        * Firecrawl Standard: €91/mo (100,000 credits, 3,333/day quota)
        * Exa AI API: €50/mo (~$54 USD, ~10,000 neural queries)
        * xAI API (Grok): €50/mo (~$54 USD, ~89.9M tokens hybrid pipeline)
        * Grok Conversational Sub: €35/mo (strictly separate, excluded from API caps)
        * MongoDB Atlas M0 Free Tier: €0/mo (512 MB cap, zero AWS spend)
    """

    def __init__(
        self,
        config_path: str = "config/budget_and_quota_policy.json",
        state_file: Optional[str] = None,
        repository: Optional[IntelligenceRepository] = None,
        telemetry: Optional[PostHogTelemetry] = None,
        tier: Optional[str] = None
    ):
        self.config_path = config_path
        self.state_file = state_file or os.getenv("BUDGET_STATE_FILE")
        self.repo = repository or IntelligenceRepository()
        self.telemetry = telemetry or PostHogTelemetry()
        self.policy = self._load_policy()
        self.tier = (tier or os.getenv("HOMEPILOT_BUDGET_TIER", "hobby")).lower().strip()
        self._local_burn_store: Dict[str, Dict[str, Any]] = self._load_burn_state()

    def _load_burn_state(self) -> Dict[str, Dict[str, Any]]:
        if self.state_file and os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_burn_state(self):
        if not self.state_file:
            return
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            serializable = {}
            for m, data in self._local_burn_store.items():
                serializable[m] = {
                    k: (v.isoformat() if hasattr(v, "isoformat") else v)
                    for k, v in data.items()
                }
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(serializable, f, indent=2)
        except Exception as e:
            logger.warning(f"Could not persist local budget burn state: {e}")

    def _load_policy(self) -> Dict[str, Any]:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {
            "firecrawl": {"monthly_credit_limit": 5000, "warning_threshold_credits": 4500},
            "xai_grok": {"monthly_budget_usd": 27.00, "warning_threshold_usd": 22.00},
            "exa_ai": {"monthly_budget_usd": 54.00, "warning_threshold_usd": 45.00}
        }

    def _get_tier_profile(self) -> Dict[str, Any]:
        profiles = self.policy.get("tier_profiles", {})
        if self.tier in profiles:
            return profiles[self.tier]
        return {
            "firecrawl_credit_limit": self.policy.get("firecrawl", {}).get("monthly_credit_limit", 5000),
            "firecrawl_warning_credits": self.policy.get("firecrawl", {}).get("warning_threshold_credits", 4500),
            "xai_budget_usd": self.policy.get("xai_grok", {}).get("monthly_budget_usd", 27.0),
            "xai_warning_usd": self.policy.get("xai_grok", {}).get("warning_threshold_usd", 22.0),
            "exa_budget_usd": self.policy.get("exa_ai", {}).get("monthly_budget_usd", 54.0),
            "exa_warning_usd": self.policy.get("exa_ai", {}).get("warning_threshold_usd", 45.0)
        }

    def _current_month(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m")

    def get_current_burn(self) -> MonthlyBudgetBurn:
        month = self._current_month()
        profile = self._get_tier_profile()
        limit_fc = profile.get("firecrawl_credit_limit", 5000)
        limit_xai = profile.get("xai_budget_usd", 27.0)
        limit_exa = profile.get("exa_budget_usd", 54.0)

        data = self._local_burn_store.get(month)
        if not data:
            data = {
                "billing_month": month,
                "active_tier": self.tier,
                "firecrawl_credits_used": 0,
                "firecrawl_credit_limit": limit_fc,
                "xai_cost_usd": 0.0,
                "xai_budget_limit_usd": limit_xai,
                "exa_cost_usd": 0.0,
                "exa_queries_used": 0,
                "exa_budget_limit_usd": limit_exa,
                "pages_processed_free_hash": 0,
                "estimated_dollars_saved_by_cache": 0.0,
                "last_updated_at": datetime.now(timezone.utc)
            }
            self._local_burn_store[month] = data
        else:
            # Ensure newly added Exa fields and current tier limits exist on older state records
            data.setdefault("active_tier", self.tier)
            data.setdefault("exa_cost_usd", 0.0)
            data.setdefault("exa_queries_used", 0)
            data.setdefault("exa_budget_limit_usd", limit_exa)
            if data.get("active_tier") != self.tier:
                data["active_tier"] = self.tier
                data["firecrawl_credit_limit"] = limit_fc
                data["xai_budget_limit_usd"] = limit_xai
                data["exa_budget_limit_usd"] = limit_exa

        return MonthlyBudgetBurn(**data)

    def can_consume_firecrawl(self, credits: int = 1) -> Tuple[bool, str]:
        """Checks if Firecrawl quota permits scraping without exceeding the active tier ceiling."""
        burn = self.get_current_burn()
        limit = burn.firecrawl_credit_limit
        if burn.firecrawl_credits_used + credits > limit:
            msg = f"Firecrawl quota exhausted: {burn.firecrawl_credits_used}/{limit} credits used."
            logger.warning(msg)
            return False, msg

        warning_threshold = self._get_tier_profile().get("firecrawl_warning_credits", int(limit * 0.85))
        if burn.firecrawl_credits_used + credits >= warning_threshold:
            logger.info(f"Firecrawl nearing limit: {burn.firecrawl_credits_used + credits}/{limit} credits.")

        return True, "Quota approved"

    def can_consume_xai(self, estimated_cost_usd: float = 0.007) -> Tuple[bool, str]:
        """Checks if xAI token spend permits inference without exceeding the active tier budget."""
        burn = self.get_current_burn()
        limit = burn.xai_budget_limit_usd
        if burn.xai_cost_usd + estimated_cost_usd > limit:
            msg = f"xAI API monthly budget reached: ${burn.xai_cost_usd:.2f}/${limit:.2f} USD."
            logger.warning(msg)
            return False, msg

        warning_threshold = self._get_tier_profile().get("xai_warning_usd", round(limit * 0.80, 2))
        if burn.xai_cost_usd + estimated_cost_usd >= warning_threshold:
            logger.info(f"xAI API approaching ceiling: ${burn.xai_cost_usd + estimated_cost_usd:.2f} spent.")

        return True, "Budget approved"

    def can_consume_exa(self, estimated_cost_usd: float = 0.005) -> Tuple[bool, str]:
        """Checks if Exa AI neural search spend permits execution within the €50 (~$54 USD) budget."""
        burn = self.get_current_burn()
        limit = burn.exa_budget_limit_usd
        if burn.exa_cost_usd + estimated_cost_usd > limit:
            msg = f"Exa AI monthly budget reached: ${burn.exa_cost_usd:.2f}/${limit:.2f} USD."
            logger.warning(msg)
            return False, msg

        warning_threshold = self._get_tier_profile().get("exa_warning_usd", round(limit * 0.83, 2))
        if burn.exa_cost_usd + estimated_cost_usd >= warning_threshold:
            logger.info(f"Exa AI approaching €50 ceiling: ${burn.exa_cost_usd + estimated_cost_usd:.2f} spent.")

        return True, "Exa budget approved"

    def record_firecrawl_consumption(self, credits: int = 1, endpoint: str = "scrape", source_id: str = ""):
        month = self._current_month()
        burn = self.get_current_burn()
        burn.firecrawl_credits_used += credits
        burn.last_updated_at = datetime.now(timezone.utc)
        self._local_burn_store[month] = burn.model_dump()
        self._save_burn_state()

        self.telemetry.capture("crawl.credit.consumed", {
            "source_id": source_id,
            "credits_used": credits,
            "endpoint": endpoint,
            "tier": self.tier,
            "total_credits_used_month": burn.firecrawl_credits_used,
            "quota_remaining": burn.firecrawl_credit_limit - burn.firecrawl_credits_used
        })

    def record_xai_consumption(self, cost_usd: float, tokens_used: int = 0, doc_id: str = ""):
        month = self._current_month()
        burn = self.get_current_burn()
        burn.xai_cost_usd = round(burn.xai_cost_usd + cost_usd, 4)
        burn.last_updated_at = datetime.now(timezone.utc)
        self._local_burn_store[month] = burn.model_dump()
        self._save_burn_state()

        self.telemetry.capture("grok.api.cost.recorded", {
            "doc_id": doc_id,
            "cost_usd": cost_usd,
            "tokens_used": tokens_used,
            "tier": self.tier,
            "total_xai_spent_month": burn.xai_cost_usd,
            "budget_remaining_usd": round(burn.xai_budget_limit_usd - burn.xai_cost_usd, 2)
        })

    def record_exa_consumption(self, cost_usd: float = 0.005, endpoint: str = "search", query: str = ""):
        """Records Exa AI API spend and query consumption against the €50/mo (~$54 USD) allocation."""
        month = self._current_month()
        burn = self.get_current_burn()
        burn.exa_cost_usd = round(burn.exa_cost_usd + cost_usd, 4)
        burn.exa_queries_used += 1
        burn.last_updated_at = datetime.now(timezone.utc)
        self._local_burn_store[month] = burn.model_dump()
        self._save_burn_state()

        self.telemetry.capture("exa.api.cost.recorded", {
            "endpoint": endpoint,
            "query": query[:80],
            "cost_usd": cost_usd,
            "total_exa_queries_month": burn.exa_queries_used,
            "total_exa_spent_month": burn.exa_cost_usd,
            "budget_remaining_usd": round(burn.exa_budget_limit_usd - burn.exa_cost_usd, 2)
        })

    def record_cache_bypass(self, pages: int = 1):
        """Records financial savings whenever SHA-256 idempotency prevents an LLM invocation."""
        month = self._current_month()
        burn = self.get_current_burn()
        burn.pages_processed_free_hash += pages
        burn.estimated_dollars_saved_by_cache = round(burn.estimated_dollars_saved_by_cache + (pages * 0.007), 3)
        burn.last_updated_at = datetime.now(timezone.utc)
        self._local_burn_store[month] = burn.model_dump()
        self._save_burn_state()

    def sync_with_firecrawl_usage(self, usage: Optional[Dict[str, Any]]) -> MonthlyBudgetBurn:
        """Reconciles local Firecrawl credit counters against live GET /v2/team/credit-usage output."""
        burn = self.get_current_burn()
        if not usage or not usage.get("success", True):
            return burn

        plan_credits = usage.get("plan_credits")
        remaining_credits = usage.get("remaining_credits")
        if isinstance(plan_credits, (int, float)) and plan_credits > 0 and isinstance(remaining_credits, (int, float)):
            month = self._current_month()
            plan_int = int(plan_credits)
            used_int = max(0, plan_int - int(remaining_credits))
            burn.firecrawl_credit_limit = plan_int
            burn.firecrawl_credits_used = used_int
            burn.last_updated_at = datetime.now(timezone.utc)
            self._local_burn_store[month] = burn.model_dump()
            self._save_burn_state()

        return burn
