import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Header, Depends
from typing import Dict, Any, List, Optional, Tuple
from pydantic import BaseModel

from src.storage.repository import IntelligenceRepository
from src.pipeline.runner import MarketIntelligencePipeline
from src.intelligence.authority_discovery import AuthoritySourceDiscoveryEngine
from src.intelligence.grok_service import GrokService
from src.intelligence.claim_engine import ClaimEvidenceEngine
from src.intelligence.opportunity_engine import ResearchOpportunityEngine
from src.intelligence.readiness_scorer import PlatformReadinessScorer
from src.security.provenance import ProvenanceEngine
from src.observability.roi_metrics import KnowledgeROIMetrics
from src.coordination.budget_tracker import BudgetGovernanceTracker
from src.models import AtomicClaim, KnowledgeRelationship, EntityRef, CanonicalEntity
from src.scheduling.daemon import ProductionSchedulerDaemon
from src.models import ResearchObjective
from src.mcp_server import server as mcp_server
from mcp.server.transport_security import TransportSecuritySettings

from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exceptions import RequestValidationError
from src.api.middleware import (
    RFC7807Exception,
    rfc7807_http_exception_handler,
    rfc7807_validation_exception_handler,
    rfc7807_custom_exception_handler
)

repo = IntelligenceRepository()
budget_tracker = BudgetGovernanceTracker(repository=repo)
pipeline = MarketIntelligencePipeline(repository=repo)
authority_engine = AuthoritySourceDiscoveryEngine(repository=repo)
daemon_instance = ProductionSchedulerDaemon(repository=repo, pipeline=pipeline)
mesh_director = daemon_instance.mesh_director
exa_connector = daemon_instance.exa_connector
grok_service = daemon_instance.grok_service
claim_engine = daemon_instance.claim_engine
opportunity_engine = daemon_instance.opportunity_engine

# Configure MCP Server with tunnel/cloud security settings (streamable_http_path="/" for clean FastAPI mount)
mcp_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
    allowed_hosts=["*"],
    allowed_origins=["*"]
)
mcp_app = mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=mcp_security,
    host="0.0.0.0"
)

def bootstrap_data():
    if not repo.list_sources():
        pipeline.load_sources_from_registry()
    if not repo.list_candidate_sources():
        authority_engine.discover_and_evaluate_candidates()

@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap_data()
    session_mgr = getattr(mcp_server._lowlevel_server, "_session_manager", None)
    if session_mgr and not getattr(session_mgr, "_has_started", False):
        async with session_mgr.run():
            yield
    else:
        yield

app = FastAPI(
    title="HomePilot Market Intelligence Service",
    description="Python FastAPI Intelligence & Analytical Backend for HomePilot",
    version="1.0.0",
    lifespan=lifespan
)

# Register RFC 7807 Standard Exception Handlers
app.add_exception_handler(StarletteHTTPException, rfc7807_http_exception_handler)
app.add_exception_handler(RequestValidationError, rfc7807_validation_exception_handler)
app.add_exception_handler(RFC7807Exception, rfc7807_custom_exception_handler)

# Also ensure bootstrap for testing
bootstrap_data()

INTERNAL_API_KEY = os.getenv("HOMEPILOT_INTERNAL_API_KEY")

def verify_internal_auth(x_homepilot_key: Optional[str] = Header(None, alias="X-HomePilot-Key")):
    """Validates internal requests if HOMEPILOT_INTERNAL_API_KEY is configured in the environment."""
    if INTERNAL_API_KEY:
        if not x_homepilot_key or x_homepilot_key != INTERNAL_API_KEY:
            raise HTTPException(status_code=401, detail="Unauthorized: Invalid or missing X-HomePilot-Key header")
    return True

