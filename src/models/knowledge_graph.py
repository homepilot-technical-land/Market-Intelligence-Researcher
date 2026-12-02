"""Knowledge Graph & Labeled Property Graph Models for HomePilot.

Implements Deliverable 2 of HomePilot Research Intelligence Architecture v2.
Follows the 5-Layer Knowledge Graph Architecture:
1. Canonical Entity Identity & Alias Resolution (Identity precedes intelligence)
2. Labeled Property Graph Relationships in MongoDB (Reification of relationships)
"""

from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field


class CanonicalEntity(BaseModel):
    """Canonical representation of a domain entity independent of labels/aliases."""
    canonical_id: str = Field(..., description="Unique stable IRI/UUID, e.g. ent_scheme_fhs")
    name: str = Field(..., description="Canonical standard name")
    entity_type: str = Field(
        ...,
        description="statutory_scheme, macroprudential_rule, municipal_authority, lender, credit_union, housing_development, audience_persona"
    )
    jurisdiction: str = Field(default="IE", description="Legal jurisdiction, e.g. IE, EU, or county code")
    aliases: List[str] = Field(default_factory=list, description="Common variations, acronyms, or colloquial names")
    definition: str = Field(default="", description="Official statutory or domain definition")
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def matches_term(self, term: str) -> bool:
        """Checks if a term matches the canonical name or any alias case-insensitively."""
        clean = term.strip().lower()
        if clean == self.name.lower() or clean == self.canonical_id.lower():
            return True
        return any(clean == alias.strip().lower() for alias in self.aliases)


class EntityRef(BaseModel):
    """Pointer to an entity within a relationship edge."""
    entity_id: str
    entity_type: str
    name: str


class KnowledgeRelationship(BaseModel):
    """A directed, typed, qualified edge between two canonical entities.
    
    Stored in the 'knowledge_relationships' collection in MongoDB.
    """
    relationship_id: str = Field(..., description="Unique identifier for the relationship")
    source_entity: EntityRef
    target_entity: EntityRef
    relationship_type: str = Field(
        ...,
        description="e.g. CAPS_BORROWING_CAPACITY, SUBSIDIZES_EQUITY, RESTRICTS_REGIONAL_PRICE, OPERATES_IN_COUNTY, OFFERS_MORTGAGE_PRODUCT, TARGETS_AUDIENCE"
    )
    qualifiers: Dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary attributes, e.g. income_multiplier, regional_cap_eur, equity_share_pct"
    )
    supporting_claim_ids: List[str] = Field(
        default_factory=list,
        description="List of verified atomic claim IDs establishing this edge"
    )
    confidence_score: float = Field(default=90.0, ge=0.0, le=100.0)
    status: str = Field(default="verified", description="verified, provisional, deprecated")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
