"""SRE Telemetry & Knowledge ROI Metrics Calculator for HomePilot.

Implements Section 6 of firecrawl_standard_tier_implementation_research_blueprint.md:
1. Knowledge Reuse Rate (KRR): target > 65%
2. Knowledge Utility Rate (KUR): target > 75%
3. Evidence Coverage Ratio (ECR): target > 85%
4. Value per Credit (VPC): target > 0.10 claims/credit
"""

from typing import Dict, Any, Optional


class KnowledgeROIMetrics:
    """Computes quantitative SRE & Knowledge ROI indicators from repository & budget state."""

    TARGETS = {
        "krr_target": 0.65,
        "kur_target": 0.75,
        "ecr_target": 0.85,
        "vpc_target": 0.10
    }

    @classmethod
    def compute(
        cls,
        repository: Optional[Any] = None,
        budget_tracker: Optional[Any] = None,
        queries_resolved_from_kg: int = 0,
        total_agent_queries: int = 0,
        claims_cited_in_briefings: int = 0,
        total_claims_injected: int = 0
    ) -> Dict[str, Any]:
        """Calculates KRR, KUR, ECR, and VPC safely without division-by-zero."""
        total_claims = 0
        tier1_claims = 0
        if repository and hasattr(repository, "list_claims"):
            claims = repository.list_claims(limit=1000)
            total_claims = len(claims)
            tier1_claims = sum(1 for c in claims if int(getattr(c, "source_tier", 3)) == 1)

        credits_used = 0
        if budget_tracker and hasattr(budget_tracker, "get_current_burn"):
            burn = budget_tracker.get_current_burn()
            credits_used = burn.firecrawl_credits_used

        krr = round(queries_resolved_from_kg / total_agent_queries, 3) if total_agent_queries > 0 else None
        kur = round(claims_cited_in_briefings / total_claims_injected, 3) if total_claims_injected > 0 else None
        ecr = round(tier1_claims / total_claims, 3) if total_claims > 0 else None
        vpc = round(total_claims / credits_used, 3) if credits_used > 0 else None

        return {
            "metrics": {
                "knowledge_reuse_rate_krr": krr,
                "knowledge_utility_rate_kur": kur,
                "evidence_coverage_ratio_ecr": ecr,
                "value_per_credit_vpc": vpc
            },
            "targets": cls.TARGETS,
            "raw_counts": {
                "total_verified_claims": total_claims,
                "tier_1_statutory_claims": tier1_claims,
                "firecrawl_credits_expended": credits_used
            }
        }
