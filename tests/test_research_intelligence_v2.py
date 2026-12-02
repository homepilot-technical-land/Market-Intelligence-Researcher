"""Comprehensive test suite for HomePilot Research Intelligence Architecture v2.

Verifies:
1. Bi-Temporal Intelligence Model (Valid time vs Transaction time)
2. Canonical Entity Identity & Alias Resolution
3. Labeled Property Graph Relationships in MongoDB
4. Claim-Level Evidence Engine (Extraction, Corroboration & Contradiction Resolution)
5. Firecrawl Batch Scraping & SHA-256 Content Hashing
6. Autonomous Research Opportunity Engine (3-Class Query Architecture & Blind Spot Detection)
7. Standalone All-Ireland Intelligence REST API
"""

import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from src.models.temporal import BiTemporalRecord, ValidTime, TransactionTime, LifecycleStatus
from src.models.knowledge_graph import CanonicalEntity, EntityRef, KnowledgeRelationship
from src.models.claim import AtomicClaim, SourceTier, VerificationStatus
from src.models.opportunity import ResearchOpportunity
from src.storage.repository import IntelligenceRepository
from src.intelligence.claim_engine import ClaimEvidenceEngine
from src.intelligence.opportunity_engine import ResearchOpportunityEngine
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.api.intelligence_api import app


@pytest.fixture
def repo():
    return IntelligenceRepository()


@pytest.fixture
def claim_engine(repo):
    return ClaimEvidenceEngine(repository=repo)


@pytest.fixture
def opportunity_engine(repo):
    return ResearchOpportunityEngine(repository=repo)


# =========================================================================
# 1. Bi-Temporal Intelligence Model Tests
# =========================================================================
def test_bitemporal_validity_lifecycle():
    now = datetime.now(timezone.utc)
    past = now - timedelta(days=30)
    future = now + timedelta(days=365)

    record = BiTemporalRecord(
        valid_time=ValidTime(
            effective_date=past,
            expiry_date=future,
            review_date=now + timedelta(days=90)
        ),
        lifecycle_status=LifecycleStatus.ACTIVE
    )

    # Active now
    assert record.is_active_at(now) is True
    assert record.is_current() is True

    # Check date before effective date
    ancient = now - timedelta(days=60)
    assert record.is_active_at(ancient) is False

    # Check superseding
    record.supersede(superseded_at=now, recorded_by="test_suite")
    assert record.lifecycle_status == LifecycleStatus.SUPERSEDED
    assert record.is_current() is False
    assert record.is_active_at(now) is False


# =========================================================================
# 2. Canonical Entity & Knowledge Graph Tests
# =========================================================================
def test_canonical_entity_alias_resolution(repo):
    entity = CanonicalEntity(
        canonical_id="ent_scheme_fhs_test",
        name="First Home Scheme",
        entity_type="statutory_scheme",
        aliases=["FHS", "Shared Equity Scheme", "FHS Equity"]
    )
    repo.save_canonical_entity(entity)

    # Look up by exact name
    resolved = repo.resolve_entity_by_alias("First Home Scheme")
    assert resolved is not None
    assert resolved.canonical_id == "ent_scheme_fhs_test"

    # Look up by alias
    resolved_alias = repo.resolve_entity_by_alias("FHS")
    assert resolved_alias is not None
    assert resolved_alias.canonical_id == "ent_scheme_fhs_test"

    # Case insensitive
    resolved_ci = repo.resolve_entity_by_alias("shared equity scheme")
    assert resolved_ci is not None
    assert resolved_ci.canonical_id == "ent_scheme_fhs_test"


def test_knowledge_relationships_traversal(repo):
    rel = KnowledgeRelationship(
        relationship_id="rel_cbi_lti_ftb_test",
        source_entity=EntityRef(
            entity_id="ent_cbi_lti_4x",
            entity_type="macroprudential_rule",
            name="Central Bank 4.0x LTI"
        ),
        target_entity=EntityRef(
            entity_id="seg_commuter_ftb",
            entity_type="audience_persona",
            name="Commuter Belt FTB"
        ),
        relationship_type="CAPS_BORROWING_CAPACITY",
        qualifiers={"income_multiplier": 4.0, "exemption_quota": 0.15}
    )
    repo.save_relationship(rel)

    # Traverse by source
    edges_from_source = repo.find_relationships_by_entity("ent_cbi_lti_4x", direction="source")
    assert len(edges_from_source) >= 1
    assert edges_from_source[0].relationship_type == "CAPS_BORROWING_CAPACITY"

    # Traverse by target
    edges_to_target = repo.find_relationships_by_entity("seg_commuter_ftb", direction="target")
    assert len(edges_to_target) >= 1
    assert edges_to_target[0].source_entity.entity_id == "ent_cbi_lti_4x"


