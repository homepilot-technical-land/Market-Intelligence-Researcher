# HomePilot External Website Research Tool — Firecrawl v1 to v2 Migration & Utilization Research Guide

**Document Reference:** `docs/homepilot_firecrawl_v1_to_v2_migration_and_utilization_guide.md`  
**Project:** HomePilot Market Intelligence Researcher (`External Website Research Tool`)  
**Source Documentation Reviewed:** Official Firecrawl v2 Migration Guide (`https://docs.firecrawl.dev/migrate-to-v2`) & Firecrawl v2 API Reference / Feature Specs (`https://docs.firecrawl.dev/llms.txt`)  
**Date:** December 10, 2026  
**Priority:** Critical (Immediate Cutover Required)  
**Implementation Status:** **Phase 0 + Phase 1 + Core Phase 2 Quick Wins Implemented & Live-Verified on Dec 10, 2026** (All `/v1/` endpoints migrated to `/v2/`; live `/v2/team/credit-usage`, `/v2/map`, `/v2/search`, `/v2/scrape`, and `changeTracking` verified HTTP 200)

---

> [!CAUTION]
> **v1 Sunset Deadline Passed:** Firecrawl's v1 API (`/v1/scrape`, `/v1/crawl`, `/v1/batch/scrape`, `/v1/search`, `/v1/map`, and account endpoints) shut down on **Thursday, December 10, 2026 at 15:00 UTC** and now returns **HTTP 410 Gone**.
>
> Because `FirecrawlConnector` catches HTTP errors and silently falls back to offline simulation in `map_urls()` and `search()`, **production runs on Render (`homepilot-scheduler-daemon`, `homepilot-market-intelligence-mcp`, `homepilot-intelligence-service`) will either fail scrapes with HTTP 410 or silently ingest simulated placeholder data** until migrated to `/v2/`.

---

## 1. Executive Summary

An end-to-end audit of `External Website Research Tool` shows that Firecrawl powers **78 of 83 registered intelligence sources** (`76` `firecrawl` + `2` `exa_and_firecrawl` in `config/sources_registry.json`), plus the MCP server (`src/mcp_server.py`), the Tri-Directional Synapse Mesh (`src/coordination/mesh_director.py`), dynamic authority discovery (`src/intelligence/authority_discovery.py`), and opportunity dispatching (`src/intelligence/opportunity_engine.py`).

### Key Audit Takeaways
1. **Direct REST Integration (No SDK Installed):** The project does not install `firecrawl-py` or `@mendable/firecrawl-js` (`requirements.txt` uses `httpx>=0.27.0`; `services/application_service/package.json` has zero Firecrawl references). All live calls are centralized inside **`src/connectors/firecrawl_connector.py`** across four endpoints: `/v1/scrape`, `/v1/batch/scrape`, `/v1/map`, and `/v1/search`.
2. **Untouched Legacy Endpoints:** Calls to `/v1/extract`, `/v1/deep-research`, and `/v1/llmstxt` are excluded from the v1 sunset. None of these three endpoints are used anywhere in this repository.
3. **Not Just a URL Swap:** Changing `/v1/` to `/v2/` alone **will break production**. Three response/request contracts change incompatibly (`map` links become objects, `search` moves results to `data.web` and drops `lang`, and `batch/scrape` requires async job polling + `ignoreInvalidURLs: true`). Additionally, v2's **2-day default `maxAge` cache** will silently blind `FeedMonitoringPipeline` and `SemanticDiffEngine` to daily updates unless explicitly overridden, and v2's **automatic provider-routed social URLs** will break `mcp_server.py`'s Instagram handler (HTTP 400) or incur 8–50 credit surcharges.
4. **High-ROI v2 Capabilities Available Immediately:** Beyond fixing the cutover, Firecrawl v2 introduces **free Search Highlights**, **news/PDF search filters & `tbs` freshness**, **zero-extra-cost `changeTracking` (`git-diff`)**, **managed `/v2/monitor` with HMAC webhooks**, **grounded PDF/Office parsing (`maxPages`, `pageMarkers`, `blocks`)**, **`/v2/map` relevance search**, and **live `/v2/team/credit-usage` budget reconciliation** — all directly aligned with HomePilot's Irish housing intelligence workflows and strict €14/€91 credit caps.

---

## 2. Complete Codebase Audit: Every Firecrawl v1 Touchpoint

### 2.1 File-by-File Impact Inventory

| File | Current Usage / State | v2 Impact Severity | Action Required |
|---|---|---|---|
| `src/connectors/firecrawl_connector.py` | Raw `httpx` calls to `/v1/scrape` (L127), `/v1/batch/scrape` (L248), `/v1/map` (L298), `/v1/search` (L348); duplicate `search_then_scrape()` (L390 & L488); action builders (L570–588) | **Critical (Breaking)** | Migrate all 4 endpoints to `/v2/`, fix response parsers, add async batch polling, fix `maxAge`, remove `lang`, fix action builders, delete duplicate method, add `/v2/team/credit-usage` |
| `src/pipeline/runner.py` | Calls `map_urls()` expecting `List[str]` (L158–176); calls `scrape_url()` for daily/weekly diffing (L242); `EXCLUDE_PATTERNS` drops `.pdf` (L44) | **High (Breaking if `map_urls` changes return type)** | Preserve `List[str]` compatibility or upgrade to consume v2 `{url, title, description}` objects in `evaluate_semantic_score()`; pass freshness `max_age` |
| `src/pipeline/monitor.py` | Calls `map_urls()` (L54) and `scrape_url()` (L61) for change detection | **High (Silent Stale Data)** | Without `max_age=0` or `changeTracking`, v2's 48h default cache causes false "no change" no-ops while still consuming 1 credit/page |
| `src/mcp_server.py` | `scrape_web_url` (L439), `search_web_sources` (L466), `extract_social_thread` (L508, L531, L556, L564, L576, L585) | **High (Breaking + Cost Risk)** | L576 sends `actions` on Instagram URLs -> fails in v2 with `400 THIRD_PARTY_DATA_UNSUPPORTED_OPTION` (and without `actions`, costs 8–50 credits); enforce domain policy & expose v2 `sources`/`tbs` |
| `src/coordination/mesh_director.py` | Calls `batch_scrape_urls()` (L293); enqueues `.pdf` links to `FIRECRAWL_BATCH_SCRAPE` (L99–111) | **High (Reliability + Cost Risk)** | Benefits immediately from fixed async `/v2/batch/scrape` polling; MUST enforce PDF `maxPages` cap so a 100-page council PDF doesn't burn 101 credits |
| `src/coordination/budget_tracker.py` | Tracks local `firecrawl_credits_used` against 5,000 (Hobby) / 100,000 (Standard) limits | **Medium (Drift Risk)** | `map_urls()` (1 credit) and `search()` (2 credits/10 results) are currently unrecorded; add live sync via `GET /v2/team/credit-usage` |
| `src/models/source.py` & `config/sources_registry.json` | `FirecrawlConfig.max_depth` (L7); 79 of 83 sources specify `discovery.max_depth` (2 or 3) and 70 specify `crawl`/`targeted_crawl` | **Medium (Schema Drift)** | v2 `/v2/crawl` removed `maxDepth`; migrate schema to `max_discovery_depth` (hops) or RE2 path regexes when wiring `/v2/crawl` |
| `src/intelligence/authority_discovery.py` | Calls `connector.search(query=query, limit=5)` (L134) | **Low (Works once `search()` fixed)** | Can immediately leverage v2 `country="IE"`, `location="Ireland"`, `excludeDomains`, and free Search Highlights |
| `src/intelligence/opportunity_engine.py` | Calls `connector.search_then_scrape(query=q, search_limit=3, scrape_limit=1)` (L336) | **Low (Works once `search()` fixed)** | Can add `sources=["web", "news"]` and `tbs="qdr:w"` for fresher regional opportunity alerts |
| `cli.py` | Exposes `check-connections`, `scrape-url`, `search`, `search-then-scrape`, `discover-authorities` | **Low** | Upgrade `check-connections` to call live `GET /v2/team/credit-usage` instead of only checking if the key string is non-empty |
| `tests/test_firecrawl_connector.py` & `tests/test_research_intelligence_v2.py` | Unit tests mock `/v1/` shapes and test old `build_write_action`/`build_scroll_action` | **Medium** | Add v2 HTTP mock tests for `/v2/scrape`, `/v2/batch/scrape` (async submit + poll), `/v2/map` (object links), `/v2/search` (`data.web`/`data.news`), and updated action schemas |
| `docs/homepilot_firecrawl_integration_and_live_pipeline_report.md`, `docs/homepilot_api_connections_mongodb_and_operator_handbook.md`, `docs/homepilot_api_pricing_and_ingestion_capacity_analysis.md` | Reference `/v1/scrape`, `/v1/map`, `/v1/search`, and v1 pricing assumptions | **Low (Docs)** | Update endpoint references to `/v2/` after migration |

