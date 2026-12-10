"""End-to-End Integration & Interconnection Tests across all 5 Architecture Documents:
1. Firecrawl Standard Tier Implementation Research Blueprint
2. Exa AI Systemic Enhancement & Interconnector Architecture
3. HomePilot Synchronized Tri-Directional Intelligence Mesh
4. Non-Destructive Enhancement & Compatibility Matrix
5. Platform Readiness Score & Autonomous Execution Boundary (Atlas Free M0 / Zero AWS)
"""

import json
import os
import pytest
from fastapi.testclient import TestClient

from src.storage.mongo_client import MongoDBManager
from src.storage.repository import IntelligenceRepository
from src.coordination.budget_tracker import BudgetGovernanceTracker
from src.coordination.synapse_manager import SynapseManager
from src.coordination.mesh_director import MeshDirector
from src.connectors.exa_connector import ExaConnector
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.pipeline.runner import MarketIntelligencePipeline
from src.intelligence.claim_engine import ClaimEvidenceEngine
from src.intelligence.grok_service import GrokService
from src.intelligence.opportunity_engine import ResearchOpportunityEngine
from src.intelligence.authority_discovery import AuthoritySourceDiscoveryEngine
from src.intelligence.readiness_scorer import PlatformReadinessScorer
from src.observability.roi_metrics import KnowledgeROIMetrics
from src.scheduling.daemon import ProductionSchedulerDaemon
from src.models.document import ExtractedDocument
from src.models.claim import AtomicClaim, SourceTier
from src.security.provenance import ProvenanceEngine
from src.api.intelligence_api import app
from src import mcp_server