# =========================================================================
# 3. Claim Evidence Engine & Contradiction Resolution Tests
# =========================================================================
def test_claim_extraction_and_source_tiering(claim_engine):
    sample_text = """
    Under the official Help to Buy Scheme, first-time buyers can claim a maximum relief of up to €30,000.
    The property purchase price ceiling remains €500,000 for eligible newly built homes.
    For the First Home Scheme, Meath has a regional price cap of €425,000 for starter houses.
    Central Bank rules allow borrowing up to 4.0x gross income for first-time buyers.
    """
    claims = claim_engine.extract_claims_from_text(
        text=sample_text,
        source_url="https://www.revenue.ie/en/property/help-to-buy-incentive/index.aspx"
    )

    assert len(claims) >= 3
    # Verify source tiering
    assert claims[0].source_tier == SourceTier.TIER_1_STATUTORY

    predicates = [c.predicate for c in claims]
    assert "has_maximum_relief_eur" in predicates
    assert "has_maximum_purchase_price_eur" in predicates
    assert "has_max_lti_multiplier" in predicates


def test_corroboration_and_contradiction_resolution(claim_engine):
    # 1. First claim from an industry blog (Tier 3) with an incorrect Meath cap (€400,000)
    blog_claim = AtomicClaim(
        claim_id="clm_blog_meath_fhs",
        canonical_entity_id="ent_scheme_fhs",
        predicate="has_regional_price_cap_eur",
        value=400000,
        qualifiers={"county": "Meath", "property_type": "house"},
        source_url="https://www.proper.ie/blog/fhs-meath",
        source_tier=SourceTier.TIER_3_INDUSTRY_MEDIA,
        confidence_score=75.0
    )
    claim_engine.process_and_reconcile_claim(blog_claim)

    # 2. Second claim from official Gov.ie / Revenue (Tier 1) asserting €425,000
    official_claim = AtomicClaim(
        claim_id="clm_gov_meath_fhs",
        canonical_entity_id="ent_scheme_fhs",
        predicate="has_regional_price_cap_eur",
        value=425000,
        qualifiers={"county": "Meath", "property_type": "house"},
        source_url="https://www.firsthomescheme.ie/about/price-caps/",
        source_tier=SourceTier.TIER_1_STATUTORY,
        confidence_score=95.0
    )
    reconciled_official, alerts = claim_engine.process_and_reconcile_claim(official_claim)

    # Statutory supremacy: Tier 1 refutes Tier 3
    assert reconciled_official.verification_status == VerificationStatus.CORROBORATED
    updated_blog = claim_engine.repo.get_claim("clm_blog_meath_fhs")
    assert updated_blog.verification_status == VerificationStatus.REFUTED
    assert updated_blog.temporal_validity.lifecycle_status == LifecycleStatus.SUPERSEDED


# =========================================================================
# 4. Firecrawl Connector Batching & Hashing Tests
# =========================================================================
def test_firecrawl_batch_scrape_and_content_hashing():
    connector = FirecrawlConnector()
    text1 = "# Dublin Housing Scheme\nGuidelines on grants."
    text2 = "# Dublin Housing Scheme\nGuidelines on grants."
    text3 = "# Dublin Housing Scheme\nRevised 2026 guidelines on grants."

    hash1 = connector.compute_content_hash(text1)
    hash2 = connector.compute_content_hash(text2)
    hash3 = connector.compute_content_hash(text3)

    assert hash1 == hash2
    assert hash1 != hash3
    assert connector.is_content_unchanged(text2, hash1) is True
    assert connector.is_content_unchanged(text3, hash1) is False

    # Batch scrape simulation
    urls = [
        "https://www.meath.ie/council/your-council/housing/affordable-housing",
        "https://www.kildarecoco.ie/AllServices/Housing/AffordableHousing/"
    ]
    batch_res = connector.batch_scrape_urls(urls)
    assert len(batch_res) == 2
    for item in batch_res:
        assert item["success"] is True
        assert "content_hash" in item
        assert len(item["content_hash"]) == 64  # SHA-256 length