> [!NOTE]
> **No Firecrawl v1 calls exist in `services/application_service/` (Node.js) or `render.yaml` URLs.** `render.yaml` only injects `FIRECRAWL_API_KEY`; `FIRECRAWL_API_URL` in `.env.example` is `https://api.firecrawl.dev` (without `/v1`), which stays valid as the base host. Note also that `/api/v1/intelligence/*` in `src/api/intelligence_api.py` and `https://api.x.ai/v1/chat/completions` in `operator_dialogue.py` are HomePilot's own FastAPI routes and xAI's API respectively — leave those unchanged.

---

## 3. Breaking Changes & Subtle Traps (v1 → v2 Deep Dive)

### 3.1 Endpoint Path Changes
| v1 Endpoint | v2 Endpoint | Notes for HomePilot |
|---|---|---|
| `POST /v1/scrape` | `POST /v2/scrape` | Same path; default `maxAge` is now 2 days (`172800000` ms) |
| `POST /v1/batch/scrape` | `POST /v2/batch/scrape` | Async submit returns `{success, id, url}`; poll `GET /v2/batch/scrape/{id}` |
| `POST /v1/map` | `POST /v2/map` | `links` now returns objects `{url, title, description}` instead of strings |
| `POST /v1/search` | `POST /v2/search` | Results move from `data: []` to `data.web` / `data.news` / `data.images`; default `limit` is now `10` (was `5`) |
| `GET /v1/crawl/ongoing` | `GET /v2/crawl/active` | Only path rename in v2 (relevant when implementing crawl management) |
| `GET /v1/team/credit-usage` | `GET /v2/team/credit-usage` | Response keys changed from `snake_case` to `camelCase` (`remainingCredits`, `planCredits`, `billingPeriodStart`, `billingPeriodEnd`) |

### 3.2 Critical Breaking Change #1: `/v2/map` Returns Objects, Not Strings
In v1, `POST /v1/map` returned `"links": ["https://...", ...]`.  
In v2, `POST /v2/map` returns:
```json
{
  "success": true,
  "links": [
    {
      "url": "https://www.ccpc.ie/consumers/money/buying-a-home/",
      "title": "Buying a home - CCPC",
      "description": "Independent guidance on mortgages, deposits, and fees."
    }
  ]
}
```
**Impact in this repo:** `src/connectors/firecrawl_connector.py` (L301–303) returns `data.get("links", [])` verbatim, and both `src/pipeline/runner.py` (L161–166) and `src/pipeline/monitor.py` (L56–61) immediately run `re.search(..., url)` and `url.lower()` expecting `str`. Passing a `dict` will crash with `TypeError` / `AttributeError`.

**Fix Strategy:**
- Extract `[item["url"] if isinstance(item, dict) else item for item in links if ...]` inside `map_urls()` to maintain 100% backward compatibility.
- Add a companion method `map_urls_rich(...) -> List[Dict[str, str]]` returning `{url, title, description}` so `runner.py` can score page titles and descriptions before scraping (see Section 5.1).

### 3.3 Critical Breaking Change #2: `/v2/search` Response Shape & Removed `lang` Parameter
In v1, `POST /v1/search` returned `"data": [{url, title, description, ...}]`.  
In v2, `POST /v2/search` groups results by source type:
```json
{
  "success": true,
  "data": {
    "web": [
      { "url": "...", "title": "...", "description": "...", "position": 1 }
    ],
    "news": [
      { "url": "...", "title": "...", "snippet": "...", "date": "2 hours ago", "position": 1 }
    ]
  }
}
```
**Impact in this repo:**
1. `firecrawl_connector.py:353` iterates `for item in data.get("data", []):`. On a v2 dict `{"web": [...]}`, iterating yields the string `"web"` and immediately crashes on `item.get("url")`!
2. `firecrawl_connector.py:341` sends `"lang": lang` in the JSON body. Checking the official v2 OpenAPI specification for `POST /v2/search`, **`lang` is not a valid v2 search property**. Geo/locale targeting in `/v2/search` uses `country` (ISO 3166-1 alpha-2, e.g., `"IE"`) and `location` (e.g., `"Ireland"` or `"Dublin,Ireland"`).
3. Default `limit` in v2 increased from `5` to `10` (still 2 credits for 1–10 results). Keep explicit `limit` in all calls, and note that when requesting multiple `sources` (e.g. `["web", "news"]`), `limit` applies **per source type** (so `limit=5` with 2 sources returns up to 10 results = 2 credits).