@app.get("/")
@app.head("/")
def root_health():
    """Root health probe for Cloud host probes (e.g. Render HEAD /)."""
    return {
        "status": "healthy",
        "service": "homepilot-market-intelligence",
        "mcp_endpoint": "/mcp"
    }

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "intelligence_service",
        "database_connected": repo._connected,
        "firecrawl_configured": pipeline.connector.is_configured(),
        "grok_configured": grok_service.is_configured(),
        "total_sources_registered": len(repo.list_sources())
    }

@app.get("/sources")
def list_sources(ecosystem: Optional[str] = None):
    sources = repo.list_sources()
    if ecosystem:
        sources = [s for s in sources if s.ecosystem == ecosystem]
    return {"count": len(sources), "sources": [s.model_dump() for s in sources]}

@app.get("/sources/candidates")
def list_candidate_sources():
    candidates = repo.list_candidate_sources(status="pending_approval")
    return {"count": len(candidates), "candidates": [c.model_dump() for c in candidates]}

class ResearchObjectiveRequest(BaseModel):
    objective_id: str
    title: str
    strategic_dimension: str
    core_questions: List[str]

@app.post("/research/objectives")
def create_research_objective(req: ResearchObjectiveRequest):
    obj = ResearchObjective(
        objective_id=req.objective_id,
        title=req.title,
        strategic_dimension=req.strategic_dimension,
        core_questions=req.core_questions
    )
    repo.save_research_objective(obj)
    return {"status": "created", "objective": obj.model_dump()}

class ResearchAssessmentRequest(BaseModel):
    title: str
    analysis: str
    key_findings: List[str] = []
    buyer_pain_points: List[str] = []
    strategic_implications: List[str] = []
    category: str = "FTBS"
    county: Optional[str] = "Meath"
    evidence_quote: Optional[str] = None
    source_reference: Optional[str] = "grokbot_deep_research"
    confidence_score: float = 85.0

@app.post("/research/assessments")
def create_research_assessment(req: ResearchAssessmentRequest):
    """Direct REST endpoint to persist weekly/periodic research assessments and exploratory memos into MongoDB."""
    from src.mcp_server import submit_research_assessment
    result = submit_research_assessment(
        title=req.title,
        analysis=req.analysis,
        key_findings=req.key_findings,
        buyer_pain_points=req.buyer_pain_points,
        strategic_implications=req.strategic_implications,
        category=req.category,
        county=req.county,
        evidence_quote=req.evidence_quote,
        source_reference=req.source_reference,
        confidence_score=req.confidence_score
    )
    return result

from fastapi.responses import HTMLResponse
from src.intelligence.daily_briefing import DailyBriefingGenerator
from src.connectors.api_connectors import PropertyPriceRegisterConnector, CSOStatConnector
from src.models.asset import GeneratedAsset, AssetPayload

from datetime import datetime, timezone
daily_generator = DailyBriefingGenerator(repository=repo)
ppr_conn = PropertyPriceRegisterConnector()
cso_conn = CSOStatConnector()

# High-Velocity In-Memory Cache (1-Hour TTL) for Instant County Metrics
_metrics_cache: Dict[str, Tuple[datetime, Dict[str, Any]]] = {}

@app.get("/briefings/latest")
def get_latest_briefing(county: str = "Meath"):
    """Returns latest compiled daily briefing for a county."""
    briefing = daily_generator.generate_briefing(county=county)
    return briefing.model_dump()

@app.get("/market/metrics/{county}")
def get_county_market_metrics(county: str):
    """Returns live PPR prices, CSO inflation benchmarks, and scheme caps (cached for high performance)."""
    norm_county = county.strip().title()
    now = datetime.now(timezone.utc)
    if norm_county in _metrics_cache:
        cached_time, cached_val = _metrics_cache[norm_county]
        if (now - cached_time).total_seconds() < 3600:
            return cached_val

    affordability = ppr_conn.calculate_county_affordability_benchmarks(county=norm_county)
    cso_data = cso_conn.fetch_housing_market_indicators()
    val = {
        "county": norm_county,
        "ppr_affordability_benchmarks": affordability,
        "cso_housing_indicators": cso_data
    }
    _metrics_cache[norm_county] = (now, val)
    return val