# =========================================================================
# 5. Autonomous Research Opportunity Engine Tests
# =========================================================================
def test_opportunity_engine_gap_detection(opportunity_engine, repo):
    # Create a contested claim to trigger opportunity generation
    c1 = AtomicClaim(
        claim_id="clm_conflict_a",
        canonical_entity_id="ent_scheme_htb",
        predicate="has_maximum_relief_eur",
        value=30000,
        source_url="https://www.revenue.ie",
        source_tier=SourceTier.TIER_1_STATUTORY,
        verification_status=VerificationStatus.CONTESTED
    )
    c2 = AtomicClaim(
        claim_id="clm_conflict_b",
        canonical_entity_id="ent_scheme_htb",
        predicate="has_maximum_relief_eur",
        value=35000,
        source_url="https://www.brokerblog.ie",
        source_tier=SourceTier.TIER_3_INDUSTRY_MEDIA,
        verification_status=VerificationStatus.CONTESTED
    )
    repo.save_claim(c1)
    repo.save_claim(c2)

    opps = opportunity_engine.scan_for_opportunities()
    assert len(opps) >= 1

    # Check 3-Class Query Set on the generated opportunities
    opp = opps[0]
    assert len(opp.corroborative_queries) >= 1
    assert len(opp.downstream_market_queries) >= 1
    assert len(opp.friction_queries) >= 1

    # Verify query structure
    assert any("site:" in q for q in opp.corroborative_queries)


# =========================================================================
# 6. Standalone All-Ireland Intelligence API Tests
# =========================================================================
def test_standalone_intelligence_api_endpoints():
    client = TestClient(app)

    # 1. Extract claims via POST
    extract_payload = {
        "text": "Help to Buy maximum relief is €30,000 for new builds with purchase price cap €500,000.",
        "source_url": "https://www.revenue.ie/test-url"
    }
    res_extract = client.post("/api/v1/intelligence/claims/extract", json=extract_payload)
    assert res_extract.status_code == 200
    data_extract = res_extract.json()
    assert data_extract["total_claims_extracted"] >= 1

    # 2. Query claims via GET
    res_claims = client.get("/api/v1/intelligence/claims?entity_id=ent_scheme_htb")
    assert res_claims.status_code == 200
    claims_data = res_claims.json()
    assert claims_data["count"] >= 1

    # 3. Create relationship via POST
    rel_payload = {
        "relationship_id": "rel_test_fhs_meath",
        "source_entity_id": "ent_scheme_fhs",
        "source_entity_type": "statutory_scheme",
        "source_name": "First Home Scheme",
        "target_entity_id": "ent_county_meath",
        "target_entity_type": "municipal_authority",
        "target_name": "Meath County Council",
        "relationship_type": "RESTRICTS_REGIONAL_PRICE",
        "qualifiers": {"price_cap_eur": 425000}
    }
    res_rel = client.post("/api/v1/intelligence/relationships", json=rel_payload)
    assert res_rel.status_code == 200
    assert res_rel.json()["status"] == "saved"

    # 4. Query relationships via GET
    res_get_rel = client.get("/api/v1/intelligence/relationships?entity_id=ent_scheme_fhs")
    assert res_get_rel.status_code == 200
    assert res_get_rel.json()["count"] >= 1

    # 5. Query opportunities via GET
    res_opps = client.get("/api/v1/intelligence/opportunities")
    assert res_opps.status_code == 200

    # 6. Query all-Ireland county dossier
    res_dossier = client.get("/api/v1/intelligence/dossiers/Meath")
    assert res_dossier.status_code == 200
    dossier = res_dossier.json()
    assert dossier["county"] == "Meath"
    assert "local_authority_portal" in dossier
    assert "market_metrics" in dossier