### 3.4 Critical Breaking Change #3: `/v2/batch/scrape` Async Contract & `ignoreInvalidURLs`
Look closely at `src/connectors/firecrawl_connector.py` (L248–270):
- `POST /v2/batch/scrape` is **asynchronous** — it returns `{"success": true, "id": "<job_id>", "url": "https://api.firecrawl.dev/v2/batch/scrape/<job_id>"}`, **not** `"data": [...]`.
- Currently, because `batch_scrape_urls()` only checks `if "data" in batch_data`, every live batch call submits a background job on Firecrawl (which starts consuming credits!) AND then falls through to lines 273–283 to **re-scrape every URL sequentially via `scrape_url()` — double-billing credits!**
- Furthermore, in v2, `ignoreInvalidURLs` defaults to `false`: if even **one** URL in a batch of 25 is malformed or unsupported, Firecrawl rejects the entire request with HTTP `400`.

**Fix Strategy:**
- Always pass `"ignoreInvalidURLs": True` in the batch payload.
- Capture `job_id = batch_data["id"]`, poll `GET /v2/batch/scrape/{job_id}` with exponential/fixed backoff (`poll_interval=2s`, bounded timeout), follow `next` pagination URLs until `status in ("completed", "failed", "cancelled")` and no further non-empty `data` pages remain, and only record `creditsUsed` reported by the terminal status payload (or `len(results)`).
- Never fall through to sequential `scrape_url()` after a batch job has already been accepted with a valid `job_id`!

### 3.5 Critical Behavior Trap #4: v2 Default 2-Day Cache (`maxAge: 172800000`) vs. Change Detection
In Firecrawl v2, `/v2/scrape` caches scraped pages by default for **48 hours** (`maxAge = 172800000` ms, soft cap 7 days `604800000` ms).
- **Important billing fact from Firecrawl v2 docs:** *"Cached results still cost 1 credit per page. Caching improves speed and latency, not credit usage."*
- **Why this hurts HomePilot if ignored:** `config/sources_registry.json` has **71 daily sources** (`cadence: "daily"`), and `FeedMonitoringPipeline` (`src/pipeline/monitor.py`) and `MarketIntelligencePipeline` (`src/pipeline/runner.py`) scrape those pages to feed `SemanticDiffEngine`. If `maxAge` is omitted, a Tuesday scrape of a page scraped on Monday returns Monday's cached copy (`metadata.cacheState == "hit"`), costs 1 credit, produces an identical SHA-256 hash, and **misses a mortgage rate or Help to Buy policy change for up to 48 hours**.

**Fix Strategy — Cadence-Aware `maxAge`:**
| Context | Recommended `maxAge` | Why |
|---|---|---|
| Daily / high-priority change monitoring (`monitor.py`, Tier-1 statutory/lender sources) | `maxAge: 0` **or** `changeTracking` format (which automatically bypasses cache) | Guarantees live content for `SemanticDiffEngine` |
| Weekly sources (`cadence: "weekly"`) | `maxAge: 86400000` (24h) or `0` on scheduled run | Fast if recently scraped by another worker, fresh across weekly runs |
| Interactive MCP lookups (`scrape_web_url`) / ad-hoc research | `maxAge: 3600000` (1 hour) or default `172800000` | Up to 500% faster latency for GrokBot & operators |
| Cache-only probe (`minAge: 1`) | Optional for zero-latency cache checks | Returns `404 SCRAPE_NO_CACHED_DATA` if uncached |

### 3.6 Critical Cost & Breaking Trap #5: Provider-Routed Social URLs & `mcp_server.py`
Firecrawl v2 automatically routes supported social URLs through third-party data providers across `/v2/scrape`, `/v2/batch/scrape`, and `/v2/search` (with `scrapeOptions`) at provider pricing instead of 1 credit:
- **Instagram profiles / posts / reels:** **8–50 credits** per request
- **TikTok videos:** **10–30 credits** per request
- **LinkedIn profiles / companies / posts:** **2–40 credits** per request
- **X / Twitter posts / profiles:** **5 credits** per request

**Two immediate bugs exposed in `External Website Research Tool`:**
1. **`src/mcp_server.py:573–582`** (`extract_social_thread(platform="instagram", url_or_query="https://...")`) calls `firecrawl_conn.scrape_url(url=url_or_query, actions=[wait])`.
   - First, it bypasses `FirecrawlConnector.is_permitted_url()`, which explicitly blocks `instagram.com` in `STRICT_EXCLUDED_DOMAINS`!
   - Second, in Firecrawl v2, sending `actions` on a provider-routed URL (Instagram) **fails outright with `HTTP 400 THIRD_PARTY_DATA_UNSUPPORTED_OPTION`**.
   - Third, if `actions` were removed, every Instagram scrape would silently burn **8–50 credits** against the 5,000-credit Hobby cap!
2. **`/v2/search` with `scrapeOptions`** will route matching LinkedIn/Instagram/TikTok/X URLs through third-party providers even when `sources: ["web"]` is set.
   - **Fix:** Always pass `excludeDomains: ["instagram.com", "tiktok.com", "twitter.com", "x.com", "linkedin.com", "pinterest.com"]` on general `/v2/search` calls (except when `includeDomains` is used, since the two are mutually exclusive in v2).

### 3.7 Additional Bugs Found During Audit
1. **Duplicate `search_then_scrape()` definition (`src/connectors/firecrawl_connector.py` L390–409 & L488–550):** The incomplete first definition at L390 is silently shadowed by L488. Delete lines 387–410.
2. **Invalid v2 Action Builder Schemas (`src/connectors/firecrawl_connector.py` L580–589):**
   - `build_write_action(selector, text)` currently emits `{"type": "write", "selector": selector, "text": text}`. Per the v2 OpenAPI schema, `write` **does not take `selector`** — it only takes `{"type": "write", "text": text}` after a preceding `{"type": "click", "selector": selector}` action focuses the input.
   - `build_scroll_action(direction, amount)` currently emits `{"type": "scroll", "direction": direction, "amount": amount}`. Per the v2 OpenAPI schema, `scroll` takes `direction` (`"up"` | `"down"`) and optional `selector` (no `amount`).