@app.get("/daemon/status")
def get_daemon_status():
    """Returns the current operational status and timestamps of the background scheduler daemon."""
    return {
        "status": "online",
        "last_briefing_time": daemon_instance.last_briefing_time.isoformat() if daemon_instance.last_briefing_time else None,
        "last_cadence_run": daemon_instance.last_cadence_run.isoformat() if daemon_instance.last_cadence_run else None,
        "last_gap_batch_run": daemon_instance.last_gap_batch_run.isoformat() if daemon_instance.last_gap_batch_run else None
    }

@app.post("/daemon/run-cycle", dependencies=[Depends(verify_internal_auth)])
def trigger_daemon_cycle(max_sources: Optional[int] = 2):
    """Triggers an on-demand complete operational cycle (briefing, cadence scour, gap batch) online in the cloud."""
    result = daemon_instance.run_all_cycle_once(max_sources=max_sources)
    return result

@app.post("/daemon/scour-due-sources", dependencies=[Depends(verify_internal_auth)])
def trigger_scour_due_sources(max_sources: Optional[int] = None):
    """Triggers an on-demand scour of active sources due for ingestion online in the cloud."""
    result = daemon_instance.execute_cadence_monitor_job(max_sources=max_sources)
    return result

@app.post("/daemon/briefing", dependencies=[Depends(verify_internal_auth)])
def trigger_briefing(county: str = "Meath"):
    """Triggers an on-demand compilation of the Daily Morning Briefing online in the cloud."""
    result = daemon_instance.execute_daily_briefing_job(county_focus=county)
    return result

class CampaignDraftRequest(BaseModel):
    title: str
    target_persona: str
    format: str  # x_thread, instagram_carousel, short_form_video_script, strategic_brief
    headline: str
    copy_body: str
    cited_evidence_ids: List[str]
    author: str = "GrokBot"

@app.post("/campaigns/blueprints")
def submit_campaign_blueprint(req: CampaignDraftRequest):
    """GrokBot submits drafted campaign blueprint into the Dual Operator Review Queue."""
    if len(req.cited_evidence_ids) < 2:
        raise HTTPException(
            status_code=400,
            detail="Rule B-02 Violation: Campaign blueprints require at least 2 primary evidence citations."
        )
    import uuid
    asset_id = f"asset_{uuid.uuid4().hex[:8]}"
    asset = GeneratedAsset(
        asset_id=asset_id,
        campaign_id="camp_grok_bilateral",
        asset_type=req.format,
        content_payload=AssetPayload(
            headline=req.headline,
            copy_body=req.copy_body,
            evidence_citations=req.cited_evidence_ids
        ),
        review_status="pending_review"
    )
    repo.save_asset(asset)
    return {
        "status": "submitted_for_review",
        "asset_id": asset_id,
        "review_status": "pending_review",
        "notes": "Awaiting Dual Operator Review under Rule B-04."
    }

@app.post("/chat")
def chat_with_grok(message: str = Query(...), county: Optional[str] = "Meath"):
    """Bilateral conversational endpoint for GrokBot with live MongoDB context injection."""
    # Pull current market context
    market_metrics = ppr_conn.calculate_county_affordability_benchmarks(county=county or "Meath")
    cso_data = cso_conn.fetch_housing_market_indicators()
    
    context_prompt = (
        f"You are the HomePilot Market Strategist & FTB Advocate. You are communicating with the HomePilot team.\n"
        f"Current County: {county}\n"
        f"PPR Benchmarks: {market_metrics}\n"
        f"CSO Indicators: {cso_data}\n"
        f"Answer analytically, strictly citing empirical numbers and observing Rule B-02 and B-04."
    )
    res = grok_service.evaluate_strategic_implications(
        context_title=f"User Query: {message}",
        text_content=f"{context_prompt}\nUser Question: {message}",
        evidence_quote=message
    )
    return {
        "response": res.analysis,
        "model": res.model,
        "tokens": res.prompt_tokens + res.completion_tokens,
        "county": county
    }

