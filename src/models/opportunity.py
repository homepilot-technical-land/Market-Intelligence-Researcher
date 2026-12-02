"""Research Opportunity Model for HomePilot.

Implements Deliverable 5 of HomePilot Research Intelligence Architecture v2.
Tracks autonomously discovered knowledge gaps, outdated facts, and contested claims,
and stores multi-perspective research queries (corroborative, downstream market, buyer friction).
"""

from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field


class ResearchOpportunity(BaseModel):
    """An autonomously generated research task aimed at resolving a knowledge deficit."""
    opportunity_id: str = Field(..., description="Unique opportunity ID, e.g. opp_fhs_cap_conflict_meath")
    opportunity_type: str = Field(
        ...,
        description="contradiction_resolution, temporal_expiration, blind_spot_coverage, rate_drift"
    )
    title: str = Field(..., description="Short summary of research objective")
    description: str = Field(..., description="Detailed rationale for why this research is required")
    target_entity_id: Optional[str] = Field(default=None, description="Related canonical entity, if any")
    target_county: Optional[str] = Field(default=None, description="Specific Irish county focus, if applicable")
    priority_score: float = Field(default=75.0, ge=0.0, le=100.0)
    
    # 3-Class Multi-Perspective Query Set
    corroborative_queries: List[str] = Field(
        default_factory=list,
        description="Queries aimed at primary statutory/official confirmation"
    )
    downstream_market_queries: List[str] = Field(
        default_factory=list,
        description="Queries analyzing impact on buyer deposits, prices, and purchasing power"
    )
    friction_queries: List[str] = Field(
        default_factory=list,
        description="Queries uncovering buyer bottlenecks, legal fees, and operational hurdles"
    )

    status: str = Field(default="pending", description="pending, dispatched, completed, dismissed")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