3. **PDF Credit Explosion Risk (`src/coordination/mesh_director.py` L99–111):** `MeshDirector` automatically enqueues discovered `.pdf` links into `FIRECRAWL_BATCH_SCRAPE`. In v2, PDF parsing is enabled by default and bills **1 credit per PDF page** (`+1 credit/page`). A single 150-page Irish County Development Plan PDF will consume **150 credits** while `BudgetGovernanceTracker` only pre-checks `credits=1`! Fix by passing `parsers: [{"type": "pdf", "mode": "auto", "maxPages": 15}]` (or `parsers: []` when PDF parsing is unwanted).
4. **Deprecated `max_depth` in `FirecrawlConfig` & `sources_registry.json`:** 79 of 83 sources specify `"max_depth": 2` or `3`. Firecrawl v2 `/v2/crawl` has **no `maxDepth` parameter**. To preserve path-segment depth `N`, v2 requires Rust RE2 regexes in `includePaths` (`["^(/+[^/]+){0,N}/*$", "^(/+[^/]+){0,N}/+index\\.(html|php)/*$"]`) or `excludePaths` (`["^(/+[^/]+){N+1}"]` if `includePaths` is already set). `maxDiscoveryDepth` counts **link hops from the root**, not URL path segments.
5. **Good News on Proxy Pricing (`proxy` Parameter):** Contrary to earlier v1 stealth-proxy assumptions (5 credits), Firecrawl v2 docs confirm that **Enhanced Proxy (`proxy: "enhanced"` or `"auto"` escalation) now adds `+0` credits** (billed at the standard 1 credit/page). The `proxy` parameter itself is deprecated in favor of letting v2 default to `"auto"`. Also note: Ireland (`IE`) is not in Firecrawl's native proxy country table (closest EU proxies are `GB`, `NL`, `DE`, `FR`), so leave `location` unspecified on `/v2/scrape` unless an Irish site specifically geo-blocks US IPs (in which case `location: {"country": "IE", "languages": ["en-IE"]}` routes via nearest EU proxy with IE browser locale).

---

## 4. Architectural Decision: Raw `httpx` vs. Official Python SDK (`firecrawl-py`)

| Dimension | Option A: Keep Raw `httpx` in `FirecrawlConnector` | Option B: Adopt `firecrawl-py` (`Firecrawl` / `AsyncFirecrawl`) |
|---|---|---|
| **Cutover Speed** | **Fastest (< 1 hour)** — zero new dependencies, preserves exact return dicts and existing 40+ unit tests | Slower — requires adding `firecrawl-py` to `requirements.txt`, updating Render builds, refactoring response handling (SDK returns Pydantic models in `snake_case`, throws exceptions instead of returning `success: False`) |
| **Async Batch / Crawl Polling & Pagination** | Must write ~35 lines of polling + `next` loop ourselves | Built-in (`batch_scrape`, `crawl`, `watcher` WebSocket, `PaginationConfig`) |
| **API Feature Lag** | **Zero lag** — can immediately use brand-new v2 endpoints/fields (e.g., `/v2/monitor`, `/v2/parse` `blocks`, `/v2/team/credit-usage`) | Occasional minor lag on newest fields |
| **Consistency with Codebase** | Matches `ExaConnector`, `GrokService`, and `RedditConnector` (all use raw `httpx`) | Introduces a standalone SDK paradigm for 1 of 4 external APIs |
| **Render Free-Tier Footprint** | Minimal build time and memory footprint | Slightly heavier dependency tree |

**Recommendation:** Execute **Option A (Raw `httpx` v2 upgrade)** immediately to restore live service from HTTP 410 today with minimal risk and full control over `BudgetGovernanceTracker` hooks. Only consider introducing `firecrawl-py` (`AsyncFirecrawl`) later if you adopt heavy multi-turn `/v2/agent` or WebSocket streaming workflows.

---

## 5. High-Value Firecrawl v2 Capabilities to Utilize in This Project

Below is a prioritized mapping of Firecrawl v2's new capabilities directly onto the architecture of `External Website Research Tool`.

```mermaid
flowchart TD
    subgraph Discovery["1. Smarter Discovery (Low Credit Burn)"]
        MapV2["POST /v2/map<br/>(search + {url,title,desc} · 1 cr)"]
        SearchV2["POST /v2/search<br/>(sources: web+news, tbs, Highlights · 2 cr/10)"]
    end

    subgraph Ingestion["2. Precision Extraction & Parsing"]
        BatchV2["POST /v2/batch/scrape<br/>(ignoreInvalidURLs + async poll)"]
        ScrapeV2["POST /v2/scrape<br/>(cadence maxAge + git-diff changeTracking · 1 cr)"]
        ParseV2["POST /v2/scrape & /v2/parse<br/>(PDF maxPages + blocks + pageMarkers)"]
    end

    subgraph Managed["3. Managed Monitoring & Webhooks"]
        MonitorV2["POST /v2/monitor<br/>(Tier-1 Irish Statutory URLs + Goal Judge)"]
        WebhookAPI["FastAPI Webhook Endpoint<br/>POST /api/v1/webhooks/firecrawl<br/>(HMAC X-Firecrawl-Signature)"]
    end

    subgraph Governance["4. Live Budget & Health Governance"]
        CreditAPI["GET /v2/team/credit-usage<br/>+ /v2/activity + /v2/team/queue-status"]
        BudgetGov["BudgetGovernanceTracker<br/>+ Local PIIScrubber (0 cr)"]
    end

    MapV2 -->|"Title+Desc Tier-2 Scoring"| BatchV2
    SearchV2 -->|"Free Highlights -> Pre-Filter"| ScrapeV2
    BatchV2 -->|"Extracted Docs + Outbound PDFs"| ParseV2
    ScrapeV2 -->|"Zero-Cost git-diff"| DiffEng["SemanticDiffEngine & MongoDB"]
    ParseV2 -->|"bbox + markdownSpan"| Evidence["SourceEvidence (Rule B-02)"]
    MonitorV2 -->|"Push on Meaningful Change"| WebhookAPI --> DiffEng
    CreditAPI <-->|"Live Reconciliation"| BudgetGov
```

### 5.1 Upgrade `runner.py` Discovery with `/v2/map` Relevance Search & Metadata Scoring
- **What's New in v2:** `/v2/map` still costs **1 credit per call** regardless of `limit` (up to 100,000), but now accepts a **`search` query parameter** to rank discovered URLs by relevance AND returns **`title` and `description`** alongside every `url`, plus `sitemap: "include" | "skip" | "only"`, `ignoreQueryParameters: true` (default), and `ignoreCache`.
- **How to Apply Here:**
  - In `src/pipeline/runner.py` (`run_source_discovery`), synthesize a `search` hint from `source.tags` (just like `run_exa_sniper_discovery` already does on L197–198) and pass it to `map_urls_rich(source.root_url, search=tag_query, limit=limit)`.
  - Upgrade `evaluate_semantic_score(url, title="", description="")` to score the **page title and description**, not just URL slugs. Many Irish council and lender pages have opaque URLs (e.g., `/en/node/4812` or `/document-library/item-22`) that currently fail URL-only scoring (`< 0.5`).
  - **Impact:** Higher signal recall on Irish statutory/council portals at **0 additional credits**.

