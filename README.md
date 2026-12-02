# HomePilot Market Intelligence Researcher & Cognitive Pipeline (v2)

Autonomous, multi-source Irish real estate intelligence platform, statutory policy monitor, bi-temporal knowledge graph, and strategic campaign engine powering the **HomePilot Homeownership Operating System**.

[![Tests](https://img.shields.io/badge/Tests-120%20Hermetic%20Specs-brightgreen.svg)](tests/)
[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](requirements.txt)
[![MCP](https://img.shields.io/badge/MCP-Standard%202.3%20%7C%2022%20Tools-purple.svg)](src/mcp_server.py)
[![FastAPI](https://img.shields.io/badge/FastAPI-28%20Routes%20%7C%20RFC%207807-teal.svg)](src/api/intelligence_api.py)
[![Database](https://img.shields.io/badge/MongoDB-21%20Collections%20%7C%20Atlas%20M0-green.svg)](src/storage/mongo_client.py)
[![Sources](https://img.shields.io/badge/Irish%20Coverage-83%20Sources%20%7C%2031%20Local%20Authorities-orange.svg)](config/sources_registry.json)
[![GitHub](https://img.shields.io/badge/GitHub-homepilot--technical--land%2FMarket--Intelligence--Researcher-blue.svg)](https://github.com/homepilot-technical-land/Market-Intelligence-Researcher)

---

## 1. Overview, Mission & Full Project Scope

The **HomePilot Market Intelligence Researcher** is an internal, autonomous intelligence engine operated by a **2-person leadership team** (**Operator 1: Product Lead** & **Operator 2: Legal/Compliance Lead**). It is architecturally and operationally **100% isolated** from the standalone Mortgage Calculator Matrix (zero shared code, policies, or runtime dependencies).

Rather than acting as a generic web scraper, the platform operationalizes HomePilot's strategic positioning as a **Homeownership Operating System**—shifting consumer focus from *"Can I get a mortgage?"* to *"Am I ready to become a homeowner, and how do I build long-term wealth through property?"*

### What the Platform Covers End-to-End

1. **Nationwide Irish Source & Statutory Coverage (83 Seed Sources)**
   - **All 31 Canonical Irish Local Authorities** across all 26 counties (Local Authority Home Loans, Local Authority Affordable Purchase Schemes, Croí Cónaithe Vacant/Derelict Property Grants, county development plans, and planning portals).
   - **10 Primary Irish Mortgage Lenders** (AIB, Bank of Ireland, Permanent TSB, Avant Money, EBS, Haven Mortgages, ICS Mortgages, Finance Ireland, Credit Union Cultivate, Credit Union Metamo).
   - **National Statutory & Macro Registries**: Central Statistics Office (**CSO PxStat** `HPM05` Property Price Index & `NDA02` New Dwellings Completions), **Property Price Register (PPR)** county-level starter/mover benchmarks, **RTB Rent Index**, Revenue (HTB s.477C), Central Bank of Ireland macroprudential limits, Gov.ie, Irish Statute Book, and First Home Scheme (FHS) price ceilings.
   - **Property Portals & Multi-Platform Social Discourse**: Daft.ie, MyHome.ie, **xAI Grok (GrokBot)** real-time X discourse synthesis, **official Reddit OAuth 2.0** thread/comment-tree extraction, and Facebook/Instagram community thread analysis.

2. **Intelligence v2: Tri-Directional Synchronized Mesh & Sovereign Knowledge Graph**
   - **Tri-Directional Mesh (`Exa AI ↔ MongoDB Synapse Queue ↔ Firecrawl ↔ xAI Grok`)**: Neural discovery via **Exa AI** (`/search` & `/findSimilar` lateral council propagation), precision markdown extraction via **Firecrawl**, priority-1 sensory directives from **GrokBot**, dead-link HTTP 403/404 Exa fallback recovery, and hop-guarded closed-loop routing.
   - **Bi-Temporal Claim Engine & Contradiction Detection**: Extracts atomic empirical claims (`AtomicClaim`), maps source authority tiers, tracks valid-time and transaction-time lifecycles, resolves canonical Irish entities (HTB, FHS, CBI 4.0× LTI, LAAPS, Croí Cónaithe), and detects cross-source contradictions and corroborations.
   - **Zero-Hallucination Epistemic Abstention Gate**: Blocks any claim below `0.85` confidence or outside statutory Irish domain bounds (e.g., LTV `10%–95%`, LTI `1.0×–4.75×`, LAHL rate `1%–10%`, Vacant Grant `€0–€50k`, Derelict Top-Up `€0–€70k`, HTB `€0–€30k`, FHS equity `0%–30%`).
   - **Cryptographic Provenance & Merkle Verification**: Every atomic claim is signed with **HMAC-SHA256** (`ProvenanceEngine`) and verifiable via binary SHA-256 **Merkle roots** (`/api/v1/intelligence/provenance/verify`).
   - **Autonomous Opportunity Discovery & County Dossiers**: Continuously audits all 31 local authorities, 10 lenders, contested claims, and expired temporal nodes to generate a 3-class query plan (*Corroborative*, *Downstream Market*, *Friction*) and county-level intelligence dossiers.

3. **Systems Thinking, Dynamic Personas & Strategic Campaign Activation**
   - **Systems Dynamics (`config/homepilot_strategy.json`)**: Applies the Meadows/Sterman **Iceberg Model** (Event → Pattern → Structure → Mental Model), reinforcing/balancing feedback loops, **5 Strategic Dimensions**, **7 Active Campaign Themes**, **12 Intelligence Categories**, and **10 Strategic Questions**.
   - **Audience Persona Engine (`config/marketing_campaign_personas.json`)**: Benchmarks live signals against **5 Core Segments** (*Frustrated FTB*, *Mortgage-Ready Optimiser*, *Homeownership Planner*, *New Homeowner*, *Future Wealth Builder*) plus dynamically discovered segments (e.g., `dyn_seg_commuter_cap_straddler`), enforcing HomePilot's jargon-reversal voice and **5 S's** framework.
   - **Campaign Operations & Dual-Operator Governance**: Dynamic campaign-driven regional batching (07:00 UTC morning brief), Out-of-Focus Regional Anomaly Radar, Active Campaign Social Spikes on X, **Rule B-02** double-citation enforcement on asset blueprints, **Rule B-04** dual-operator signoff, and closed-loop research assessment ingestion (`POST /research/assessments`).

4. **Multi-Interface Delivery, Zero-Cost Atlas M0 Optimization & Governance**
   - **FastAPI Intelligence Service** (**28 routes** with RFC 7807 Problem Details, mounted `/mcp`, and built-in `/chat` UI), **22-Tool MCP Server** (`stdio`, `streamable-http`, `sse`), **21-Command Operator CLI** (`cli.py`), and companion **Node.js Application Service** (`services/application_service/`).
   - **MongoDB 21-Collection Hub-and-Spoke Architecture** optimized for **MongoDB Atlas Free M0 (512 MB)** via automatic `zlib` compression (>10 KB markdown), compound indexes, TTL retention policies, and zero-config in-memory fallback.
   - **Budget Governance v2.0.0** (Hobby €49/mo & Standard €226/mo tiers across Firecrawl, xAI Grok, and Exa AI) and **PostHog + Knowledge ROI** observability.

---

## 2. System Architecture & Tri-Directional Mesh

The platform fuses a **7-stage deterministic ingestion pipeline** with the **Intelligence v2 Tri-Directional Synchronized Mesh** backed by **21 MongoDB collections**:

```mermaid
flowchart TD
    subgraph S1["1. Discovery, Sensory Connectors & Tri-Directional Mesh"]
        Seeds["83 Approved Irish Seed Sources\n(31 Local Authorities, 10 Lenders, Gov.ie, Daft, MyHome)"]
        Exa["Exa AI Neural Connector\n(/search, /findSimilar Council Propagation, 7d Cache)"]
        FC["Firecrawl Connector\n(Markdown-Only Scrape/Crawl + Citation Extraction)"]
        PublicAPI["Irish Macro & Authority Connectors\n(CSO PxStat, PPR, RTB Index, 31-Council Resolver)"]
        SocialConn["Social Discourse Connectors\n(Reddit OAuth 2.0, xAI Grok on X, FB/IG Threads)"]
        Mesh["MeshDirector & SynapseManager\n(MongoDB synapse_queue • Hop Guard < 2 • 403/404 Fallback)"]
    end

    subgraph S2["2. Security, Sanitisation & Normalisation"]
        SSRF["SSRFProtector\n(Blocks RFC 1918 & Cloud Metadata IPs)"]
        PII["PIIScrubber\n(Zero-Leakage of Names, Emails, Phones, IBANs)"]
        Norm["Markdown Normaliser & Boilerplate Stripper"]
        PromptGuard["Defensive Prompt Isolation\n(<untrusted_web_content>)"]
    end

    subgraph S3["3. Epistemic Verification, Scoring & Knowledge Graph (v2)"]
        Tax["12-Category Dynamic Taxonomy & 6-Dim Scorer (0–100)"]
        Diff["Semantic Diff Engine (SHA-256 Hash-Match Bypass)"]
        Claim["ClaimEvidenceEngine\n(Bi-Temporal Atomic Claims & Contradiction Detection)"]
        Abstain["AbstentionGate\n(Confidence >= 0.85 & Irish Statutory Domain Bounds)"]
        Prov["ProvenanceEngine\n(HMAC-SHA256 Signing & Binary SHA-256 Merkle Roots)"]
    end

    subgraph S4["4. Strategic Synthesis, Opportunities & Campaign Batching"]
        Opp["ResearchOpportunityEngine\n(31-Council Blind Spots, 3-Class Queries & County Dossiers)"]
        Strat["StrategicEngine & DynamicPersonaEngine\n(Iceberg Model • 5 Core + Emergent Personas)"]
        Clust["ThemeClustering, Daily Briefing (07:00 UTC) & Spike Radar\n(Campaign Regional Batching + Out-of-Focus & X Spikes)"]
        Blue["AssetBlueprintGenerator\n(Rule B-02: Double Citation Enforced)"]
    end

    subgraph S5["5. Storage, Governance & Multi-Interface Delivery"]
        DB["MongoDB (21 Collections) + AtlasM0Optimizer\n(zlib >10KB Compression, Read Cache & Memory Fallback)"]
        API["FastAPI Gateway (28 Routes, RFC 7807, /chat, /mcp)"]
        MCP["MCP Server (22 Native Tools: stdio / streamable-http / sse)"]
        Review["Rule B-04 Dual Operator Signoff & Node.js Review Service\n(Operator 1: Product | Operator 2: Legal/Compliance)"]
        Obs["Observability & Readiness\n(5-Dim PlatformReadinessScorer, PostHog, Knowledge ROI)"]
    end

    Seeds --> FC
    Seeds --> Exa
    FC <--> Mesh
    Exa <--> Mesh
    SocialConn <--> Mesh
    FC --> SSRF --> PII --> Norm --> PromptGuard
    Exa --> Claim
    PublicAPI --> Clust
    SocialConn --> Clust
    PromptGuard --> Tax --> Diff --> Claim --> Abstain --> Prov
    Prov --> DB
    DB --> Opp --> Strat --> Clust --> Blue --> Review
    DB --> API
    DB --> MCP
    DB --> Obs
```

---

## 3. Core Subsystems & Intelligence Engines

### 3.1 Connectors (`src/connectors/`)

| Module | Capabilities |
| :--- | :--- |
| **`exa_connector.py`** (`ExaConnector`) | Neural semantic search across Irish housing portals, statutory books, and councils; `/findSimilar` lateral policy propagation across 31 councils; sniper pre-filtering; 7-day MongoDB `exa_cache` with budget tracking |
| **`firecrawl_connector.py`** (`FirecrawlConnector`) | Markdown-only web scraping, crawling, mapping, and search-then-scrape with SSRF protection, statutory citation extraction, and outbound council link harvesting |
| **`ireland_authorities.py`** | Canonical All-Ireland **31 Local Authorities** domain & entity resolver mapping all 26 counties and city/county council portals |
| **`api_connectors.py`** | Live public Irish macro dataset connectors: **CSO PxStat** (`HPM05`, `NDA02`), **Property Price Register (PPR)** starter/mover prices, and **RTB Rent Index** |
| **`reddit_connector.py`** | Official Reddit OAuth 2.0 connector extracting full homebuyer posts and comment trees with anti-bot fallback handling |

### 3.2 Coordination & Tri-Directional Mesh (`src/coordination/`)

| Module | Capabilities |
| :--- | :--- |
| **`mesh_director.py`** (`MeshDirector`) | Closed-loop router syncing Firecrawl entities → `discovered_entities` → Exa neural/similarity hunts (`EXA_NEURAL_HUNT`, `EXA_SIMILARITY_EXPANSION`), Exa target URLs → Firecrawl batch scrapes (hop guard `< 2`), Exa highlights → zero-token fast-path into `ClaimEvidenceEngine`, HTTP 403/404 dead-link Exa recovery, and priority-1 Grok sensory directives |
| **`synapse_manager.py`** (`SynapseManager`) | Priority task queue backed by MongoDB `synapse_queue` (with in-memory fallback) tracking cross-engine task states and completion telemetry |
| **`queue_manager.py`** (`QueueManager`) | Redis-backed async job queue and coordination manager |
| **`budget_tracker.py`** (`BudgetGovernanceTracker`) | Real-time monthly burn and daily cap enforcement across Firecrawl, xAI Grok, and Exa AI (persisted to `config/budget_burn_state.json`) |

### 3.3 Cognitive & Strategic Intelligence Engines (`src/intelligence/` — 16 Engines)

| Engine | Responsibility |
| :--- | :--- |
| **`ClaimEvidenceEngine`** (`claim_engine.py`) | Extracts bi-temporal `AtomicClaim` records, resolves authority tiers across 31 councils & statutory portals, maintains canonical Irish seed entities (`HTB`, `FHS`, `CBI 4.0x LTI`, `LAAPS`, `Croí Cónaithe`), and detects cross-source contradictions/corroborations |
| **`AbstentionGate`** (`abstention_gate.py`) | Zero-hallucination firewall enforcing `confidence >= 0.85` and strict Irish statutory parameter bounds before claims enter the Knowledge Graph |
| **`ResearchOpportunityEngine`** (`opportunity_engine.py`) | Audits contested claims, expired temporal nodes, 31-council blind spots, and stale lender rates; generates 3-class queries (*Corroborative*, *Downstream Market*, *Friction*) and synthesizes County Dossiers |
| **`PlatformReadinessScorer`** (`readiness_scorer.py`) | Live 5-dimension Platform Readiness audit (0–100 + A+/A/B grade): Catalog Coverage (25%), Ingestion Resilience (20%), Knowledge Integrity (20%), Test Stability (20%), Security & Atlas M0 Governance (15%) |
| **`BilateralCommunicationBridge`** (`bilateral_bridge.py`) | 3-tier bilateral filter funnel and closed-loop review bridge linking Python intelligence, Firecrawl, GrokBot, and human operators |
| **`GrokService`** (`grok_service.py`) | xAI Grok API client (`grok-4.20-0309-non-reasoning` / `grok-2`) for X buyer discourse synthesis, campaign social spike detection, and strategic reasoning with token accounting |
| **`OperatorDialogueEngine`** (`operator_dialogue.py`) | Interactive GrokBot ↔ Operator revision dialogue and **Rule B-04** dual signoff workflow |
| **`DynamicPersonaEngine`** (`persona_engine.py`) | Maps market signals onto 5 core segments (`seg_1`–`seg_5`) and detects emergent buyer segments (`dyn_seg_*`) |
| **`StrategicEngine`** (`strategic_engine.py`) | Applies Meadows/Sterman systems dynamics (Iceberg Model, feedback loops, 10 Strategic Questions) and maps findings to HomePilot capabilities |
| **`ObjectiveResearchEngine`** (`research_engine.py`) | Formulates testable market hypotheses, runs empirical evidence lookups, and queues unanswered knowledge gaps |
| **`AuthoritySourceDiscoveryEngine`** (`authority_discovery.py`) | Automatically discovers and scores new authoritative Irish domains for human approval (`source_candidates`) |
| **`DynamicTaxonomyEngine`** (`taxonomy.py`) | Classifies signals into 12 Irish housing categories, extracts emergent keywords, and generates adaptive search queries |
| **`ScoringEngine`** (`scoring.py`) | 6-dimension composite intelligence scoring (`0–100`) governing deep-dive LLM eligibility (≥ 70.0 threshold) |
| **`DiffEngine`** (`diff_engine.py`) | Semantic diffing with SHA-256 content-hash matching to bypass redundant LLM spend on unchanged pages |
| **`ThemeClusteringEngine`** (`theme_clustering.py`) | Cross-source & cross-county theme clustering and benchmark synthesis |
| **`DailyBriefingGenerator`** (`daily_briefing.py`) | Compiles the 07:00 UTC morning brief aligned to active campaign counties, out-of-focus regional spikes, and X social spikes |

### 3.4 Pipeline, Scheduling & Asset Generation

- **`MarketIntelligencePipeline`** (`src/pipeline/runner.py`) & **`monitor.py`**: 7-stage deterministic orchestrator coordinating ingestion, sanitisation, scoring, diffing, clustering, and persistence.
- **`AssetBlueprintGenerator`** (`src/generators/asset_blueprint.py`): Compiles structured marketing blueprints (X threads, carousels, video scripts, briefs) enforcing **Rule B-02** (minimum double verified citations).
- **24/7 Autonomous Scheduler Daemon** (`src/scheduling/daemon.py`): Handles source cadence checks, knowledge-gap backlog processing, synchronized mesh cycles, and scheduled 07:00 UTC morning briefings.

---

## 4. Storage Architecture (21 Collections & Atlas M0 Optimization)

Backed by **21 Hub-and-Spoke MongoDB collections** (`src/storage/mongo_client.py` & `src/storage/repository.py`) with **automatic zero-config in-memory fallback** when `MONGODB_URI` is absent or offline:

| Domain Group | Collections |
| :--- | :--- |
| **Core Ingestion & Change Tracking (6)** | `sources` · `source_candidates` · `discovered_urls` · `documents` · `document_versions` · `change_events` |
| **Research, Evidence & Campaign Synthesis (6)** | `research_objectives` · `research_runs` · `intelligence_findings` · `evidence_records` · `campaign_opportunities` · `content_assets` |
| **Sovereign Knowledge Graph & Claims v2 (4)** | `canonical_entities` · `knowledge_relationships` · `atomic_claims` · `research_opportunities` |
| **Synapse Mesh & Neural Cache v2 (3)** | `synapse_queue` · `discovered_entities` · `exa_cache` |
| **Operations & Audience Personas (2)** | `agent_runs` · `audience_personas` |

### MongoDB Atlas Free M0 Optimizer (`src/storage/atlas_optimizer.py`)

Engineered for **€0.00/month** infrastructure operation within the **512 MB** Atlas M0 cap (410 MB warning watermark):
- **Automatic `zlib` + Base64 Compression**: Compresses any document markdown body exceeding **10 KB** (reducing storage footprint by ~75%).
- **Compound Index Specifications**: Optimized indexes on `synapse_queue`, `raw_scrapes`, `atomic_claims`, and `discovered_entities` to prevent unindexed in-memory sorts.
- **In-Process Read Cache (`InProcessReadCache`)**: Stale-while-revalidate caching for hot County Dossier and rate benchmark reads.
- **Tiered Data Retention Policy**: `document_versions` omit duplicate raw markdown; raw markdown retained **180 days (6 months)**; operational logs **90 days (3 months)**; completed `synapse_queue` tasks **30 days**; `exa_cache` entries **7 days**.

---

## 5. Security, Cryptographic Provenance, Observability & Budget Governance

### 5.1 Security & Provenance Stack (`src/security/` & `src/normalisation/`)
- **Cryptographic Provenance (`ProvenanceEngine`)**: Computes **HMAC-SHA256** signatures (`PROVENANCE_HMAC_KEY`) over canonical atomic claim payloads (`claim_id|predicate|value|source_url|effective_date`) and builds tamper-evident binary SHA-256 **Merkle roots** verifiable via `POST /api/v1/intelligence/provenance/verify`.
- **SSRF Protection (`SSRFProtector`)**: Validates outbound targets before crawling, blocking private RFC 1918 ranges, loopback addresses, and cloud metadata endpoints (`169.254.169.254`, `metadata.google.internal`).
- **PII Scrubbing (`PIIScrubber`)**: Strips personal names, emails, Irish/international phone numbers, and IBANs prior to storage or LLM prompts.
- **Prompt Injection Defense & API Auth**: Isolates untrusted web text inside `<untrusted_web_content>` tags, enforces `X-HomePilot-Key` on protected endpoints, and returns **RFC 7807** `application/problem+json` error payloads via `src/api/middleware.py`.

### 5.2 Observability & ROI Telemetry (`src/observability/`)
- **`PostHogTelemetry`** (`posthog_client.py`): Tracks pipeline events, ingestion volume, campaign triggers, and operator review actions.
- **`KnowledgeROIMetrics`** (`roi_metrics.py`): Calculates SRE telemetry and knowledge acquisition ROI per API credit spent.

### 5.3 Budget & Quota Governance v2.0.0 (`config/budget_and_quota_policy.json`)

| Resource / Provider | Hobby Tier (Target: €49/mo) | Standard Tier (Full Stack: €226/mo) | Efficiency & Hard-Stop Guards |
| :--- | :--- | :--- | :--- |
| **Firecrawl** | €14/mo · 5,000 credits (200/day cap) | €91/mo · 100,000 credits (3,333/day, 4,000 burst) | `markdown_only` (1 credit/page), warning at 4,500 / 85,000, hard stop at ceiling |
| **xAI Grok API** | €25/mo ($27 USD; warn at $22) | €50/mo ($54 USD; warn at $45) | SHA-256 hash-match LLM bypass, composite score ≥ 70.0 gate, 2,000-token context cap |
| **Exa AI** | €50/mo ($54 USD; warn at $45) | €50/mo ($54 USD; warn at $45) | ~10,000 monthly queries ($0.005/search), sniper pre-filter, 7-day `exa_cache` |
| **Grok Subscription** | €35/mo *(isolated user sub)* | €35/mo *(included in full stack)* | Strictly isolated from API burn pool |
| **MongoDB & Redis** | €0/mo (Atlas M0 512 MB + memory fallback) | €0/mo (Atlas M0 + Redis free tier) | `zlib` compression >10 KB, TTL retention, €0 AWS cloud spend |

---

## 6. Interfaces: FastAPI (28 Routes), MCP (22 Tools), CLI (21 Commands) & Node Service

### 6.1 FastAPI Intelligence Service (`src/api/intelligence_api.py` — 28 Routes)

| Group | Method & Endpoint | Description |
| :--- | :--- | :--- |
| **Core & Sources** | `GET /` · `GET /health` · `GET /sources` · `GET /sources/candidates` | Service banner, health probe, 83 approved seed sources, and candidate discovery queue |
| **Research & Briefings** | `POST /research/objectives` · `POST /research/assessments` · `GET /briefings/latest` · `GET /market/metrics/{county}` | Queue objectives, ingest closed-loop research assessments, fetch daily brief & county benchmarks |
| **Daemon & Campaigns** | `GET /daemon/status` · `POST /daemon/run-cycle` · `POST /daemon/scour-due-sources` · `POST /daemon/briefing` · `POST /campaigns/blueprints` | Inspect/trigger scheduler cycles, due-source scours, morning briefs, and Rule B-02 blueprints |
| **Built-in Chat & MCP** | `GET /chat` · `POST /chat` · `/mcp` *(mounted)* · `/docs` *(Swagger UI)* | Responsive mobile/desktop GrokBot chat interface, mounted MCP endpoint, and OpenAPI docs |
| **Intelligence v2: Knowledge & Claims** | `GET /api/v1/intelligence/claims` · `POST /api/v1/intelligence/claims/extract` · `GET /api/v1/intelligence/relationships` · `POST /api/v1/intelligence/relationships` | Query/extract bi-temporal atomic claims (with Abstention Gate & HMAC signing) and Knowledge Graph relationships |
| **Intelligence v2: Opportunities & Dossiers** | `GET /api/v1/intelligence/opportunities` · `POST /api/v1/intelligence/opportunities/scan` · `GET /api/v1/intelligence/dossiers/{county}` | Audit blind spots across 31 councils/10 lenders, trigger scans, and compile county dossiers |
| **Intelligence v2: Mesh, Exa & Readiness** | `GET /api/v1/intelligence/readiness` · `GET /api/v1/intelligence/mesh/status` · `POST /api/v1/intelligence/mesh/run-cycle` · `POST /api/v1/intelligence/exa/search` · `POST /api/v1/intelligence/exa/find-similar` · `POST /api/v1/intelligence/provenance/verify` | Live 5-dimension Readiness Score, Synapse Mesh status & cycle runner, Exa neural search & council similarity expansion, and HMAC/Merkle provenance verification |

### 6.2 Model Context Protocol Server (`src/mcp_server.py` — 22 Native Tools)

Accessible to **GrokBot**, **Claude Desktop**, **Cursor**, and external agents over `stdio`, `streamable-http`, or `sse`:

| Category | MCP Tool Name | Purpose |
| :--- | :--- | :--- |
| **Benchmarks & Briefings** | `get_county_market_benchmarks` | PPR starter/mover prices, CSO inflation, and FHS caps for any Irish county |
| | `get_latest_daily_briefing` | Latest compiled 07:00 UTC morning intelligence brief |
| **Campaign & Spike Radar** | `set_active_campaign_target` | Set active campaign focus counties and persona target for regional batching |
| | `get_active_campaign_target` | Inspect active campaign target counties, themes, and persona focus |
| | `trigger_out_of_focus_regional_alert` | Raise an anomaly alert for breaking policy/price spikes outside focus counties |
| | `get_out_of_focus_regional_alerts` | Retrieve active out-of-focus regional anomaly alerts |
| | `record_campaign_social_spike` | Record a real-time viral discussion or sentiment spike on X matching active campaigns |
| | `get_campaign_social_spikes` | Retrieve recorded X social spikes and sentiment shifts |
| **Knowledge Pool & Closed-Loop Review** | `search_evidence_pool` | Search verified ground-truth quotations, evidence records, and documents |
| | `submit_knowledge_gap` | Queue an unanswered market question into the autonomous crawler backlog |
| | `submit_research_assessment` | Persist structured research assessments & weekly deep-dives directly into MongoDB |
| | `submit_campaign_blueprint` | Validate (Rule B-02) and submit campaign assets into the Rule B-04 review queue |
| | `ask_research_engine` | Ask the Objective Research Engine a direct empirical question |
| **Live Web & Social Ingestion** | `scrape_web_url` | Extract clean markdown from any URL via Firecrawl (SSRF-protected) |
| | `search_web_sources` | Execute search-then-scrape queries across Irish housing & financial sources |
| | `extract_social_thread` | Extract discussions across Reddit (OAuth 2.0), X, Facebook, and Instagram |
| | `synthesize_x_discourse` | Grok synthesis of live FTB/STB buyer discourse and campaign angles on X |
| **Intelligence v2: Mesh, Exa & Readiness** | `get_platform_readiness_score` | Live 5-dimension Platform Readiness Score, Atlas M0 stats, and Synapse telemetry |
| | `exa_neural_search` | Dense semantic neural search via Exa AI across Irish portals, statutes & councils |
| | `exa_find_similar_councils` | Propagate a verified policy URL laterally across Ireland's 31 Local Authorities |
| | `dispatch_grok_mesh_directive` | Dispatch a priority-1 sensory directive from GrokBot into the Synapse Mesh |
| | `run_synchronized_mesh_cycle` | Execute a full Tri-Directional Synchronized Mesh cycle (`Exa ↔ MongoDB ↔ Firecrawl ↔ Grok`) |

### 6.3 Operator CLI (`cli.py` — 21 Commands)

| Workflow | Commands |
| :--- | :--- |
| **Sources & Connections** | `load-sources` · `list-sources` · `check-connections` · `discover` · `discover-authorities` |
| **Web, Macro & Social Mining** | `scrape-url` · `search` · `search-then-scrape` · `search-fb-communities` · `fetch-ppr` · `fetch-cso` · `analyze-x` |
| **Pipeline & Intelligence** | `run-pilot` · `run-research` · `cluster-themes` · `generate-briefing` · `run-daemon` (`--once` / `--interval`) |
| **Human Review & Dual Signoff** | `list-reviews` · `approve-review` · `reject-review` · `operator-review` (`list` / `approve-op1` / `approve-op2`) |

### 6.4 Companion Node.js Application Service (`services/application_service/`)

Lightweight Node.js gateway service (port `3000`, deployed alongside FastAPI in `render.yaml`) providing `/health` and `/api/review/queue` endpoints for human-in-the-loop review workflow integration.

---

## 7. Repository Structure

```text
.
├── config/
│   ├── sources_registry.json              # 83 approved Irish seed sources (v2.0.0 — incl. 31 Local Authorities)
│   ├── budget_and_quota_policy.json       # Hobby (€49/mo) & Standard (€226/mo) quota limits & retention rules
│   ├── budget_burn_state.json             # Live persistent monthly API credit/token burn state
│   ├── homepilot_strategy.json            # Iceberg Model, 5 dimensions, 7 campaign themes, 12 categories
│   └── marketing_campaign_personas.json   # 5 buyer segments, 5 S's framework, tone-of-voice & jargon reversals
├── docs/                                  # 33-document architectural & phase execution archive (see docs/README.md)
├── services/
│   └── application_service/               # Companion Node.js gateway & human review queue service
├── src/
│   ├── api/                               # FastAPI gateway (28 routes), /chat UI & RFC 7807 error middleware
│   ├── connectors/                        # Exa AI, Firecrawl, 31 Irish Local Authorities, CSO/PPR/RTB, Reddit OAuth
│   ├── coordination/                      # MeshDirector, SynapseManager, BudgetGovernanceTracker, QueueManager
│   ├── generators/                        # AssetBlueprintGenerator (Rule B-02 double-citation enforcement)
│   ├── intelligence/                      # 16 cognitive, epistemic, claim, opportunity, readiness & strategic engines
│   ├── models/                            # 16 Pydantic domain schema modules (21 MongoDB collections)
│   ├── normalisation/                     # Markdown normaliser, boilerplate stripper & PII scrubber
│   ├── observability/                     # PostHog telemetry client & SRE Knowledge ROI calculator
│   ├── pipeline/                          # 7-stage MarketIntelligencePipeline runner & monitor
│   ├── scheduling/                        # 24/7 autonomous background scheduler daemon
│   ├── security/                          # ProvenanceEngine (HMAC + Merkle), SSRFProtector, PIIScrubber
│   ├── storage/                           # MongoDB 21-collection client, AtlasM0Optimizer & memory fallback repo
│   └── mcp_server.py                      # Multi-transport MCP Server (22 tools: stdio, streamable-http, sse)
├── tests/                                 # 29 hermetic test modules (120 automated tests)
├── .github/workflows/
│   ├── ci.yml                             # Automated push & pull request test suite
│   └── scheduled_intelligence_scour.yml   # Nightly 02:00 UTC automated cloud scour
├── cli.py                                 # 21-command Operator CLI
├── Dockerfile                             # Python 3.12 production container image
├── docker-compose.yml                     # Full local stack (MongoDB 7, Redis 7.2, FastAPI API, Scheduler Daemon)
├── render.yaml                            # 5-service Render cloud deployment blueprint
├── run_mcp_tunnel.sh                      # Cloudflare tunnel runner for live GrokBot mobile/web MCP access
├── HomePilot_Market_Intelligence_Researcher.md # Root strategic charter & system overview
└── requirements.txt                       # Python dependencies
```

---

## 8. Getting Started & Running the System

### Prerequisites
* **Python 3.12+**
* **Node.js 18+** *(optional — for `services/application_service`)*
* **Docker & Docker Compose** *(optional — for turnkey local stack)*
* **MongoDB** & **Redis** *(optional — safe in-memory fallback operates with zero configuration)*

### Installation
```bash
git clone https://github.com/homepilot-technical-land/Market-Intelligence-Researcher.git
cd Market-Intelligence-Researcher

python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### Environment Configuration
Copy `.env.example` to `.env` and populate applicable keys:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `FIRECRAWL_API_KEY` / `FIRECRAWL_API_URL` | `https://api.firecrawl.dev` | Firecrawl web scraping & crawling |
| `XAI_API_KEY` / `GROK_MODEL` | `grok-4.20-0309-non-reasoning` | xAI Grok strategic reasoning & X discourse synthesis |
| `EXA_API_KEY` / `EXA_API_URL` | `https://api.exa.ai` | Exa AI neural search & 31-council `/findSimilar` expansion |
| `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` / `REDDIT_USERNAME` / `REDDIT_PASSWORD` | — | Official Reddit OAuth 2.0 thread & comment extraction |
| `MONGODB_URI` / `MONGODB_DB_NAME` | *(in-memory fallback)* | MongoDB Atlas M0 or local MongoDB persistence |
| `REDIS_URL` | *(in-memory fallback)* | Redis job coordination & queue state |
| `PROVENANCE_HMAC_KEY` | *(default dev key)* | HMAC-SHA256 secret for atomic claim signing & Merkle verification |
| `HOMEPILOT_INTERNAL_API_KEY` | `hp_sec_change_me_in_production` | `X-HomePilot-Key` header guarding mutation & daemon endpoints |
| `HOMEPILOT_BUDGET_TIER` / `BUDGET_STATE_FILE` | `hobby` | Selects `hobby` (€49/mo) or `standard` (€226/mo) quota profile |
| `POSTHOG_API_KEY` / `POSTHOG_HOST` | — | Optional PostHog operational telemetry |
| `PORT` / `ENVIRONMENT` | `8001` / `development` | Service port & runtime mode |

### Running Locally

```bash
# 1. Execute a single autonomous scour & briefing cycle
python cli.py run-daemon --once

# 2. Run the 24/7 background scheduler daemon (hourly)
python cli.py run-daemon --interval 3600

# 3. Launch the FastAPI Intelligence Service (Swagger /docs, /chat UI, mounted /mcp)
uvicorn src.api.intelligence_api:app --host 0.0.0.0 --port 8000 --reload

# 4. Launch the standalone MCP Server (22 tools)
python src/mcp_server.py --transport streamable-http --port 8001   # HTTP / GrokBot
python src/mcp_server.py --transport stdio                         # Claude Desktop / Cursor
./run_mcp_tunnel.sh                                                # Cloudflare tunnel

# 5. Launch the full containerized stack (MongoDB 7 + Redis 7.2 + FastAPI + Daemon)
docker compose up -d
```

### Connecting MCP to Claude Desktop
Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "homepilot_intelligence": {
      "command": "/absolute/path/to/Market-Intelligence-Researcher/.venv/bin/python",
      "args": [
        "/absolute/path/to/Market-Intelligence-Researcher/src/mcp_server.py",
        "--transport",
        "stdio"
      ],
      "env": {
        "MONGODB_URI": "mongodb://localhost:27017/marketintelligenceresearch",
        "MONGODB_DB_NAME": "marketintelligenceresearch"
      }
    }
  }
}
```

### Dual Operator Review Workflow (Rule B-04)
```bash
# List assets awaiting dual signoff
python cli.py operator-review --action list

# Operator 1 (Product Lead) signoff
python cli.py operator-review --action approve-op1 --asset-id <ASSET_ID> --operator operator_1 --notes "Approved narrative focus"

# Operator 2 (Legal/Compliance Lead) signoff
python cli.py operator-review --action approve-op2 --asset-id <ASSET_ID> --operator operator_2 --notes "Verified against Central Bank & Revenue guidelines"
```

---

## 9. Testing & Verification

Run the complete hermetic test suite (**120 tests across 29 test files**, zero external infrastructure required):

```bash
source .venv/bin/activate
pytest -v
```

Test coverage spans:
- **Ingestion & Connectors**: 83-source registry validation, Firecrawl, Exa AI neural search & similarity caching, Reddit OAuth 2.0 & anti-bot fallbacks, CSO/PPR/RTB macro feeds.
- **Intelligence v2 Engines**: Bi-temporal `ClaimEvidenceEngine`, contradiction detection, `AbstentionGate` statutory bounds, `ResearchOpportunityEngine` & County Dossiers, 5-dimension `PlatformReadinessScorer`, `SynapseManager` & `MeshDirector` tri-directional routing.
- **Strategic & Campaign Pipeline**: Dynamic taxonomy & authority discovery, 6-dimension scoring, persona benchmarking, theme clustering, campaign-driven regional batching, out-of-focus spike alerts, and Rule B-02 / Rule B-04 blueprint signoff.
- **Security, API & MCP**: `SSRFProtector`, `PIIScrubber`, `ProvenanceEngine` (HMAC-SHA256 & Merkle roots), `AtlasM0Optimizer` compression, FastAPI RFC 7807 routes, and all **22 MCP tools**.

---

## 10. CI/CD & Cloud Deployment

### GitHub Actions (`.github/workflows/`)
- **`ci.yml`**: Runs the full hermetic pytest suite on every push and pull request.
- **`scheduled_intelligence_scour.yml`**: Executes an automated nightly cloud scour at **02:00 UTC** (with manual `workflow_dispatch` support). Configure repository secrets: `FIRECRAWL_API_KEY`, `XAI_API_KEY`, `EXA_API_KEY`, `MONGODB_URI`, and optionally `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET`.

### Render Cloud Blueprint (`render.yaml`)
Deploys the complete 5-service production topology:
1. **`homepilot-intelligence-service`**: FastAPI REST API (`src.api.intelligence_api:app`) with mounted `/mcp` and `/chat` UI.
2. **`homepilot-intelligence-app`**: Companion Node.js review gateway (`services/application_service`).
3. **`homepilot-intelligence-redis`**: Internal Redis coordination queue.
4. **`homepilot-market-intelligence-mcp`**: Dedicated 24/7 cloud MCP server (`streamable-http`).
5. **`homepilot-scheduler-daemon`**: 24/7 background worker (`python cli.py run-daemon --interval 3600`).

---

## 11. Master Documentation Library & Boundary Isolation

For complete architectural specifications, phase execution reports, and operator handbooks, see:
* [`HomePilot_Market_Intelligence_Researcher.md`](HomePilot_Market_Intelligence_Researcher.md): Root strategic charter & system overview.
* [`docs/README.md`](docs/README.md): Master reading order & index across all **33 design and phase execution documents** (Phases 1–5+).
* [`docs/HomePilot_Market_Intelligence_Master_Knowledge_Base.md`](docs/HomePilot_Market_Intelligence_Master_Knowledge_Base.md): Consolidated master knowledge base.
* [`docs/homepilot_market_intelligence_technical_spec.md`](docs/homepilot_market_intelligence_technical_spec.md): Core schemas, taxonomy, and scoring formulas.
* [`docs/homepilot_grokbot_desktop_and_mobile_synchronization_spec.md`](docs/homepilot_grokbot_desktop_and_mobile_synchronization_spec.md): GrokBot master persona prompt and synchronization routines.
* [`docs/homepilot_mcp_and_api_builder_connection_guide.md`](docs/homepilot_mcp_and_api_builder_connection_guide.md): MCP vs. REST API integration guide.

---

## 12. License & Confidentiality

Internal and proprietary to **HomePilot Technologies Ireland**. All rights reserved. Strictly isolated with zero code, schema, or policy dependencies on the standalone Mortgage Calculator Matrix.