@app.get("/chat", response_class=HTMLResponse)
def get_chat_interface():
    """Mobile & Desktop Responsive Web Chat Interface for GrokBot."""
    return """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>HomePilot GrokBot Desktop & Mobile Interface</title>
        <style>
            :root { --bg: #0d1117; --panel: #161b22; --border: #30363d; --text: #c9d1d9; --accent: #238636; --user: #1f6feb; }
            body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); margin: 0; display: flex; flex-direction: column; height: 100vh; }
            header { background: var(--panel); border-bottom: 1px solid var(--border); padding: 12px 20px; display: flex; justify-content: space-between; align-items: center; }
            header h1 { font-size: 16px; margin: 0; font-weight: 600; color: #58a6ff; }
            #chat-box { flex: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 14px; }
            .msg { max-width: 85%; padding: 12px 16px; border-radius: 8px; font-size: 14px; line-height: 1.5; white-space: pre-wrap; }
            .grok { align-self: flex-start; background: var(--panel); border: 1px solid var(--border); }
            .user { align-self: flex-end; background: var(--user); color: #fff; }
            footer { background: var(--panel); border-top: 1px solid var(--border); padding: 14px 20px; display: flex; gap: 10px; }
            input[type="text"] { flex: 1; background: var(--bg); border: 1px solid var(--border); color: #fff; padding: 10px 14px; border-radius: 6px; font-size: 14px; outline: none; }
            button { background: var(--accent); color: #fff; border: none; padding: 10px 18px; border-radius: 6px; font-weight: 600; cursor: pointer; }
            button:disabled { opacity: 0.5; cursor: not-allowed; }
            .meta { font-size: 11px; color: #8b949e; margin-top: 4px; }
        </style>
    </head>
    <body>
        <header>
            <h1>HomePilot GrokBot (Bilateral Interface)</h1>
            <span style="font-size: 12px; color: #3fb950;">● Connected to MongoDB: marketintelligenceresearch</span>
        </header>
        <div id="chat-box">
            <div class="msg grok">
                <strong>HomePilot GrokBot</strong><br>
                Welcome Samson. I am synchronized with the HomePilot Market Intelligence Engine. I have direct access to your 35 Irish property sources, PPR transaction price benchmarks, and CSO indicators. What market angle or county shall we examine?
            </div>
        </div>
        <footer>
            <input type="text" id="userInput" placeholder="Ask GrokBot about starter home prices, commuter trends, or draft a campaign..." autofocus>
            <button id="sendBtn" onclick="sendMessage()">Send</button>
        </footer>
        <script>
            const input = document.getElementById('userInput');
            const box = document.getElementById('chat-box');
            const btn = document.getElementById('sendBtn');

            input.addEventListener("keypress", (e) => { if (e.key === "Enter") sendMessage(); });

            async function sendMessage() {
                const text = input.value.trim();
                if (!text) return;
                
                // Append user message
                const userDiv = document.createElement('div');
                userDiv.className = 'msg user';
                userDiv.textContent = text;
                box.appendChild(userDiv);
                input.value = '';
                btn.disabled = true;
                box.scrollTop = box.scrollHeight;

                // Placeholder bot message
                const grokDiv = document.createElement('div');
                grokDiv.className = 'msg grok';
                grokDiv.innerHTML = '<em>Thinking with live market context...</em>';
                box.appendChild(grokDiv);
                box.scrollTop = box.scrollHeight;

                try {
                    const res = await fetch(`/chat?message=${encodeURIComponent(text)}`, { method: 'POST' });
                    const data = await res.json();
                    grokDiv.innerHTML = `<strong>HomePilot GrokBot</strong><br>${data.response.replace(/\\n/g, '<br>')}<div class="meta">Model: ${data.model} | Tokens: ${data.tokens}</div>`;
                } catch (err) {
                    grokDiv.innerHTML = `<strong>Error</strong><br>Failed to reach GrokBot backend: ${err.message}`;
                } finally {
                    btn.disabled = false;
                    box.scrollTop = box.scrollHeight;
                }
            }
        </script>
    </body>
    </html>
    """