### 5.2 Upgrade Search, Authority Discovery & Opportunity Dispatch with v2 Search Enhancements
- **What's New in v2:**
  - **Search Highlights ON by default (0 extra credits):** `/v2/search` replaces generic meta descriptions with rich, query-relevant Markdown passages from the page (`description` for web, `snippet` for news).
  - **Multi-Source Search (`sources: ["web", "news", "images"]`):** Query Irish housing news articles alongside web pages.
  - **Time-Based Search (`tbs`):** Filter by past hour (`qdr:h`), past 24h (`qdr:d`), past week (`qdr:w`), past month (`qdr:m`), custom date ranges (`cdr:1,cd_min:...,cd_max:...`), and sort newest first (`sbd:1`).
  - **Server-Side Domain & Category Filtering:** `includeDomains`, `excludeDomains` (mutually exclusive), `categories: ["pdf", "research"]`, and `ignoreInvalidURLs: true`.
  - **Search Enrichment (`data.additionalResults`, 0 extra credits):** Automatically attaches structured company/entity summaries when relevant.
  - **Search Feedback Credit Refund (`POST /v2/search/{jobId}/feedback`):** First feedback submission per search job can refund **1 credit** (subject to team limits).
- **How to Apply Here:**
  - In `FirecrawlConnector.search()`, default to `country="IE"`, `location="Ireland"`, `ignoreInvalidURLs=True`, and `excludeDomains=STRICT_EXCLUDED_DOMAINS` (when `include_domains` is not passed).
  - Feed v2's **free Search Highlights** directly into `search_then_scrape()` Step 2 filtering and optionally into `ClaimEvidenceEngine` (mirroring the existing Exa AI Zero-Token Highlight Fast-Path!).
  - In `src/intelligence/opportunity_engine.py` and `src/mcp_server.py` (`search_web_sources`), add `sources=["web", "news"]` and `tbs="sbd:1,qdr:w"` to surface breaking Irish mortgage rate cuts, budget announcements, and First Home Scheme updates immediately.
  - Use `categories=["pdf"]` with `includeDomains=["gov.ie", "housing.gov.ie", "centralbank.ie", "rtb.ie"]` to hunt official Irish policy circulars and quarterly housing reports directly.

### 5.3 Supercharge `FeedMonitoringPipeline` & `SemanticDiffEngine` with Zero-Cost `changeTracking`
- **What's New in v2:** Adding `{"type": "changeTracking", "modes": ["git-diff"], "tag": "daily"}` alongside `"markdown"` in `formats` costs **+0 extra credits** (still 1 credit/page total!).
- **Why It's Better Than Local Hash-Only Diffing Alone:**
  - **Automatically bypasses the 2-day cache** (`maxAge` is ignored), guaranteeing fresh pulls.
  - **Whitespace, content-order, and antibot-iframe resistant** — eliminates false positives that currently trigger `SemanticDiffEngine` when a dynamic nonce or cookie banner shifts.
  - Detects **`"removed"`** pages (HTTP 404/gone) and **`visibility: "hidden"`** (URL live but unlinked from site nav/sitemap — great for catching quietly archived housing scheme pages!).
  - Supports **`tag`** namespaces (`"daily"`, `"weekly"`, `"hourly_12"`) matching `IntelligenceSource.cadence`.
  - **Selective 5-Credit `json` Change Tracking:** Reserve `modes: ["json"]` (+4 credits = 5 credits/page) strictly for the ~10–15 highest-value structured pages (e.g., AIB/BOI/PTSB/Avant/EBS mortgage rate tables, First Home Scheme county price caps, Revenue Help to Buy limits) to get exact `{"previous": "3.45%", "current": "3.20%"}` deltas without spending Grok LLM tokens!

### 5.4 Offload Tier-1 Statutory Watchlists to Managed `/v2/monitor` + FastAPI Webhooks
- **What's New in v2:** Firecrawl `/v2/monitor` runs scheduled `scrape`, `crawl`, or `search` monitors (down to 5-minute intervals), compares snapshots, optionally runs an AI **Goal Judge (+1 credit ONLY when a page actually changes)**, returns `estimatedCreditsPerMonth` up front, and pushes **HMAC-SHA256 signed webhooks** (`X-Firecrawl-Signature: sha256=...`) with automatic retries (1m, 5m, 15m).
- **How to Apply Here:**
  - `render.yaml` runs `homepilot-intelligence-service` (FastAPI) on Render's free tier alongside `homepilot-scheduler-daemon`.
  - Add a verified webhook receiver endpoint `POST /api/v1/webhooks/firecrawl` to `src/api/intelligence_api.py` (verifying `X-Firecrawl-Signature` using `FIRECRAWL_WEBHOOK_SECRET`, returning `200 OK` within 10s, and enqueueing work into `SynapseManager`).
  - Register a handful of **Tier-1 Statutory Monitors** (Central Bank macroprudential rules, Revenue HTB, First Home Scheme price caps, RTB Rent Index, CSO Housing) with explicit plain-language goals (e.g., *"Alert only when Irish mortgage LTI/LTV rules, Help to Buy relief caps, county price ceilings, or interest rates change. Ignore navigation, dates, or unrelated press releases."*).
  - Also attach `webhook` to large `/v2/batch/scrape` jobs so `MeshDirector` receives streaming `batch_scrape.page` events instead of blocking worker threads polling.

### 5.5 Grounded PDF & Office Document Extraction (`/v2/scrape` `parsers` & `/v2/parse`)
- **What's New in v2:**
  - `/v2/scrape` auto-parses public `.pdf`, `.docx`, `.xlsx`, `.pptx`, `.csv`, `.ods`, `.odt` URLs; `/v2/parse` accepts direct local file uploads up to 50 MB (`multipart/form-data`).
  - **PDF Options (`parsers`):** `mode` (`"auto"`, `"fast"`, `"ocr"`), **`maxPages`** (hard credit cap!), plus **three zero-extra-cost provenance features**:
    - `pages: true` -> physical per-page markdown array (`data.pages`)
    - `pageMarkers: true` -> injects `<!-- page N -->` comments inside `markdown`
    - `blocks: true` -> typed layout blocks (`title`, `table`, `text`, etc.) with normalized bounding boxes `bbox` and `markdownSpan: [start, end)` character offsets!
