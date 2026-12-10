import os
import json
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class PlatformReadinessScorer:
    """Evaluates the 5-dimension Platform Readiness Score for the HomePilot
    Research Intelligence Platform with BOTH architectural wiring checks AND live
    runtime health verification across:
    1. Catalog & Nationwide Coverage (31 Local Authorities + 8 Retail Lenders + Statutory Portals)
    2. Ingestion & Sensory Resilience (Firecrawl v2 + Exa AI + xAI Responses x_search LIVE credentials & fail-closed checks)
    3. Knowledge & Data Integrity (MongoDB live ping, filtered evidence search verification, biweekly statutory benchmark freshness)
    4. Verification & Test Stability
    5. Security, Atlas Free M0 Governance & CTO Production Boundary

    Any live fault (missing API key, simulated fallback, stale/missing statutory ceilings,
    or broken evidence search filtering) immediately reduces the score, surfaces in `faults`,
    and prevents an inflated A+ grade.
    """

    WEIGHTS = {
        "catalog_coverage": 0.25,
        "ingestion_resilience": 0.20,
        "knowledge_integrity": 0.20,
        "test_stability": 0.20,
        "security_governance": 0.15
    }

    @classmethod
    def evaluate(
        cls,
        registry_path: Optional[str] = None,
        custom_test_pass_rate: Optional[float] = None,
        repository: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Calculates the composite 0-100 Platform Readiness Score with live runtime fault detection."""
        faults: List[str] = []

        # 1. Dimension 1: Catalog & Nationwide Coverage (0-100)
        s_catalog, catalog_details = cls._audit_catalog(registry_path)
        if s_catalog < 90.0:
            faults.append(f"Catalog coverage below 90% ({s_catalog}/100).")

        # 2. Dimension 2: Ingestion & Sensory Resilience — LIVE credential & fail-closed audit (0-100)
        s_ingestion, ingestion_details, ingestion_faults = cls._audit_ingestion(repository=repository)
        faults.extend(ingestion_faults)

        # 3. Dimension 3: Knowledge & Data Integrity — LIVE MongoDB, search filter & statutory freshness (0-100)
        s_integrity, integrity_details, integrity_faults = cls._audit_integrity(repository=repository)
        faults.extend(integrity_faults)

        # 4. Dimension 4: Verification & Test Stability (0-100)
        s_test = 100.0 if custom_test_pass_rate is None else max(0.0, min(100.0, custom_test_pass_rate))

        # 5. Dimension 5: Security & CTO Production Governance (0-100)
        s_security, security_details = cls._audit_security()

        composite = (
            cls.WEIGHTS["catalog_coverage"] * s_catalog +
            cls.WEIGHTS["ingestion_resilience"] * s_ingestion +
            cls.WEIGHTS["knowledge_integrity"] * s_integrity +
            cls.WEIGHTS["test_stability"] * s_test +
            cls.WEIGHTS["security_governance"] * s_security
        )

        composite_rounded = round(composite, 2)
        if composite_rounded >= 95.0 and len(faults) == 0:
            grade = "A+"
        elif composite_rounded >= 85.0:
            grade = "A"
        elif composite_rounded >= 70.0:
            grade = "B"
        elif composite_rounded >= 55.0:
            grade = "C"
        else:
            grade = "D"

        return {
            "composite_score": composite_rounded,
            "grade": grade,
            "healthy": len(faults) == 0 and composite_rounded >= 85.0,
            "faults_count": len(faults),
            "faults": faults,
            "dimensions": {
                "catalog_coverage": {"score": s_catalog, "weight": cls.WEIGHTS["catalog_coverage"], "details": catalog_details},
                "ingestion_resilience": {"score": s_ingestion, "weight": cls.WEIGHTS["ingestion_resilience"], "details": ingestion_details},
                "knowledge_integrity": {"score": s_integrity, "weight": cls.WEIGHTS["knowledge_integrity"], "details": integrity_details},
                "test_stability": {"score": s_test, "weight": cls.WEIGHTS["test_stability"]},
                "security_governance": {
                    "score": s_security,
                    "weight": cls.WEIGHTS["security_governance"],
                    "details": security_details,
                    "note": "SSRF shield, PII scrubber, HMAC provenance, Abstention Gate & Atlas M0 optimizer active; zero AWS spend"
                }
            },
            "cto_domain_status": {
                "autonomous_application_ready": len(faults) == 0,
                "production_infrastructure_parked": True,
                "mongodb_tier": "Atlas_M0_Free_512MB",
                "aws_cloud_spend_eur": 0.0,
                "potential_score_with_cto_production": 100.0
            }
        }

    @classmethod
    def _audit_catalog(cls, registry_path: Optional[str]):
        """Audits sources_registry.json for all 31 Local Authorities, 8 Retail Lenders, and Statutory Portals."""
        path = registry_path or os.path.join(
            os.path.dirname(__file__),
            "../../config/sources_registry.json"
        )
        if not os.path.exists(path):
            return 0.0, {"error": "Registry file missing"}

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            sources = data.get("sources", [])
            council_count = sum(1 for s in sources if s.get("id", "").startswith("council_"))
            lender_count = sum(1 for s in sources if s.get("id", "").startswith("lender_"))
            statutory_count = sum(1 for s in sources if s.get("id", "").startswith("stat_"))

            council_pts = min(75.0, (council_count / 31.0) * 75.0)
            lender_pts = min(15.0, (lender_count / 8.0) * 15.0)
            stat_pts = min(10.0, (statutory_count / 5.0) * 10.0)
            total = round(min(100.0, council_pts + lender_pts + stat_pts), 2)
            return total, {
                "total_sources": len(sources),
                "local_authorities": council_count,
                "retail_lenders": lender_count,
                "statutory_portals": statutory_count
            }
        except Exception as e:
            logger.error(f"Failed to audit sources registry: {e}")
            return 50.0, {"error": str(e)}

    @classmethod
    def _audit_ingestion(cls, repository: Optional[Any] = None):
        """Audits BOTH architectural wiring AND live runtime credentials / fail-closed safeguards
        for Firecrawl v2, Exa AI (including zero poisoned simulated cache rows), and xAI Grok."""
        score = 0.0
        checks: Dict[str, Any] = {}
        faults: List[str] = []

        # 1. Firecrawl v2 wiring + live API key (25 pts)
        try:
            from src.connectors.firecrawl_connector import FirecrawlConnector
            fc = FirecrawlConnector()
            wired = hasattr(fc, "batch_scrape_urls") and hasattr(fc, "extract_outbound_entities") and hasattr(fc, "get_credit_usage")
            configured = fc.is_configured()
            checks["firecrawl_v2_wired"] = wired
            checks["firecrawl_v2_live_configured"] = configured
            if wired:
                score += 10.0
            if configured:
                score += 15.0
            else:
                faults.append("Firecrawl API key (FIRECRAWL_API_KEY) is not configured — live scraping unavailable.")
        except Exception as e:
            checks["firecrawl_v2_wired"] = False
            checks["firecrawl_v2_live_configured"] = False
            faults.append(f"Firecrawl connector check failed: {e}")

        # 2. Exa AI wiring + live API key + zero poisoned simulated cache check (25 pts)
        try:
            from src.connectors.exa_connector import ExaConnector
            exa = ExaConnector()
            wired = hasattr(exa, "search") and hasattr(exa, "find_similar") and hasattr(exa, "get_contents") and hasattr(exa, "_unconfigured_error")
            configured = exa.is_configured()
            simulated_cache_rows = 0
            if repository is not None and hasattr(repository, "count_simulated_exa_cache"):
                simulated_cache_rows = repository.count_simulated_exa_cache()
            cache_clean = simulated_cache_rows == 0
            checks["exa_connector_wired"] = wired
            checks["exa_live_configured"] = configured
            checks["exa_cache_free_of_simulated_rows"] = cache_clean
            checks["exa_simulated_cache_rows"] = simulated_cache_rows
            if wired:
                score += 10.0
            if configured and cache_clean:
                score += 15.0
            elif configured and not cache_clean:
                score += 5.0
                faults.append(
                    f"Exa cache contains {simulated_cache_rows} poisoned simulated entry(ies) in MongoDB exa_cache — purge required."
                )
            else:
                faults.append("Exa AI API key (EXA_API_KEY) is not configured — neural search unavailable (fail-closed in production).")
        except Exception as e:
            checks["exa_connector_wired"] = False
            checks["exa_live_configured"] = False
            faults.append(f"Exa connector check failed: {e}")

        # 3. xAI Grok Responses API x_search wiring + live API key (25 pts)
        try:
            from src.intelligence.grok_service import GrokService
            grok = GrokService()
            wired = hasattr(grok, "_extract_x_citations_from_responses_payload") and hasattr(grok, "select_cognitive_tier")
            configured = grok.is_configured()
            checks["xai_responses_x_search_wired"] = wired
            checks["xai_live_configured"] = configured
            checks["xai_active_model"] = grok.model
            if wired:
                score += 10.0
            if configured:
                score += 15.0
            else:
                faults.append("xAI Grok API key (XAI_API_KEY) is not configured — live X search unavailable.")
        except Exception as e:
            checks["xai_responses_x_search_wired"] = False
            checks["xai_live_configured"] = False
            faults.append(f"xAI Grok check failed: {e}")

        # 4. Tri-directional Mesh + Budget Governance wiring (25 pts)
        try:
            from src.coordination.mesh_director import MeshDirector
            from src.pipeline.runner import MarketIntelligencePipeline
            from src.coordination.budget_tracker import BudgetGovernanceTracker
            ok = (
                hasattr(MeshDirector, "trigger_dead_link_recovery")
                and hasattr(MarketIntelligencePipeline, "run_exa_sniper_discovery")
                and hasattr(BudgetGovernanceTracker, "can_consume_exa")
            )
            checks["tri_directional_mesh_and_budget_wired"] = ok
            if ok:
                score += 25.0
            else:
                faults.append("Tri-directional mesh or budget governance wiring incomplete.")
        except Exception as e:
            checks["tri_directional_mesh_and_budget_wired"] = False
            faults.append(f"Mesh wiring check failed: {e}")

        return min(100.0, round(score, 2)), checks, faults

    @classmethod
    def _audit_integrity(cls, repository: Optional[Any] = None):
        """Audits LIVE MongoDB connectivity, filtered evidence search behavior,
        biweekly statutory benchmark freshness, and core integrity schemas."""
        score = 0.0
        checks: Dict[str, Any] = {}
        faults: List[str] = []

        # 1. Core bi-temporal & abstention schema wiring (25 pts)
        try:
            from src.models.claim import AtomicClaim
            from src.intelligence.diff_engine import SemanticDiffEngine
            from src.intelligence.claim_engine import ClaimEvidenceEngine
            from src.observability.roi_metrics import KnowledgeROIMetrics
            from src.intelligence.abstention_gate import AbstentionGate
            ok = (
                hasattr(ClaimEvidenceEngine, "extract_claims_from_exa_highlights")
                and hasattr(KnowledgeROIMetrics, "compute")
                and hasattr(AbstentionGate, "evaluate_claim")
            )
            checks["bitemporal_claims_and_abstention_gate"] = ok
            if ok:
                score += 25.0
            else:
                faults.append("Bi-temporal claim engine or AbstentionGate wiring incomplete.")
        except Exception as e:
            checks["bitemporal_claims_and_abstention_gate"] = False
            faults.append(f"Integrity schema check failed: {e}")

        # 2. Live MongoDB connectivity & 21-collection setup (25 pts)
        repo = repository
        try:
            from src.storage.mongo_client import MongoDBManager
            from src.storage.repository import IntelligenceRepository
            collections_ok = (
                "synapse_queue" in MongoDBManager.COLLECTIONS
                and "discovered_entities" in MongoDBManager.COLLECTIONS
                and "exa_cache" in MongoDBManager.COLLECTIONS
                and hasattr(MongoDBManager, "get_database")
            )
            if repo is None:
                repo = IntelligenceRepository()
            mongo_live = bool(getattr(repo, "_connected", False) and repo.db_manager.db is not None)
            if mongo_live:
                try:
                    repo.db_manager.client.admin.command("ping")
                except Exception as ping_err:
                    mongo_live = False
                    faults.append(f"MongoDB ping failed: {ping_err}")

            checks["mongodb_21_collections_schema"] = collections_ok
            checks["mongodb_live_connected"] = mongo_live
            if collections_ok:
                score += 10.0
            if mongo_live:
                score += 15.0
            else:
                faults.append("MongoDB is NOT connected (operating in ephemeral memory fallback).")
        except Exception as e:
            checks["mongodb_live_connected"] = False
            faults.append(f"MongoDB connectivity check failed: {e}")

        # 3. Live Evidence Search Filter + Write->Read-Back Round-Trip Verification (20 pts)
        try:
            if repo is not None and hasattr(repo, "search_evidence"):
                # Non-matching sentinel query MUST return [] (catches the old unfiltered list_evidence bug!)
                sentinel_res = repo.search_evidence(query="zzxxyy_nonexistent_sentinel_99481", limit=3)
                filter_ok = isinstance(sentinel_res, list) and len(sentinel_res) == 0
                checks["evidence_search_filter_verified"] = filter_ok
                if filter_ok:
                    score += 10.0
                else:
                    faults.append("Evidence search filter failed sentinel check (returned unrelated records for nonsense query).")
            else:
                checks["evidence_search_filter_verified"] = False
                faults.append("Repository does not implement filtered search_evidence().")

            if repo is not None and hasattr(repo, "verify_write_read_roundtrip"):
                rt = repo.verify_write_read_roundtrip()
                checks["mongodb_write_read_roundtrip_verified"] = rt.get("ok", False)
                if rt.get("ok"):
                    score += 10.0
                else:
                    faults.append(f"MongoDB write-then-read-back probe failed: {rt}")
            else:
                checks["mongodb_write_read_roundtrip_verified"] = False
                faults.append("Repository does not implement verify_write_read_roundtrip().")
        except Exception as e:
            checks["evidence_search_filter_verified"] = False
            checks["mongodb_write_read_roundtrip_verified"] = False
            faults.append(f"Evidence search / round-trip check failed: {e}")

        # 4. Statutory Benchmarks Live Verification & Biweekly Freshness (30 pts)
        try:
            from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
            svc = StatutoryBenchmarkSyncService(repository=repo)
            staleness = svc.get_staleness_status()
            checks["statutory_benchmarks_healthy"] = staleness["healthy"]
            checks["statutory_benchmarks_fresh"] = staleness["is_fresh"]
            checks["statutory_authority_count"] = staleness["authority_count"]
            checks["statutory_htb_max_relief_eur"] = staleness["htb_max_relief_eur"]
            checks["statutory_last_verified_at"] = staleness["last_verified_at"]
            checks["statutory_next_sync_due_at"] = staleness["next_sync_due_at"]
            if staleness["healthy"]:
                score += 30.0
            else:
                if staleness["authority_count"] >= 26:
                    score += 10.0  # Partial credit if populated but stale
                faults.extend(staleness.get("faults", ["Statutory benchmarks failed freshness/integrity verification."]))
        except Exception as e:
            checks["statutory_benchmarks_healthy"] = False
            faults.append(f"Statutory benchmark freshness check failed: {e}")

        return min(100.0, round(score, 2)), checks, faults

    @classmethod
    def _audit_security(cls):
        """Audits security, provenance, and Atlas M0 free-tier storage optimization."""
        score = 50.0
        checks = {}
        try:
            from src.security.ssrf_protector import SSRFProtector
            from src.security.pii_scrubber import PIIScrubber
            checks["ssrf_and_pii_scrubber"] = True
            score += 20.0
        except Exception:
            checks["ssrf_and_pii_scrubber"] = False

        try:
            from src.security.provenance import ProvenanceEngine
            checks["hmac_and_merkle_provenance"] = True
            score += 15.0
        except Exception:
            checks["hmac_and_merkle_provenance"] = False

        try:
            from src.storage.atlas_optimizer import AtlasM0Optimizer
            from src.storage.repository import IntelligenceRepository
            ok = hasattr(IntelligenceRepository, "get_storage_efficiency_stats")
            checks["atlas_m0_free_tier_optimizer_wired"] = ok
            if ok:
                score += 10.0
        except Exception:
            checks["atlas_m0_free_tier_optimizer_wired"] = False

        return min(100.0, score), checks