# =========================================================================
# Standalone All-Ireland Research Intelligence & Knowledge Graph API
# (Strictly isolated - standalone programmatic endpoints)
# =========================================================================

@app.get("/api/v1/intelligence/claims")
def list_claims(
    entity_id: Optional[str] = None,
    predicate: Optional[str] = None,
    status: Optional[str] = None,
    source_tier: Optional[int] = None,
    limit: int = Query(default=50, le=200)
):
    """Queries verified atomic claims with optional entity, predicate, tier, and status filtering."""
    if entity_id:
        claims = repo.find_claims_by_entity_and_predicate(entity_id=entity_id, predicate=predicate)
        if status:
            claims = [c for c in claims if c.verification_status.value == status or c.verification_status == status]
        if source_tier:
            claims = [c for c in claims if c.source_tier == source_tier]
        return {"count": len(claims), "claims": [c.model_dump() for c in claims[:limit]]}

    claims = repo.list_claims(status=status, source_tier=source_tier, limit=limit)
    return {"count": len(claims), "claims": [c.model_dump() for c in claims]}

class ClaimExtractionRequest(BaseModel):
    text: str
    source_url: str
    county_context: Optional[str] = None

@app.post("/api/v1/intelligence/claims/extract")
def extract_claims(req: ClaimExtractionRequest):
    """Extracts atomic claims from text, identifies source tier, and reconciles contradictions."""
    extracted = claim_engine.extract_claims_from_text(
        text=req.text,
        source_url=req.source_url,
        county_context=req.county_context
    )
    processed_results = []
    for clm in extracted:
        reconciled_claim, alerts = claim_engine.process_and_reconcile_claim(clm)
        processed_results.append({
            "claim": reconciled_claim.model_dump(),
            "alerts": alerts
        })
    return {
        "status": "extracted",
        "total_claims_extracted": len(extracted),
        "results": processed_results
    }

@app.get("/api/v1/intelligence/relationships")
def list_relationships(
    entity_id: Optional[str] = None,
    relationship_type: Optional[str] = None,
    direction: str = Query(default="both", pattern="^(source|target|both)$")
):
    """Traverses knowledge graph edges between canonical entities in MongoDB."""
    if entity_id:
        edges = repo.find_relationships_by_entity(entity_id=entity_id, direction=direction)
    else:
        edges = repo.list_relationships(relationship_type=relationship_type)
    return {"count": len(edges), "relationships": [e.model_dump() for e in edges]}

class RelationshipCreateRequest(BaseModel):
    relationship_id: str
    source_entity_id: str
    source_entity_type: str
    source_name: str
    target_entity_id: str
    target_entity_type: str
    target_name: str
    relationship_type: str
    qualifiers: Dict[str, Any] = {}
    supporting_claim_ids: List[str] = []
    confidence_score: float = 90.0

@app.post("/api/v1/intelligence/relationships")
def create_relationship(req: RelationshipCreateRequest):
    """Creates or updates a typed directed edge in the knowledge relationships collection."""
    rel = KnowledgeRelationship(
        relationship_id=req.relationship_id,
        source_entity=EntityRef(
            entity_id=req.source_entity_id,
            entity_type=req.source_entity_type,
            name=req.source_name
        ),
        target_entity=EntityRef(
            entity_id=req.target_entity_id,
            entity_type=req.target_entity_type,
            name=req.target_name
        ),
        relationship_type=req.relationship_type,
        qualifiers=req.qualifiers,
        supporting_claim_ids=req.supporting_claim_ids,
        confidence_score=req.confidence_score
    )
    repo.save_relationship(rel)
    return {"status": "saved", "relationship": rel.model_dump()}