- **How to Apply Here:**
  - **Strict Cost Guard:** Whenever `MeshDirector` or `FirecrawlConnector` scrapes a `.pdf`, set `parsers: [{"type": "pdf", "mode": "auto", "maxPages": 15, "pageMarkers": True, "blocks": True}]`. For standard HTML crawls where PDFs should never burn multi-page credits, pass `parsers: []` (or keep `.pdf` excluded in `EXCLUDE_PATTERNS`).
  - **Rule B-02 Citation Grounding:** Use `pageMarkers` and `blocks` (`markdownSpan` -> `pageNumber` + `bbox`) to upgrade `SourceEvidence` so every claim extracted from a Central Bank PDF or County Council housing strategy cites the **exact page number and layout block** deterministically — at **0 extra credits**!
  - **Excel / CSV Reports:** `/v2/scrape` on `.xlsx` URLs (e.g., CSO or Department of Housing spreadsheets) converts each worksheet into clean Markdown tables with H2 sheet headings — enabling `ClaimEvidenceEngine` to ingest government spreadsheets directly.
  - **Local Uploads (`/v2/parse`):** Add an operator CLI command (`python cli.py parse-file ./circular.pdf`) or FastAPI upload endpoint for PDFs/Word docs shared offline or behind manual portals.

### 5.6 Activate Native `/v2/crawl` for the 70 Crawl-Configured Sources
- **What's New in v2:**
  - Natural-language **`prompt`** parameter on `POST /v2/crawl` auto-generates crawl options, plus **`POST /v2/crawl/params-preview`** to inspect the generated `includePaths`/`excludePaths`/`limit` before spending a single credit.
  - Renamed `crawlEntireDomain` (was `allowBackwardLinks`), `sitemap: "include" | "skip" | "only"` (was `ignoreSitemap`), `GET /v2/crawl/active` (was `/v1/crawl/ongoing`), and **`GET /v2/crawl/{id}/errors`** (returns failed URLs and `robotsBlocked` URLs).
- **How to Apply Here:**
  - `config/sources_registry.json` already defines `crawl` (18 sources), `targeted_crawl` (52 sources), and `map_then_crawl` (8 sources), yet `FirecrawlConnector` never implemented a crawl method!
  - Add `start_crawl()`, `get_crawl_status()`, `get_crawl_errors()`, and `preview_crawl_params()` to `FirecrawlConnector` (always enforcing an explicit `limit` — NEVER omit `limit`, since v2 defaults to `10,000`!).
  - Remember v2's `includePaths` rule: patterns are Rust RE2 regexes matched against the pathname, **and the starting URL itself must match `includePaths`** or the crawl returns 0 pages.
  - Pipe `GET /v2/crawl/{id}/errors` into `MeshDirector.trigger_dead_link_recovery()` automatically!

### 5.7 Live Credit Reconciliation & Operational Observability
- **What's New in v2:**
  - `GET /v2/team/credit-usage` -> returns `{remainingCredits, planCredits, billingPeriodStart, billingPeriodEnd}` (camelCase!).
  - `GET /v2/team/credit-usage/historical` -> daily historical burn breakdown.
  - `GET /v2/team/queue-status` -> live concurrent browser queue depth (Hobby = 5 concurrent browsers, Standard = 25).
  - `GET /v2/activity` -> lists the team's last 24 hours of jobs (with job IDs for debugging/recovery).
  - **Dashboard API Key Spend Limits:** Firecrawl now lets you cap each individual API key per day/week/month server-side (e.g., separate keys & daily caps for `homepilot-scheduler-daemon` vs. `homepilot-market-intelligence-mcp`).
- **How to Apply Here:**
  - Add `get_credit_usage()` to `FirecrawlConnector` and call it inside `cli.py check-connections`, `src/api/intelligence_api.py` health checks, and `BudgetGovernanceTracker.sync_with_firecrawl_api()`.
  - Fix the local tracking gap: call `budget_tracker.can_consume_firecrawl()` & `record_firecrawl_consumption()` in `map_urls()` (1 credit), `search()` (`2 * ceil(limit / 10)` credits), and PDF scrapes (`metadata.numPages` credits when present).
  - Set a **server-side daily spend limit** on your Firecrawl API keys in the Firecrawl dashboard (`200/day` on Hobby or `3,333/day` on Standard) matching `config/budget_and_quota_policy.json` as a defense-in-depth hard stop.

### 5.8 New v2 Features to Use Selectively — or Explicitly Skip

| v2 Feature | Credit Cost | Verdict for HomePilot | Rationale |
|---|---|---|---|
| **`summary` scrape format** | 1 credit (same as markdown) | **Adopt selectively** | Combine `["markdown", "summary"]` on long policy pages to generate fast briefing blurbs for `DailyBriefingGenerator` at **0 extra credits** (saving Grok input tokens!). |
| **`links` scrape format** | 1 credit (same as markdown) | **Adopt selectively** | Request `["markdown", "links"]` to capture outbound PDF/statutory links even when they live in buttons/menus outside main markdown, strengthening `extract_outbound_entities()`. |
| **`branding` scrape format** | 1 credit (same as markdown) | **Optional (Competitive Intel)** | Useful if tracking Irish developer/lender brand refreshes or building competitor profiles. |
| **`/v2/agent` (`spark-2`)** | **5 free runs/day**, dynamic after (`maxCredits` cap) | **Adopt selectively (capped)** | Powerful for hard ad-hoc GrokBot questions (e.g., *"Find all active Kildare affordable housing schemes with open application windows right now"*). Always pass `maxCredits` and stay within the 5 free daily runs on Hobby tier. |
| **Stateful `/v2/scrape/{id}/interact`** | 2–7 credits / browser minute | **Use only for JS forms / calculators** | Replaces brittle `actions` arrays for interactive Irish bank mortgage calculators or paginated planning portals (use Playwright `code` mode = 2 credits/min instead of `prompt` mode = 7 credits/min). |
| **`redactPII` (`redact_pii=True`)** | **+4 credits / page** (5 total; +4 per PDF page!) | **Skip as default** | HomePilot already has a zero-cost, Ireland-specific `PIIScrubber` (`src/normalisation/pii_scrubber.py`) that redacts Irish **PPSNs**, **IE IBANs**, `+353` phones, and emails locally. Don't pay 5x credits unless required for external compliance on community scrapes. |
| **`/v2/search/gov` (Government Index)** | Free (0 credits) | **Skip for Irish law** | Official docs explicitly note the Government Index focuses on **US federal, state, and local** law. Keep using `/v2/search` with `includeDomains: ["gov.ie", "housing.gov.ie", "irishstatutebook.ie", "centralbank.ie"]` + Exa AI. |
| **Zero Data Retention (`zeroDataRetention`)** | +1 credit/page (Enterprise only) | **Skip** | HomePilot scrapes public housing/market data on Hobby/Standard plans. |
| **Firecrawl Local & `firecrawl-mcp@latest`** | Free local binary | **Great for Dev/Testing** | `Firecrawl Local` serves the v2 API on `localhost` for zero-credit integration testing of `FirecrawlConnector`! |