def test_registry_has_31_councils_8_lenders_and_statutory_portals():
    path = os.path.join(os.path.dirname(__file__), "../config/sources_registry.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    sources = data["sources"]
    councils = [s for s in sources if s["id"].startswith("council_")]
    lenders = [s for s in sources if s["id"].startswith("lender_")]
    cus = [s for s in sources if s["id"].startswith("cu_")]
    stats = [s for s in sources if s["id"].startswith("stat_")]

    assert len(councils) == 31
    assert len(lenders) == 8
    assert len(cus) >= 3
    assert len(stats) >= 6
    assert len(sources) >= 83


def test_standard_tier_budget_governance_and_exa_tracking():
    tracker = BudgetGovernanceTracker(tier="standard")
    burn = tracker.get_current_burn()

    assert burn.active_tier == "standard"
    assert burn.firecrawl_credit_limit == 100000
    assert burn.xai_budget_limit_usd == 54.0
    assert burn.exa_budget_limit_usd == 54.0

    allowed, _ = tracker.can_consume_exa(estimated_cost_usd=0.005)
    assert allowed is True
    tracker.record_exa_consumption(cost_usd=0.005, endpoint="search", query="Meath affordable housing")
    updated = tracker.get_current_burn()
    assert updated.exa_queries_used == 1
    assert updated.exa_cost_usd == 0.005


def test_mongodb_21_collections_and_atlas_m0_repository_compression():
    assert "synapse_queue" in MongoDBManager.COLLECTIONS
    assert "discovered_entities" in MongoDBManager.COLLECTIONS
    assert "exa_cache" in MongoDBManager.COLLECTIONS
    assert hasattr(MongoDBManager, "get_database")

    repo = IntelligenceRepository()
    large_markdown = "Statutory Housing Circular 14/2026 Affordable Purchase Cap €385,000. " * 400
    assert len(large_markdown.encode("utf-8")) > 10 * 1024

    doc = ExtractedDocument.create(
        source_id="council_meath",
        url="https://www.meath.ie/housing/circular-14-2026",
        markdown=large_markdown,
        title="Meath Statutory Circular"
    )
    repo.save_document(doc)

    # Verify Atlas M0 zlib compression occurred in storage
    stats = repo.get_storage_efficiency_stats()
    assert stats["documents_compressed"] >= 1
    assert stats["bytes_saved_by_zlib"] > 0

    # Verify transparent decompression on read
    restored = repo.get_latest_document_by_url("https://www.meath.ie/housing/circular-14-2026")
    assert restored is not None
    assert restored.markdown == large_markdown


def test_exa_connector_cache_ssrf_and_budget_interconnection():
    repo = IntelligenceRepository()
    tracker = BudgetGovernanceTracker(tier="standard", repository=repo)
    exa = ExaConnector(api_key="", repository=repo, budget_tracker=tracker)

    # 1. SSRF blocks private/metadata endpoints
    ssrf_res = exa.find_similar(url="http://169.254.169.254/latest/meta-data/")
    assert ssrf_res["success"] is False
    assert "SSRF" in ssrf_res["error"]

    # 2. First call populates exa_cache; second call hits cache
    res1 = exa.search(query="Meath affordable housing income caps", include_domains=["meath.ie"], num_results=1)
    assert res1["success"] is True
    assert not res1.get("cache_hit")

    res2 = exa.search(query="Meath affordable housing income caps", include_domains=["meath.ie"], num_results=1)
    assert res2["success"] is True
    assert res2.get("cache_hit") is True


def test_sequences_a_b_c_d_e_end_to_end_closed_loop():
    repo = IntelligenceRepository()
    pipeline = MarketIntelligencePipeline(repository=repo)
    pipeline.load_sources_from_registry("config/sources_registry.json")

    daemon = ProductionSchedulerDaemon(repository=repo, pipeline=pipeline)
    mesh = daemon.mesh_director
    mesh.synapse.clear()

    # Sequence A: Exa Sniper Pre-Scrape Discovery
    urls = pipeline.run_exa_sniper_discovery(
        source_id="council_meath",
        semantic_query="Meath Affordable Housing Scheme income caps",
        num_results=2
    )
    assert len(urls) >= 1
    assert mesh.synapse.get_queue_stats()["PENDING"] >= 1

    # Sequence B: Lateral Cross-County Propagation (/findSimilar)
    auth = AuthoritySourceDiscoveryEngine(repository=repo)
    candidates = auth.propagate_exemplar_across_counties(
        exemplar_url="https://www.meath.ie/housing/affordable-scheme",
        exa_connector=daemon.exa_connector,
        mesh_director=mesh,
        num_results=3
    )
    assert len(candidates) == 3

    # Sequence C: Autonomous Contradiction Adjudication -> Mesh STATUTORY_ADJUDICATION
    claim_engine = daemon.claim_engine
    c1 = AtomicClaim(
        claim_id="clm_lahl_bank_test",
        canonical_entity_id="ent_scheme_lahl",
        predicate="has_interest_rate_pct",
        value=4.0,
        qualifiers={"county": "Meath"},
        source_url="https://www.bank-example.ie/rates",
        source_tier=SourceTier.TIER_2_FINANCIAL
    )
    c2 = AtomicClaim(
        claim_id="clm_lahl_broker_test",
        canonical_entity_id="ent_scheme_lahl",
        predicate="has_interest_rate_pct",
        value=3.35,
        qualifiers={"county": "Meath"},
        source_url="https://www.broker-example.ie/rates",
        source_tier=SourceTier.TIER_2_FINANCIAL
    )
    claim_engine.process_and_reconcile_claim(c1)
    _, alerts = claim_engine.process_and_reconcile_claim(c2)
    assert any("MESH_DISPATCHED" in a for a in alerts)

    # Sequence D: Zero-Token Fast-Path Extraction from Exa Highlights
    exa_res = daemon.exa_connector.search(
        query="Revenue Help to Buy maximum relief up to €35,000 purchase price cap €500,000",
        include_domains=["revenue.ie"],
        num_results=2,
        contents={"highlights": {"numSentences": 4}}
    )
    fast_claims = claim_engine.extract_claims_from_exa_highlights(exa_res)
    assert len(fast_claims) >= 1
    assert all(c.provenance_chain.get("hmac_signature") for c in fast_claims)
    assert all(c.provenance_chain.get("extraction_channel") == "exa_fast_path_highlights" for c in fast_claims)

    # Sequence E: 12-Hour Exa Horizon Canary Radar & Synapse Mesh Cycle
    radar_res = daemon.execute_horizon_canary_radar_job()
    assert radar_res["status"] == "success"
    assert radar_res["canary_signals_detected"] >= 1

    mesh_res = daemon.execute_synapse_mesh_cycle_job(max_tasks=5)
    assert mesh_res["status"] == "success"
    assert mesh_res["processed_count"] >= 1


def test_grok_three_tier_harness_and_active_mesh_commander():
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()
    mesh = MeshDirector(synapse_manager=synapse)
    grok = GrokService(api_key="", mesh_director=mesh)

    # Tier 0: Noise discarded at $0 cost
    t0 = grok.select_cognitive_tier("Dog license renewal and park opening hours")
    assert t0["tier"] == 0
    assert t0["estimated_cost_usd"] == 0.0

    # Tier 1: Standard housing content
    t1 = grok.select_cognitive_tier("Help to Buy maximum relief €30,000 for new builds")
    assert t1["tier"] == 1

    # Tier 2: Contradiction escalation
    t2 = grok.select_cognitive_tier("Rate conflict 3.35% vs 4.0%", has_contradiction=True)
    assert t2["tier"] == 2
    assert t2["model"] == "grok-4.20-0309-reasoning"

    # Tier 3: Opportunity spawner
    t3 = grok.select_cognitive_tier("Generate county gap queries", is_opportunity_spawn=True)
    assert t3["tier"] == 3
    assert t3["model"] == "grok-4.20-0309-reasoning"

    # Active Cognitive Commander dispatching to Synapse Mesh
    d1 = grok.direct_sensory_investigation("S.I. No. 412/2025 LAHL rate cap", needs_full_table=False)
    assert d1["dispatched"] is True
    assert d1["directive_type"] == "REQUEST_EXA_SNIPPET"

    d2 = grok.direct_sensory_investigation("https://www.gov.ie/housing/annex-b", needs_full_table=True)
    assert d2["dispatched"] is True
    assert d2["directive_type"] == "REQUEST_FIRECRAWL_DEEP"


def test_fastapi_and_mcp_interconnected_endpoints_and_roi_metrics():
    client = TestClient(app)

    # 1. Readiness & ROI endpoint
    r_ready = client.get("/api/v1/intelligence/readiness")
    assert r_ready.status_code == 200
    body = r_ready.json()
    assert body["readiness"]["composite_score"] >= 95.0
    assert body["readiness"]["grade"] == "A+"
    assert "roi_metrics" in body
    assert "atlas_m0_storage" in body

    # 2. Mesh status & cycle execution
    r_mesh = client.get("/api/v1/intelligence/mesh/status")
    assert r_mesh.status_code == 200
    assert "queue_stats" in r_mesh.json()

    r_exa = client.post("/api/v1/intelligence/exa/search", json={
        "query": "Meath affordable housing scheme 2026",
        "num_results": 2,
        "enqueue_to_mesh": True
    })
    assert r_exa.status_code == 200
    assert r_exa.json()["success"] is True

    r_sim = client.post("/api/v1/intelligence/exa/find-similar", json={
        "url": "https://www.meath.ie/housing/affordable-scheme",
        "num_results": 2,
        "enqueue_to_mesh": True
    })
    assert r_sim.status_code == 200
    assert r_sim.json()["success"] is True

    r_cycle = client.post("/api/v1/intelligence/mesh/run-cycle?max_tasks=3")
    assert r_cycle.status_code == 200
    assert r_cycle.json()["error_count"] == 0

    # 3. Merkle-rooted county dossier
    r_dossier = client.get("/api/v1/intelligence/dossiers/Meath")
    assert r_dossier.status_code == 200
    assert len(r_dossier.json()["merkle_root"]) == 64

    # 4. Cryptographic Provenance Verification endpoint
    sig = ProvenanceEngine.sign_claim("clm_1", "lti_ratio", 4.0, "https://centralbank.ie", "2026-01-01")
    r_prov = client.post("/api/v1/intelligence/provenance/verify", json={
        "claim_id": "clm_1",
        "predicate": "lti_ratio",
        "value": 4.0,
        "source_url": "https://centralbank.ie",
        "effective_date": "2026-01-01",
        "signature": sig
    })
    assert r_prov.status_code == 200
    assert r_prov.json()["signature_valid"] is True

    # 5. MCP Server Tools
    mcp_ready = mcp_server.get_platform_readiness_score()
    assert mcp_ready["readiness"]["composite_score"] >= 95.0

    mcp_exa = mcp_server.exa_neural_search("First Home Scheme caps Meath", num_results=1)
    assert mcp_exa["success"] is True

    mcp_dir = mcp_server.dispatch_grok_mesh_directive("Statutory cap verification", needs_full_table=False)
    assert mcp_dir["dispatched"] is True

    mcp_cyc = mcp_server.run_synchronized_mesh_cycle(max_tasks=3)
    assert mcp_cyc["error_count"] == 0

    # 6. KnowledgeROIMetrics calculation
    roi = KnowledgeROIMetrics.compute(
        queries_resolved_from_kg=70,
        total_agent_queries=100,
        claims_cited_in_briefings=80,
        total_claims_injected=100
    )
    assert roi["metrics"]["knowledge_reuse_rate_krr"] == 0.7
    assert roi["metrics"]["knowledge_utility_rate_kur"] == 0.8


def test_atlas_m0_four_policy_retention_rules_6m_1m_3m():
    from datetime import datetime, timezone, timedelta

    repo = IntelligenceRepository()
    stats = repo.get_storage_efficiency_stats()
    ret = stats["retention_policy"]

    # Verify exact policy windows (No duplicate markdown, 6m / 1m / 3m)
    assert ret["document_versions_store_markdown"] is False
    assert ret["raw_markdown_retention_days"] == 180
    assert ret["synapse_completed_retention_days"] == 30
    assert ret["operational_logs_retention_days"] == 90

    # Rule 1: document_versions must NOT store duplicate markdown body
    doc = ExtractedDocument.create(
        source_id="council_donegal",
        url="https://www.donegalcoco.ie/housing/affordable-2026",
        markdown="# Donegal Housing Policy\nDetailed statutory terms for affordable homes.",
        title="Donegal Housing Policy"
    )
    repo.save_document(doc)
    ver_id = f"{doc.doc_id}_v{doc.version}"
    ver_record = repo._store["document_versions"][ver_id]
    assert "markdown" not in ver_record
    assert ver_record["content_hash"] == doc.content_hash
    assert ver_record["markdown_bytes"] > 0

    # Rule 2: 6-Month (180-day) raw markdown pruning preserves url + content_hash
    future_179d = datetime.now(timezone.utc) + timedelta(days=179)
    assert repo.prune_expired_raw_markdown(retention_days=180, reference_time=future_179d) == 0
    still_present = repo.get_latest_document_by_url("https://www.donegalcoco.ie/housing/affordable-2026")
    assert still_present is not None and "Donegal Housing Policy" in still_present.markdown

    future_181d = datetime.now(timezone.utc) + timedelta(days=181)
    assert repo.prune_expired_raw_markdown(retention_days=180, reference_time=future_181d) == 1
    pruned_doc = repo.get_latest_document_by_url("https://www.donegalcoco.ie/housing/affordable-2026")
    assert pruned_doc is not None
    assert pruned_doc.markdown == ""
    assert pruned_doc.content_hash == doc.content_hash  # Hash preserved permanently!

    # Rule 3: 1-Month (30-day) TTL on COMPLETED/FAILED synapse tasks (keeps PENDING)
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()
    t_done = synapse.enqueue_task("EXA_NEURAL_HUNT", {"query": "test"}, priority=2)
    t_pending = synapse.enqueue_task("EXA_NEURAL_HUNT", {"query": "pending"}, priority=2)
    synapse.dequeue_task()
    synapse.complete_task(t_done, {"ok": True})

    # Not purged at 29 days
    assert synapse.purge_expired_tasks(retention_days=30, reference_time=datetime.now(timezone.utc) + timedelta(days=29)) == 0
    # Purged at 31 days; PENDING task untouched
    assert synapse.purge_expired_tasks(retention_days=30, reference_time=datetime.now(timezone.utc) + timedelta(days=31)) == 1
    assert synapse.get_queue_stats()["COMPLETED"] == 0
    assert synapse.get_queue_stats()["PENDING"] == 1


def test_all_ireland_31_authorities_generalizations():
    from src.connectors.ireland_authorities import is_local_authority_url

    # Non-coco.ie council domains must all be recognized
    for domain in ["fingal.ie", "sdcc.ie", "wicklow.ie", "laois.ie", "offaly.ie", "carlow.ie", "limerick.ie", "mayo.ie", "monaghan.ie", "galway.ie"]:
        url = f"https://www.{domain}/housing/affordable"
        assert is_local_authority_url(url) is True

    # Tier 1 authority classification & All-Ireland FHS county extraction
    repo = IntelligenceRepository()
    ce = ClaimEvidenceEngine(repository=repo)
    assert ce.determine_source_tier("https://www.fingal.ie/housing") == SourceTier.TIER_1_STATUTORY
    assert ce.determine_source_tier("https://www.mayo.ie/housing") == SourceTier.TIER_1_STATUTORY
    assert ce.determine_source_tier("https://www.sdcc.ie/en/services/housing/") == SourceTier.TIER_1_STATUTORY

    claims = ce.extract_claims_from_text(
        text="Under the First Home Scheme in Donegal the price cap is €350,000 and in Kerry it is €350,000.",
        source_url="https://www.firsthomescheme.ie/caps"
    )
    counties_found = {c.qualifiers.get("county") for c in claims}
    assert "Donegal" in counties_found
    assert "Kerry" in counties_found

    # Outbound entity extractor recognizes non-coco.ie council portals for lateral expansion
    entities = FirecrawlConnector.extract_outbound_entities(
        markdown="See regional details on [Fingal](https://www.fingal.ie/housing) and [Mayo](https://www.mayo.ie/housing).",
        source_url="https://www.gov.ie/housing"
    )
    council_actions = [e for e in entities if e.get("suggested_action") == "EXA_SIMILARITY_EXPANSION"]
    assert len(council_actions) == 2

    # Dynamic source-aware sniper discovery works without a hardcoded semantic_query
    pipeline = MarketIntelligencePipeline(repository=repo)
    pipeline.load_sources_from_registry("config/sources_registry.json")
    discovered = pipeline.run_exa_sniper_discovery(source_id="lender_aib", num_results=1)
    assert len(discovered) >= 1