@app.get("/api/v1/intelligence/opportunities")
def list_research_opportunities(status: Optional[str] = "pending", limit: int = 50):
    """Lists autonomously generated research opportunities and multi-perspective query sets."""
    opps = repo.list_opportunities(status=status, limit=limit)
    return {"count": len(opps), "opportunities": [o.model_dump() for o in opps]}

@app.post("/api/v1/intelligence/opportunities/scan")
def trigger_opportunity_scan():
    """Triggers an on-demand audit of the knowledge store for blind spots, expirations, and conflicts."""
    new_opps = opportunity_engine.scan_for_opportunities()
    return {
        "status": "scan_complete",
        "new_opportunities_count": len(new_opps),
        "opportunities": [o.model_dump() for o in new_opps]
    }

@app.get("/api/v1/intelligence/dossiers/{county}")
def get_county_dossier(county: str):
    """Generates an all-Ireland county intelligence dossier from MongoDB,
    enriched with cryptographic Merkle root provenance, discovered entities, and InProcessReadCache."""
    norm_county = county.strip().title()
    portal = opportunity_engine.COUNTY_PORTAL_DOMAINS.get(norm_county, f"{norm_county.lower()}coco.ie")
    
    # Query county claims
    all_claims = repo.list_claims(limit=500)
    county_claims = [c for c in all_claims if c.qualifiers.get("county", "").lower() == norm_county.lower()]
    
    # Compute tamper-evident Merkle Root over county claim HMAC signatures
    claim_sigs = [
        c.provenance_chain.get("hmac_signature") or ProvenanceEngine.sign_claim(
            c.claim_id, c.predicate, c.value, c.source_url
        )
        for c in county_claims
    ]
    merkle_root = ProvenanceEngine.compute_merkle_root(claim_sigs)

    # Market metrics
    metrics = ppr_conn.calculate_county_affordability_benchmarks(county=norm_county)
    cso_data = cso_conn.fetch_housing_market_indicators()
    
    # County relationships & discovered entities
    edges = repo.find_relationships_by_entity(entity_id=f"ent_county_{norm_county.lower()}")
    entities = [
        e for e in repo.list_discovered_entities(limit=200)
        if norm_county.lower() in str(e.get("source_url", "")).lower() or norm_county.lower() in str(e.get("entity", "")).lower()
    ]

    dossier = {
        "county": norm_county,
        "local_authority_portal": portal,
        "merkle_root": merkle_root,
        "verified_claims_count": len(county_claims),
        "verified_claims": [c.model_dump() for c in county_claims],
        "relationships_count": len(edges),
        "relationships": [e.model_dump() for e in edges],
        "discovered_entities_count": len(entities),
        "discovered_entities": entities[:20],
        "market_metrics": metrics,
        "cso_indicators": cso_data,
        "compiled_at": datetime.now(timezone.utc).isoformat()
    }
    repo.read_cache.set(f"dossier_{norm_county.lower()}", dossier)
    return dossier


class ExaSearchRequest(BaseModel):
    query: str
    num_results: int = 5
    include_domains: Optional[List[str]] = None
    category: Optional[str] = None
    enqueue_to_mesh: bool = True


class ExaSimilarRequest(BaseModel):
    url: str
    num_results: int = 5
    include_domains: Optional[List[str]] = None
    enqueue_to_mesh: bool = True


class ProvenanceVerifyRequest(BaseModel):
    claim_id: str
    predicate: str
    value: Any
    source_url: str
    effective_date: Optional[str] = ""
    signature: str


@app.get("/api/v1/intelligence/readiness")
def get_platform_readiness():
    """Returns live 5-dimension Platform Readiness Score, SRE Knowledge ROI metrics, and Atlas M0 stats."""
    readiness = PlatformReadinessScorer.evaluate(repository=repo)
    roi = KnowledgeROIMetrics.compute(repository=repo, budget_tracker=budget_tracker)
    storage_stats = repo.get_storage_efficiency_stats()
    return {
        "readiness": readiness,
        "roi_metrics": roi,
        "atlas_m0_storage": storage_stats,
        "synapse_queue": mesh_director.synapse.get_queue_stats()
    }