---

## 6. Phased Migration & Implementation Roadmap

### Phase 0: Emergency Cutover — Restore Live API Today (< 1 Hour)
1. **Update `src/connectors/firecrawl_connector.py`:**
   - Replace all 4 endpoint URLs: `/v1/scrape` -> `/v2/scrape`, `/v1/batch/scrape` -> `/v2/batch/scrape`, `/v1/map` -> `/v2/map`, `/v1/search` -> `/v2/search`.
   - Update `map_urls()` to extract `item["url"]` from v2 link objects (handling both `dict` and `str` defensively).
   - Update `search()` to read `data.get("data", {}).get("web", [])` (plus `news` if requested), remove `"lang"`, add `country="IE"` & `location="Ireland"` & `ignoreInvalidURLs=True` & default `excludeDomains=STRICT_EXCLUDED_DOMAINS`.
   - Add `max_age: Optional[int] = None` parameter to `scrape_url()` and pass `max_age=0` from `src/pipeline/monitor.py` and `src/pipeline/runner.py`.
   - Delete the duplicate `search_then_scrape()` definition (lines 387–410).
   - Fix `build_write_action()` (return click+write or document focus requirement without `selector` on `write`) and `build_scroll_action()` (drop `amount`, add optional `selector`).
2. **Fix `src/mcp_server.py` (L573–582):**
   - Stop calling `firecrawl_conn.scrape_url()` with `actions` on Instagram URLs (enforce `STRICT_EXCLUDED_DOMAINS` / route to search snippets or guard against 8–50 credit provider-routed scrapes).
3. **Update Tests & Verify Live:**
   - Add mocked `/v2/` response tests in `tests/test_firecrawl_connector.py` verifying v2 shapes for `scrape`, `map`, `search`, and `batch_scrape`.
   - Run `pytest` and live CLI smoke checks (`python cli.py check-connections`, `python cli.py search --query "First Home Scheme Ireland" --limit 3`, `python cli.py scrape-url --url "https://www.ccpc.ie/consumers/money/buying-a-home/"`).

### Phase 1: Reliability & Cost Governance Hardening (Week 1)
1. **Fix `batch_scrape_urls()` async polling:** Submit to `POST /v2/batch/scrape` with `ignoreInvalidURLs: true`, poll `GET /v2/batch/scrape/{id}` until terminal status, paginate `next`, and eliminate the double-billing fallback bug.
2. **Add PDF `maxPages` cap:** Pass `parsers: [{"type": "pdf", "mode": "auto", "maxPages": 15, "pageMarkers": True}]` when scraping `.pdf` URLs (especially from `MeshDirector`), and `parsers: []` when PDF parsing is disabled.
3. **Wire Live Credit Reconciliation:** Implement `FirecrawlConnector.get_credit_usage()` (`GET /v2/team/credit-usage`), record `map` (1 cr) and `search` (`2 * ceil(limit/10)` cr) in `BudgetGovernanceTracker`, and display live `remainingCredits / planCredits` in `cli.py check-connections`.
4. **Configure Dashboard API Key Spend Limits:** Set daily credit caps on Firecrawl API keys matching Hobby (`200/day`) or Standard (`3,333/day`).

### Phase 2: v2 Feature Utilization for Irish Housing Intelligence (Weeks 2–3)
1. **Rich `/v2/map` Discovery:** Add `map_urls_rich(url, search=..., limit=...)` and update `runner.py:evaluate_semantic_score()` to score `url + title + description`.
2. **Zero-Cost `changeTracking` (`git-diff`):** Enable `formats=["markdown", {"type": "changeTracking", "modes": ["git-diff"], "tag": source.cadence}]` in `FeedMonitoringPipeline` (`monitor.py`) and short-circuit `changeStatus == "same"` before running local diffs or LLM scoring.
3. **News & Freshness Search:** Expose `sources=["web", "news"]`, `tbs` (`qdr:d`, `qdr:w`, `sbd:1`), and `categories=["pdf"]` in `FirecrawlConnector.search()`, `opportunity_engine.py`, and `mcp_server.py`.
4. **PDF Provenance Grounding:** Use `blocks: True` (`bbox`, `markdownSpan`) and `pageMarkers: True` on statutory PDFs to populate page-level citations in `SourceEvidence`.
5. **Migrate `FirecrawlConfig` & `sources_registry.json`:** Replace `max_depth` with `max_discovery_depth` / RE2 `include_paths` and wire `start_crawl()` + `get_crawl_errors()` (feeding errors to `MeshDirector.trigger_dead_link_recovery()`).

### Phase 3: Event-Driven Architecture (Month 1+)
1. **HMAC-Verified Webhook Receiver:** Add `POST /api/v1/webhooks/firecrawl` to `src/api/intelligence_api.py` (with `FIRECRAWL_WEBHOOK_SECRET` in `render.yaml`) for streaming `batch_scrape.page`, `crawl.page`, and `monitor.page` events.
2. **Managed `/v2/monitor` for Tier-1 Statutory Pages:** Register 5–10 core Irish housing/regulatory URLs with plain-language `goal` judges (+1 credit only on actual change) pushing real-time alerts into MongoDB & Daily Briefing.
3. **Selective `/v2/parse` & `/v2/agent`:** Expose local file parsing (`cli.py parse-file`) and budget-capped `/v2/agent` (`maxCredits=25`, leveraging 5 free daily runs) for complex GrokBot research directives.

---

## 7. Concrete Code Migration Reference (`src/connectors/firecrawl_connector.py`)

### 7.1 `/v2/scrape` (with Cadence `maxAge`, `parsers`, and `changeTracking`)
```python
payload: Dict[str, Any] = {
    "url": url,
    "formats": formats or ["markdown"],
    "onlyMainContent": only_main_content,
    "removeBase64Images": remove_base64_images,
    "excludeTags": exclude_tags if exclude_tags is not None else default_exclusions,
}
if max_age is not None:
    payload["maxAge"] = max_age  # Pass 0 for live change-monitoring runs
if parsers is not None:
    payload["parsers"] = parsers  # e.g. [{"type": "pdf", "mode": "auto", "maxPages": 15, "pageMarkers": True}]

response = self.client.post(f"{self.base_url}/v2/scrape", json=payload, headers=headers)
response.raise_for_status()
data = response.json()
page_data = data.get("data", {})
metadata = page_data.get("metadata", {})
# Account for multi-page PDF billing when numPages is reported
credits_charged = max(1, int(metadata.get("numPages", 1) or 1))
```

