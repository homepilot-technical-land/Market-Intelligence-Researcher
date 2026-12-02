"""Atomic Claim & Evidence Schema for HomePilot.

Implements Deliverable 4 of HomePilot Research Intelligence Architecture v2.
Models individual empirical facts with explicit source tiering, bi-temporal validity,
and verification/contradiction lifecycle status.
"""

from enum import Enum, IntEnum
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Union
from pydantic import BaseModel, Field

from src.models.temporal import BiTemporalRecord


class SourceTier(IntEnum):
    """Hierarchy of source authority in the Irish housing and regulatory domain."""
    TIER_1_STATUTORY = 1       # Irish Statute Book, Gov.ie, Revenue.ie, Central Bank, Local Authorities
    TIER_2_FINANCIAL = 2       # Retail Banks, Credit Unions, BPFI, CCPC
    TIER_3_INDUSTRY_MEDIA = 3  # Major media, Daft.ie, MyHome.ie, legal/broker advisories
    TIER_4_COMMUNITY = 4       # Discussion boards, forums, social sentiment


class VerificationStatus(str, Enum):
    UNVERIFIED = "unverified"
    CORROBORATED = "corroborated"
    CONTESTED = "contested"
    REFUTED = "refuted"


class AtomicClaim(BaseModel):
    """An atomic, falsifiable assertion extracted from an ingested source."""
    claim_id: str = Field(..., description="Unique ID, e.g. clm_fhs_cap_meath_425k")
    canonical_entity_id: str = Field(..., description="Target canonical entity ID, e.g. ent_scheme_fhs")
    predicate: str = Field(
        ...,
        description="Relationship or property asserted, e.g. has_regional_price_cap_eur, has_max_lti_multiplier"
    )
    value: Union[float, int, str, bool, Dict[str, Any]] = Field(
        ...,
        description="The asserted value"
    )
    qualifiers: Dict[str, Any] = Field(
        default_factory=dict,
        description="Contextual constraints, e.g. county, property_type, applicant_type"
    )
    temporal_validity: BiTemporalRecord = Field(
        default_factory=BiTemporalRecord,
        description="Bi-temporal tracking (valid time and transaction time)"
    )
    source_url: str = Field(..., description="URL where claim was extracted")
    source_tier: SourceTier = Field(
        default=SourceTier.TIER_3_INDUSTRY_MEDIA,
        description="Authority tier of the publishing source"
    )
    provenance_chain: Dict[str, Any] = Field(
        default_factory=dict,
        description="Extraction trace: raw_excerpt, extractor_id, extraction_timestamp"
    )
    confidence_score: float = Field(default=80.0, ge=0.0, le=100.0)
    verification_status: VerificationStatus = Field(
        default=VerificationStatus.UNVERIFIED,
        description="unverified, corroborated, contested, or refuted"
    )
    corroborating_claim_ids: List[str] = Field(default_factory=list)
    conflicting_claim_ids: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def conflicts_with(self, other: "AtomicClaim") -> bool:
        """Determines if this claim asserts a conflicting value for the same entity and predicate."""
        if self.canonical_entity_id != other.canonical_entity_id:
            return False
        if self.predicate != other.predicate:
            return False

        # Compare common qualifiers (e.g. same county)
        for key in ["county", "property_type", "applicant_type"]:
            if key in self.qualifiers and key in other.qualifiers:
                if str(self.qualifiers[key]).strip().lower() != str(other.qualifiers[key]).strip().lower():
                    return False  # Distinct scopes, not a direct conflict

        # Values conflict if they differ
        return self.value != other.value