@app.get("/api/v1/intelligence/statutory/benchmarks")
def get_statutory_benchmarks_endpoint(county: Optional[str] = None):
    """Returns dynamically verified Irish statutory housing benchmarks (FHS 31 Local Authorities & Revenue.ie HTB)."""
    from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
    svc = StatutoryBenchmarkSyncService(repository=repo)
    staleness = svc.get_staleness_status()
    if county:
        return {
            "county_lookup": svc.get_fhs_ceiling(county),
            "help_to_buy": svc.get_htb_rules(),
            "staleness": staleness,
        }
    return {
        "benchmarks": svc.get_benchmarks(),
        "staleness": staleness,
    }


@app.post("/api/v1/intelligence/statutory/sync", dependencies=[Depends(verify_internal_auth)])
def sync_statutory_benchmarks_endpoint(force: bool = False):
    """Triggers biweekly/monthly live verification of firsthomescheme.ie and revenue.ie."""
    from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
    svc = StatutoryBenchmarkSyncService(repository=repo)
    result = svc.sync_if_due(force=force)
    _metrics_cache.clear()
    return result


@app.get("/api/v1/intelligence/mesh/status")
def get_mesh_status():
    """Returns live telemetry for the Synchronized Tri-Directional Intelligence Mesh."""
    return {
        "queue_stats": mesh_director.synapse.get_queue_stats(),
        "discovered_entities_count": len(repo.list_discovered_entities(limit=500)),
        "atlas_m0_storage": repo.get_storage_efficiency_stats(),
        "budget_burn": budget_tracker.get_current_burn().model_dump()
    }


@app.post("/api/v1/intelligence/mesh/run-cycle")
def run_mesh_cycle(max_tasks: int = 5, cascade_followups: bool = False):
    """Triggers an on-demand Synchronized Mesh processing cycle across Exa, Firecrawl, and Grok."""
    return mesh_director.run_cycle(max_tasks=max_tasks, cascade_followups=cascade_followups)


@app.post("/api/v1/intelligence/exa/search")
def run_exa_search(req: ExaSearchRequest):
    """Executes Exa AI neural vector search and optionally feeds targets into the Synapse Mesh."""
    res = exa_connector.search(
        query=req.query,
        num_results=req.num_results,
        include_domains=req.include_domains,
        category=req.category,
        contents={"highlights": {"numSentences": 3}}
    )
    enqueued = []
    if req.enqueue_to_mesh and res.get("success") and res.get("results"):
        enqueued = mesh_director.ingest_exa_discovery(res["results"], origin_query=req.query)
    return {**res, "mesh_tasks_enqueued": enqueued}


@app.post("/api/v1/intelligence/exa/find-similar")
def run_exa_find_similar(req: ExaSimilarRequest):
    """Executes Exa AI lateral similarity search (/findSimilar) across Irish portals."""
    res = exa_connector.find_similar(
        url=req.url,
        num_results=req.num_results,
        include_domains=req.include_domains or ["*.gov.ie", "*.ie"]
    )
    enqueued = []
    if req.enqueue_to_mesh and res.get("success") and res.get("results"):
        enqueued = mesh_director.ingest_exa_discovery(res["results"], origin_query=f"similar:{req.url}")
    return {**res, "mesh_tasks_enqueued": enqueued}


@app.post("/api/v1/intelligence/provenance/verify")
def verify_claim_provenance(req: ProvenanceVerifyRequest):
    """Cryptographically verifies an HMAC-SHA256 claim signature."""
    valid = ProvenanceEngine.verify_claim_signature(
        claim=req.model_dump(),
        signature=req.signature
    )
    return {"claim_id": req.claim_id, "signature_valid": valid}

# Mount the MCP server routes (e.g. /mcp for Streamable HTTP)
app.mount("/mcp", mcp_app)