### 7.2 `/v2/map` (Object Links + Relevance `search`)
```python
def map_urls_rich(
    self,
    url: str,
    limit: int = 100,
    search: Optional[str] = None,
    sitemap: str = "include",
    ignore_cache: bool = False,
) -> List[Dict[str, str]]:
    payload: Dict[str, Any] = {
        "url": origin_url,
        "limit": limit,
        "sitemap": sitemap,
        "ignoreQueryParameters": True,
    }
    if search:
        payload["search"] = search
    if ignore_cache:
        payload["ignoreCache"] = True

    response = self.client.post(f"{self.base_url}/v2/map", json=payload, headers=headers)
    response.raise_for_status()
    raw_links = response.json().get("links", [])

    # Normalize v2 link objects (and defend against string fallbacks)
    normalized = []
    for item in raw_links:
        if isinstance(item, dict) and item.get("url"):
            normalized.append({
                "url": item["url"],
                "title": item.get("title", ""),
                "description": item.get("description", ""),
            })
        elif isinstance(item, str):
            normalized.append({"url": item, "title": "", "description": ""})
    return normalized

def map_urls(self, url: str, limit: int = 100, search: Optional[str] = None) -> List[str]:
    return [item["url"] for item in self.map_urls_rich(url=url, limit=limit, search=search)]
```

### 7.3 `/v2/search` (`data.web` / `data.news`, Drop `lang`, Add `excludeDomains` & `tbs`)
```python
payload: Dict[str, Any] = {
    "query": query,
    "limit": limit,
    "sources": sources or ["web"],
    "country": country or "IE",
    "location": location or "Ireland",
    "ignoreInvalidURLs": True,
}
if include_domains:
    payload["includeDomains"] = include_domains
else:
    payload["excludeDomains"] = exclude_domains or self.STRICT_EXCLUDED_DOMAINS
if tbs:
    payload["tbs"] = tbs  # e.g. "sbd:1,qdr:w"
if categories:
    payload["categories"] = categories  # e.g. ["pdf"]
if scrape_options:
    payload["scrapeOptions"] = scrape_options

response = self.client.post(f"{self.base_url}/v2/search", json=payload, headers=headers)
response.raise_for_status()
data_obj = response.json().get("data", {})

# v2 groups results under data.web, data.news, data.images
results = []
if isinstance(data_obj, dict):
    for item in data_obj.get("web", []):
        results.append({
            "source": "web",
            "url": item.get("url", ""),
            "title": item.get("title", ""),
            "description": item.get("description", ""),  # Contains v2 Search Highlights by default
            "markdown": item.get("markdown", ""),
            "position": item.get("position"),
        })
    for item in data_obj.get("news", []):
        results.append({
            "source": "news",
            "url": item.get("url", ""),
            "title": item.get("title", ""),
            "description": item.get("snippet", ""),
            "date": item.get("date", ""),
            "markdown": item.get("markdown", ""),
            "position": item.get("position"),
        })
```

### 7.4 `/v2/batch/scrape` (Proper Async Polling + `ignoreInvalidURLs: true`)
```python
payload = {
    "urls": valid_urls,
    "formats": formats or ["markdown"],
    "onlyMainContent": only_main_content,
    "removeBase64Images": remove_base64_images,
    "ignoreInvalidURLs": True,
}
if max_age is not None:
    payload["maxAge"] = max_age

submit_resp = self.client.post(f"{self.base_url}/v2/batch/scrape", json=payload, headers=headers)
submit_resp.raise_for_status()
submit_data = submit_resp.json()
job_id = submit_data.get("id")

# Poll GET /v2/batch/scrape/{id} until terminal status, then follow `next` pagination
if job_id:
    status_url = f"{self.base_url}/v2/batch/scrape/{job_id}"
    # Poll with timeout & poll_interval; never fall back to sequential scrape once job_id exists
```

### 7.5 `/v2/team/credit-usage` (camelCase Live Budget Sync)
```python
def get_credit_usage(self) -> Optional[Dict[str, Any]]:
    if not self.is_configured():
        return None
    resp = self.client.get(f"{self.base_url}/v2/team/credit-usage", headers=self._get_headers())
    resp.raise_for_status()
    data = resp.json().get("data", {})
    return {
        "remaining_credits": data.get("remainingCredits"),
        "plan_credits": data.get("planCredits"),
        "billing_period_start": data.get("billingPeriodStart"),
        "billing_period_end": data.get("billingPeriodEnd"),
    }
```

---

## 8. Verification & Deployment Checklist

- [x] **Zero `/v1/` Firecrawl paths remaining:** `grep -rn "api.firecrawl.dev/v1\|/v1/scrape\|/v1/map\|/v1/search\|/v1/batch/scrape\|/v1/crawl" src/` returns 0 matches.
- [x] **Unit & integration tests passing with v2 payloads:** `tests/test_firecrawl_connector.py` (17 tests) + `test_synapse_mesh.py`, `test_taxonomy_and_discovery.py`, `test_budget_tracker.py`, `test_mcp_server.py`, `test_research_intelligence_v2.py`, `test_five_documents_interconnection.py` (45/45 passed).
- [x] **Live connectivity verified:** `python cli.py check-connections` returned `HTTP 200 OK` from `GET /v2/team/credit-usage` and synced live balance (`4390 / 5000 remaining`, `610 / 5000 used`) into `config/budget_burn_state.json`.
- [x] **Live v2 smoke tests passing:**
  - `POST /v2/map` with `search="price caps"` on `firsthomescheme.ie` returned rich `{url, title, description}` objects (automatically finding the updated `/about-the-scheme/property-price-ceilings` URL).
  - `POST /v2/search` returned `data.web` with Search Highlights and zero schema errors.
  - `POST /v2/scrape` with `max_age=0` + zero-cost `git-diff` `changeTracking` on `firsthomescheme.ie/about-the-scheme/property-price-ceilings/` returned HTTP 200, 4,709 chars of clean markdown, and `changeStatus: "new"`.
  - `POST /v2/batch/scrape` async submit + poll passed live in `test_firecrawl_batch_scrape_and_content_hashing` and in mocked pagination tests without double-scraping.
- [x] **Cost safeguards active:** `max_age=0` (and `changeTracking` in `monitor.py`) set for monitoring, `excludeDomains` set on `/v2/search`, Instagram MCP direct-scrape guard enforced, and PDF `maxPages=15` cap applied automatically.
- [ ] **Dashboard & Render deployment (Operator Action):** Enable daily API-key spend limits in the Firecrawl dashboard (`200/day` Hobby or `3,333/day` Standard), commit & push changes, and verify Render redeploys cleanly (`homepilot-intelligence-service`, `homepilot-market-intelligence-mcp`, `homepilot-scheduler-daemon`).
