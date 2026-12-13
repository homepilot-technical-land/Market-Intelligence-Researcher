import os
import re
import math
import time
import hashlib
import logging
from typing import Dict, Any, List, Optional, Tuple
from urllib.parse import urlparse
import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class FirecrawlConnector:
    """Interface to Firecrawl v2 API supporting Scrape, Batch Scrape, Map, Search, Change Tracking, and Account Usage.

    Adheres strictly to Firecrawl v2 contracts (https://docs.firecrawl.dev/migrate-to-v2):
    - Base endpoints: /v2/scrape, /v2/batch/scrape, /v2/map, /v2/search, /v2/team/credit-usage
    - Search-then-scrape two-step pattern with free v2 Search Highlights and server-side domain exclusions
    - Clean markdown extraction, cadence-aware maxAge freshness, and PDF maxPages credit safeguards
    - Strict monthly budget governance (€14 Hobby / 5,000 credits or €91 Standard / 100,000 credits)
    """

    API_VERSION = "v2"
    DEFAULT_PDF_MAX_PAGES = 15

    # Platforms strictly excluded from Firecrawl scraping:
    # - Instagram, TikTok, LinkedIn, X/Twitter are also provider-routed in v2 (2-50 credits/request)
    # - X / Twitter is strictly handled natively by xAI API (Grok)
    STRICT_EXCLUDED_DOMAINS = [
        "instagram.com", "tiktok.com", "twitter.com", "x.com", "t.co",
        "pinterest.com", "linkedin.com"
    ]

    # Video/social noise excluded from general web search (unless explicitly requested via `site:<domain>`)
    SEARCH_NOISE_DOMAINS = [
        "youtube.com", "youtu.be", "m.youtube.com",
        "facebook.com", "m.facebook.com", "fb.watch", "vimeo.com"
    ]

    # Authoritative Irish official & news domains prioritized at the top of web search results
    AUTHORITATIVE_OFFICIAL_DOMAINS = (
        "firsthomescheme.ie", "revenue.ie", "gov.ie", "citizensinformation.ie",
        "centralbank.ie", "ccpc.ie", "cso.ie", "rtb.ie", "housingagency.ie",
        "housing.gov.ie", "oireachtas.ie", "propertypriceregister.ie", "bpfi.ie"
    )
    AUTHORITATIVE_NEWS_DOMAINS = (
        "rte.ie", "irishtimes.com", "independent.ie", "thejournal.ie",
        "irishexaminer.com", "businesspost.ie", "breakingnews.ie", "newstalk.com"
    )

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        budget_tracker: Optional[Any] = None,
        allow_simulation: Optional[bool] = None
    ):
        if api_key is None:
            self.api_key = os.getenv("FIRECRAWL_API_KEY", "")
        else:
            self.api_key = api_key
        raw_base = (base_url or os.getenv("FIRECRAWL_API_URL", "https://api.firecrawl.dev")).rstrip("/")
        # Guard against legacy /v1 or trailing /v2 in FIRECRAWL_API_URL env var
        if raw_base.endswith("/v1") or raw_base.endswith("/v2"):
            raw_base = raw_base[:-3]
        self.base_url = raw_base
        self.budget_tracker = budget_tracker
        self.client = httpx.Client(timeout=45.0)
        if allow_simulation is not None:
            self.allow_simulation = allow_simulation
        else:
            is_production = (
                os.getenv("PYTHON_ENV", "").lower() == "production"
                or os.getenv("ENVIRONMENT", "").lower() == "production"
                or os.getenv("RENDER", "").lower() == "true"
            )
            self.allow_simulation = not is_production

    def is_configured(self) -> bool:
        """Determines if a valid API key is present."""
        return bool(
            self.api_key
            and self.api_key != "your_firecrawl_api_key_here"
            and not self.api_key.startswith("fc-your")
        )

    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

    @staticmethod
    def _is_pdf_url(url: str) -> bool:
        try:
            path = (urlparse(url).path or "").lower()
            return path.endswith(".pdf")
        except Exception:
            return url.lower().split("?")[0].endswith(".pdf")

    @classmethod
    def _build_default_pdf_parsers(cls, max_pages: Optional[int] = None) -> List[Dict[str, Any]]:
        """Builds a budget-safe v2 PDF parser config with pageMarkers enabled (+0 extra credits)."""
        return [{
            "type": "pdf",
            "mode": "auto",
            "maxPages": max_pages or cls.DEFAULT_PDF_MAX_PAGES,
            "pageMarkers": True
        }]

    @staticmethod
    def _estimate_format_surcharge(formats: List[Any]) -> int:
        """Estimates additional per-page credits for LLM-backed v2 formats (+4 credits each)."""
        surcharge = 0
        for fmt in formats:
            if isinstance(fmt, dict):
                f_type = fmt.get("type", "")
                if f_type in ("json", "question", "query", "highlights", "audio", "video"):
                    surcharge += 4
                elif f_type == "changeTracking" and "json" in (fmt.get("modes") or []):
                    surcharge += 4
            elif isinstance(fmt, str) and fmt in ("json", "audio", "video"):
                surcharge += 4
        return surcharge

    # =========================================================================
    # 1. Scrape Endpoint (/v2/scrape) with Freshness, Parsers & Change Tracking
    # =========================================================================
    def scrape_url(
        self,
        url: str,
        formats: Optional[List[Any]] = None,
        only_main_content: bool = True,
        remove_base64_images: bool = True,
        exclude_tags: Optional[List[str]] = None,
        include_tags: Optional[List[str]] = None,
        wait_for: Optional[int] = None,
        actions: Optional[List[Dict[str, Any]]] = None,
        mobile: bool = False,
        skip_tls_verification: bool = False,
        timeout: Optional[int] = None,
        max_age: Optional[int] = None,
        parsers: Optional[List[Any]] = None,
        location: Optional[Dict[str, Any]] = None,
        change_tracking: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Scrapes clean markdown and metadata via Firecrawl /v2/scrape.

        Notes on v2 behavior:
        - Default maxAge on Firecrawl v2 is 2 days (172800000 ms). Pass max_age=0 for
          live change-monitoring runs so cached copies do not mask updates.
        - Passing change_tracking (e.g. {"modes": ["git-diff"], "tag": "daily"}) adds
          zero extra credits for basic/git-diff modes and automatically bypasses cache.
        - PDF URLs automatically receive a maxPages cap unless parsers is explicitly passed.
        """
        effective_formats: List[Any] = list(formats) if formats is not None else ["markdown"]
        if change_tracking is not None:
            if "markdown" not in effective_formats:
                effective_formats.insert(0, "markdown")
            ct_obj = {"type": "changeTracking", **change_tracking}
            effective_formats.append(ct_obj)

        estimated_credits = 1 + self._estimate_format_surcharge(effective_formats)

        # Enforce budget governance before consuming credits
        if self.budget_tracker:
            allowed, msg = self.budget_tracker.can_consume_firecrawl(credits=estimated_credits)
            if not allowed:
                logger.error(f"Firecrawl scrape blocked by budget governor: {msg}")
                return {
                    "url": url,
                    "title": "Blocked by Budget Governor",
                    "markdown": "",
                    "status": 429,
                    "success": False,
                    "error": msg
                }

        # Reddit blocks direct scraping and Firecrawl standard API rejects reddit.com
        if "reddit.com" in url.lower():
            logger.warning(f"Reddit scrape blocked: Firecrawl does not support scraping reddit.com: {url}")
            return {
                "url": url,
                "title": "Reddit Direct Scrape Blocked",
                "description": "",
                "markdown": "",
                "metadata": {"statusCode": 403, "error": "Reddit blocks direct automated scraping. Firecrawl does not support scraping reddit.com."},
                "status": 403,
                "success": False,
                "error": "Reddit enforces strict anti-bot policies and Firecrawl standard API does not support scraping reddit.com directly. Use search_web_sources for public search snippets or provide the thread content directly."
            }

        if self.is_configured():
            try:
                headers = self._get_headers()
                payload: Dict[str, Any] = {
                    "url": url,
                    "formats": effective_formats,
                    "onlyMainContent": only_main_content,
                    "removeBase64Images": remove_base64_images
                }

                # Exclude noisy banners, cookie dialogs, and navigation by default
                default_exclusions = [
                    "nav", "footer", ".cookie-notice", ".cookie-banner",
                    "#onetrust-consent-sdk", ".cc-banner", ".modal-backdrop"
                ]
                payload["excludeTags"] = exclude_tags if exclude_tags is not None else default_exclusions

                if include_tags:
                    payload["includeTags"] = include_tags
                if wait_for is not None:
                    payload["waitFor"] = wait_for
                if actions:
                    payload["actions"] = actions
                if mobile:
                    payload["mobile"] = mobile
                if skip_tls_verification:
                    payload["skipTlsVerification"] = skip_tls_verification
                if timeout:
                    payload["timeout"] = timeout
                if max_age is not None:
                    payload["maxAge"] = max_age
                if location:
                    payload["location"] = location

                # Protect monthly quota from unbounded multi-page PDF parsing (1 credit/PDF page)
                if parsers is not None:
                    payload["parsers"] = parsers
                elif self._is_pdf_url(url):
                    payload["parsers"] = self._build_default_pdf_parsers()

                response = self.client.post(f"{self.base_url}/v2/scrape", json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()

                page_data = data.get("data", {})
                metadata = page_data.get("metadata", {})
                markdown_content = page_data.get("markdown", "")

                # Calculate billed credits accurately (PDFs charge 1 credit/page; provider URLs report creditsCost)
                provider_cost = (metadata.get("provider") or {}).get("creditsCost")
                num_pages = metadata.get("numPages")
                if isinstance(provider_cost, (int, float)) and provider_cost > 0:
                    credits_used = int(provider_cost) + self._estimate_format_surcharge(effective_formats)
                elif isinstance(num_pages, int) and num_pages > 1:
                    credits_used = num_pages + self._estimate_format_surcharge(effective_formats)
                else:
                    credits_used = estimated_credits

                if self.budget_tracker:
                    self.budget_tracker.record_firecrawl_consumption(
                        credits=credits_used, endpoint="scrape", source_id=url
                    )

                result: Dict[str, Any] = {
                    "url": url,
                    "title": metadata.get("title", ""),
                    "description": metadata.get("description", ""),
                    "markdown": markdown_content,
                    "metadata": metadata,
                    "status": metadata.get("statusCode", 200),
                    "success": data.get("success", True),
                    "cache_state": metadata.get("cacheState"),
                    "credits_used": credits_used
                }
                if "summary" in page_data:
                    result["summary"] = page_data["summary"]
                if "links" in page_data:
                    result["links"] = page_data["links"]
                if "json" in page_data:
                    result["json"] = page_data["json"]
                if "changeTracking" in page_data:
                    result["change_tracking"] = page_data["changeTracking"]
                return result
            except Exception as e:
                err_msg = str(e)
                status_code = 502
                if hasattr(e, "response") and e.response is not None:
                    status_code = e.response.status_code
                    try:
                        err_json = e.response.json()
                        err_msg = err_json.get("error", err_msg)
                    except Exception:
                        pass
                logger.error(f"Firecrawl v2 Scrape failed for {url} ({status_code}): {err_msg}")
                return {
                    "url": url,
                    "title": f"Failed to Scrape: {url}",
                    "description": "",
                    "markdown": "",
                    "metadata": {"statusCode": status_code, "error": err_msg},
                    "status": status_code,
                    "success": False,
                    "error": err_msg
                }

        if not self.allow_simulation:
            err_msg = (
                "FIRECRAWL_API_KEY is not configured. Fail-closed mode is active in production "
                "so simulated markdown is never persisted."
            )
            logger.error(f"Firecrawl v2 Scrape aborted for {url}: {err_msg}")
            return {
                "url": url,
                "title": f"Unconfigured Firecrawl: {url}",
                "description": "",
                "markdown": "",
                "metadata": {"statusCode": 503, "error": err_msg},
                "status": 503,
                "success": False,
                "error": err_msg
            }

        # Fallback simulation for offline testing / development
        logger.info(f"Simulating Firecrawl v2 scrape for URL: {url}")
        slug = url.rstrip("/").split("/")[-1].replace("-", " ").title()
        simulated_title = f"Guidance on {slug if slug else 'Irish Housing Market'}"
        simulated_markdown = f"""# {simulated_title}
Official guidance regarding Irish housing, first-time buyer eligibility, and mortgage financial readiness.

## Overview
Recent market updates indicate revisions to scheme criteria and borrowing calculations.
- Maximum Help to Buy further enhanced relief claim is up to €35,000 (from 7 Oct 2026).
- First Home Scheme price caps updated across key commuter counties (Dublin, Kildare, Meath, Wicklow).
- Average starter home transaction price increased by 4.2% year-on-year.
- Central Bank mortgage lending rules allow 4x income for first-time buyers with a 10% minimum deposit.

## Statutory Compliance & Eligibility
Borrowers must submit tax clearance and certified mortgage approval in principle.
For full details contact the relevant authority."""

        return {
            "url": url,
            "title": simulated_title,
            "description": "Simulated extraction of official Irish housing scheme guidelines.",
            "markdown": simulated_markdown,
            "metadata": {"statusCode": 200, "sourceURL": url},
            "status": 200,
            "success": True
        }

    # =========================================================================
    # 1b. Batch Scrape Endpoint (/v2/batch/scrape) & Content Hashing
    # =========================================================================
    @staticmethod
    def compute_content_hash(text: str) -> str:
        """Computes deterministic SHA-256 hash of cleaned text content."""
        if not text:
            return ""
        clean_text = " ".join(text.split()).strip()
        return hashlib.sha256(clean_text.encode("utf-8")).hexdigest()

    @staticmethod
    def is_content_unchanged(new_markdown: str, previous_hash: Optional[str]) -> bool:
        """Checks if newly scraped markdown matches existing content hash."""
        if not previous_hash or not new_markdown:
            return False
        return FirecrawlConnector.compute_content_hash(new_markdown) == previous_hash

    def _normalize_batch_items(self, raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results = []
        for item in raw_items:
            metadata = item.get("metadata", {}) or {}
            md = item.get("markdown", "")
            resolved_url = (
                item.get("url")
                or metadata.get("sourceURL")
                or metadata.get("url")
                or ""
            )
            results.append({
                "url": resolved_url,
                "title": metadata.get("title", ""),
                "markdown": md,
                "content_hash": self.compute_content_hash(md),
                "metadata": metadata,
                "status": metadata.get("statusCode", 200),
                "success": True
            })
        return results

    def batch_scrape_urls(
        self,
        urls: List[str],
        formats: Optional[List[Any]] = None,
        only_main_content: bool = True,
        remove_base64_images: bool = True,
        max_age: Optional[int] = None,
        ignore_invalid_urls: bool = True,
        parsers: Optional[List[Any]] = None,
        max_concurrency: Optional[int] = None,
        poll_interval: float = 2.0,
        poll_timeout: float = 120.0
    ) -> List[Dict[str, Any]]:
        """Asynchronously batches multiple URLs via Firecrawl /v2/batch/scrape and polls to completion.

        v2 safeguards:
        - Passes ignoreInvalidURLs=True so one bad URL does not reject the whole batch with HTTP 400.
        - Polls GET /v2/batch/scrape/{id} and follows `next` pagination until terminal status.
        - Never falls back to sequential scrape_url() once a remote batch job ID has been created
          (preventing double credit consumption).
        """
        valid_urls = [u for u in urls if self.is_permitted_url(u)]
        if not valid_urls:
            return []

        if self.budget_tracker:
            allowed, msg = self.budget_tracker.can_consume_firecrawl(credits=len(valid_urls))
            if not allowed:
                logger.error(f"Firecrawl batch scrape blocked by budget governor: {msg}")
                return [{"url": u, "error": msg, "success": False} for u in valid_urls]

        if self.is_configured():
            job_id: Optional[str] = None
            try:
                headers = self._get_headers()
                payload: Dict[str, Any] = {
                    "urls": valid_urls,
                    "formats": formats or ["markdown"],
                    "onlyMainContent": only_main_content,
                    "removeBase64Images": remove_base64_images,
                    "ignoreInvalidURLs": ignore_invalid_urls
                }
                if max_age is not None:
                    payload["maxAge"] = max_age
                if max_concurrency is not None:
                    payload["maxConcurrency"] = max_concurrency
                if parsers is not None:
                    payload["parsers"] = parsers
                elif any(self._is_pdf_url(u) for u in valid_urls):
                    payload["parsers"] = self._build_default_pdf_parsers()

                response = self.client.post(f"{self.base_url}/v2/batch/scrape", json=payload, headers=headers)
                response.raise_for_status()
                batch_data = response.json()

                # Direct data payload (e.g. synchronous mock)
                if "data" in batch_data and isinstance(batch_data["data"], list):
                    results = self._normalize_batch_items(batch_data["data"])
                    credits_used = int(batch_data.get("creditsUsed") or len(results))
                    if self.budget_tracker and credits_used > 0:
                        self.budget_tracker.record_firecrawl_consumption(
                            credits=credits_used, endpoint="batch_scrape", source_id="batch"
                        )
                    return results

                # Standard Firecrawl v2 async batch job: poll GET /v2/batch/scrape/{id}
                job_id = batch_data.get("id")
                if job_id:
                    status_url = batch_data.get("url") or f"{self.base_url}/v2/batch/scrape/{job_id}"
                    deadline = time.monotonic() + poll_timeout
                    status_payload: Dict[str, Any] = {}

                    while True:
                        poll_resp = self.client.get(status_url, headers=headers)
                        poll_resp.raise_for_status()
                        status_payload = poll_resp.json()
                        job_status = status_payload.get("status", "")
                        if job_status in ("completed", "failed", "cancelled"):
                            break
                        if time.monotonic() >= deadline:
                            logger.warning(f"Firecrawl v2 batch scrape {job_id} timed out after {poll_timeout}s.")
                            break
                        time.sleep(poll_interval)

                    raw_items: List[Dict[str, Any]] = list(status_payload.get("data") or [])
                    next_url = status_payload.get("next")
                    # Follow `next` pagination only while a page returns new documents
                    while next_url and raw_items:
                        page_resp = self.client.get(next_url, headers=headers)
                        page_resp.raise_for_status()
                        page_payload = page_resp.json()
                        page_items = page_payload.get("data") or []
                        if not page_items:
                            break
                        raw_items.extend(page_items)
                        next_url = page_payload.get("next")

                    results = self._normalize_batch_items(raw_items)
                    credits_used = int(status_payload.get("creditsUsed") or len(results))
                    if self.budget_tracker and credits_used > 0:
                        self.budget_tracker.record_firecrawl_consumption(
                            credits=credits_used, endpoint="batch_scrape", source_id=f"batch:{job_id}"
                        )
                    return results
            except Exception as e:
                if job_id:
                    # Do NOT fall back to sequential scrape_url() once Firecrawl accepted the job
                    logger.error(f"Firecrawl v2 batch scrape job {job_id} polling failed: {e}")
                    return [{"url": u, "error": str(e), "success": False} for u in valid_urls]
                logger.warning(f"Firecrawl v2 batch scrape submission failed: {e}. Falling back to sequential scrape.")

        # Sequential/simulated fallback for offline testing or pre-submission errors
        results = []
        for u in valid_urls:
            res = self.scrape_url(
                url=u,
                formats=formats,
                only_main_content=only_main_content,
                remove_base64_images=remove_base64_images,
                max_age=max_age,
                parsers=parsers
            )
            res["content_hash"] = self.compute_content_hash(res.get("markdown", ""))
            results.append(res)
        return results

    # =========================================================================
    # 2. Map Endpoint (/v2/map) — Rich Objects + Relevance Search
    # =========================================================================
    def map_urls_rich(
        self,
        url: str,
        limit: int = 100,
        search: Optional[str] = None,
        sitemap: str = "include",
        ignore_cache: bool = False
    ) -> List[Dict[str, str]]:
        """Maps a target domain using Firecrawl /v2/map, returning rich {url, title, description} objects.

        Costs 1 credit per call regardless of `limit`. Supports v2 relevance-ordered `search`.
        """
        if self.is_configured():
            if self.budget_tracker:
                allowed, msg = self.budget_tracker.can_consume_firecrawl(credits=1)
                if not allowed:
                    logger.error(f"Firecrawl map blocked by budget governor: {msg}")
                    return []

            try:
                parsed = urlparse(url)
                origin_url = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else url

                headers = self._get_headers()
                payload: Dict[str, Any] = {
                    "url": origin_url,
                    "limit": limit,
                    "sitemap": sitemap,
                    "ignoreQueryParameters": True
                }
                if search:
                    payload["search"] = search
                if ignore_cache:
                    payload["ignoreCache"] = True

                response = self.client.post(f"{self.base_url}/v2/map", json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                raw_links = data.get("links", [])

                if self.budget_tracker:
                    self.budget_tracker.record_firecrawl_consumption(
                        credits=1, endpoint="map", source_id=origin_url
                    )

                normalized: List[Dict[str, str]] = []
                for item in raw_links:
                    if isinstance(item, dict) and item.get("url"):
                        normalized.append({
                            "url": item["url"],
                            "title": item.get("title", "") or "",
                            "description": item.get("description", "") or ""
                        })
                    elif isinstance(item, str) and item:
                        normalized.append({"url": item, "title": "", "description": ""})

                if normalized:
                    return normalized
                if not self.allow_simulation:
                    return []
            except Exception as e:
                if not self.allow_simulation:
                    logger.error(f"Firecrawl v2 Map failed for {url}: {e}. Fail-closed mode active (no simulation fallback).")
                    return []
                logger.error(f"Firecrawl v2 Map failed for {url}: {e}. Falling back to simulation.")

        if not self.allow_simulation:
            logger.error(f"Firecrawl v2 Map aborted for {url}: FIRECRAWL_API_KEY is not configured in production.")
            return []

        # Fallback simulation
        logger.info(f"Simulating Firecrawl v2 map for domain: {url}")
        base = url.rstrip("/")
        return [
            {"url": f"{base}/", "title": "Homepage", "description": "Root portal page"},
            {"url": f"{base}/buying-a-home/guides", "title": "Buying a Home Guides", "description": "Official homebuyer guidance"},
            {"url": f"{base}/buying-a-home/mortgages", "title": "Mortgages & Borrowing", "description": "Mortgage rules and rates"},
            {"url": f"{base}/consumer-credit/financial-difficulty", "title": "Financial Difficulty Support", "description": "Consumer credit guidance"},
            {"url": f"{base}/careers/vacancies", "title": "Careers", "description": "Job vacancies"},
            {"url": f"{base}/privacy-policy", "title": "Privacy Policy", "description": "Privacy notice"},
            {"url": f"{base}/cookie-notice", "title": "Cookie Notice", "description": "Cookie policy"}
        ]

    def map_urls(
        self,
        url: str,
        limit: int = 100,
        search: Optional[str] = None,
        sitemap: str = "include"
    ) -> List[str]:
        """Maps a target domain using Firecrawl /v2/map and returns normalized URL strings."""
        return [item["url"] for item in self.map_urls_rich(url=url, limit=limit, search=search, sitemap=sitemap)]

    # =========================================================================
    # 3. Search Endpoint (/v2/search) — Highlights, Sources, TBS & Domain Filters
    # =========================================================================
    def _default_search_exclusions(self, query: str) -> List[str]:
        """Returns excluded social/video domains while allowing explicit `site:<domain>` queries when requested."""
        q_lower = query.lower()
        combined = list(self.STRICT_EXCLUDED_DOMAINS) + list(self.SEARCH_NOISE_DOMAINS)
        return [d for d in combined if f"site:{d}" not in q_lower]

    @classmethod
    def _authority_rank(cls, url: str) -> int:
        """Ranks authoritative official Irish portals (0), Irish news/council `.ie` sites (1-2),
        general web pages (3), and video/social noise (9)."""
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not host:
            return 8
        for d in cls.STRICT_EXCLUDED_DOMAINS + cls.SEARCH_NOISE_DOMAINS:
            if host == d or host.endswith(f".{d}"):
                return 9
        for d in cls.AUTHORITATIVE_OFFICIAL_DOMAINS:
            if host == d or host.endswith(f".{d}"):
                return 0
        if host.endswith(".gov.ie"):
            return 0
        for d in cls.AUTHORITATIVE_NEWS_DOMAINS:
            if host == d or host.endswith(f".{d}"):
                return 1
        if host.endswith(".ie"):
            return 2
        return 3

    def search(
        self,
        query: str,
        limit: int = 5,
        lang: str = "en",
        country: Optional[str] = None,
        location: Optional[str] = None,
        sources: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
        tbs: Optional[str] = None,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        ignore_invalid_urls: bool = True,
        highlights: bool = True,
        scrape_options: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """Queries the web via Firecrawl /v2/search.

        v2 upgrades:
        - Reads grouped `data.web` and `data.news` results (with free Search Highlights by default).
        - Drops removed v1 `lang` parameter; uses `country` (default "IE") and `location` ("Ireland").
        - Applies server-side `excludeDomains` to avoid provider-routed social URLs unless overridden.
        - Tracks search credits (2 credits per 10 results, rounded up).
        """
        _ = lang  # Retained in signature for backward compatibility; not accepted by v2 /search
        effective_sources = sources or ["web"]
        estimated_results = max(1, limit * len(effective_sources))
        search_credits = 2 * math.ceil(estimated_results / 10)

        if self.is_configured():
            if self.budget_tracker:
                allowed, msg = self.budget_tracker.can_consume_firecrawl(credits=search_credits)
                if not allowed:
                    logger.error(f"Firecrawl search blocked by budget governor: {msg}")
                    return []

            try:
                headers = self._get_headers()
                effective_country = country or "IE"
                payload: Dict[str, Any] = {
                    "query": query,
                    "limit": limit,
                    "sources": effective_sources,
                    "country": effective_country,
                    "ignoreInvalidURLs": ignore_invalid_urls
                }
                if location is not None:
                    payload["location"] = location
                elif effective_country == "IE":
                    payload["location"] = "Ireland"

                if not highlights:
                    payload["highlights"] = False
                if categories:
                    payload["categories"] = categories
                if tbs:
                    payload["tbs"] = tbs

                # includeDomains and excludeDomains are mutually exclusive in Firecrawl v2
                if include_domains:
                    payload["includeDomains"] = include_domains
                elif exclude_domains is not None:
                    if exclude_domains:
                        payload["excludeDomains"] = exclude_domains
                else:
                    auto_exclusions = self._default_search_exclusions(query)
                    if auto_exclusions:
                        payload["excludeDomains"] = auto_exclusions

                if scrape_options:
                    payload["scrapeOptions"] = scrape_options

                response = self.client.post(f"{self.base_url}/v2/search", json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()

                if self.budget_tracker:
                    self.budget_tracker.record_firecrawl_consumption(
                        credits=search_credits, endpoint="search", source_id=query[:80]
                    )

                raw_data = data.get("data", {})
                results: List[Dict[str, Any]] = []

                if isinstance(raw_data, dict):
                    for item in raw_data.get("web", []) or []:
                        results.append({
                            "source": "web",
                            "url": item.get("url", ""),
                            "title": item.get("title", ""),
                            "description": item.get("description", ""),
                            "markdown": item.get("markdown", ""),
                            "position": item.get("position")
                        })
                    for item in raw_data.get("news", []) or []:
                        results.append({
                            "source": "news",
                            "url": item.get("url", ""),
                            "title": item.get("title", ""),
                            "description": item.get("snippet", item.get("description", "")),
                            "date": item.get("date", ""),
                            "markdown": item.get("markdown", ""),
                            "position": item.get("position")
                        })
                elif isinstance(raw_data, list):
                    # Defensive handling for legacy/mocked list payloads
                    for item in raw_data:
                        results.append({
                            "source": "web",
                            "url": item.get("url", ""),
                            "title": item.get("title", ""),
                            "description": item.get("description", ""),
                            "markdown": item.get("markdown", "")
                        })

                # Filter out any leaked social/video noise domains (unless explicitly queried via site:)
                # and prioritize official Irish government/statutory & Irish news pages first.
                active_exclusions = payload.get("excludeDomains", [])
                if active_exclusions:
                    filtered_results = []
                    for item in results:
                        host = (urlparse(item.get("url", "")).hostname or "").lower().removeprefix("www.")
                        if any(host == ex or host.endswith(f".{ex}") for ex in active_exclusions):
                            continue
                        filtered_results.append(item)
                    if filtered_results:
                        results = filtered_results

                results.sort(key=lambda item: (self._authority_rank(item.get("url", "")), item.get("position") or 999))
                return results[:limit]
            except Exception as e:
                if not self.allow_simulation:
                    logger.error(f"Firecrawl v2 Search failed for query '{query}': {e}. Fail-closed mode active (no simulation fallback).")
                    return []
                logger.error(f"Firecrawl v2 Search failed for query '{query}': {e}. Falling back to simulation.")

        if not self.allow_simulation:
            logger.error(f"Firecrawl v2 Search aborted for query '{query}': FIRECRAWL_API_KEY is not configured in production.")
            return []

        # Fallback simulation for offline testing
        logger.info(f"Simulating Firecrawl v2 search for query: '{query}'")
        return [
            {
                "source": "web",
                "url": "https://www.revenue.ie/en/property/help-to-buy-incentive/index.aspx",
                "title": "Help to Buy (HTB) Scheme - Revenue Irish Tax & Customs",
                "description": "Tax relief scheme for first-time buyers purchasing or building a new home.",
                "markdown": ""
            },
            {
                "source": "web",
                "url": "https://www.firsthomescheme.ie/about/price-caps/",
                "title": "First Home Scheme Price Ceilings by County",
                "description": "Price caps and equity thresholds for local authority boundaries across Ireland.",
                "markdown": ""
            },
            {
                "source": "web",
                "url": "https://www.ccpc.ie/consumers/money/buying-a-home/",
                "title": "CCPC Guide to Buying a Home & Applying for a Mortgage",
                "description": "Independent step-by-step guidance on costs, fees, and mortgage eligibility.",
                "markdown": ""
            }
        ]

    # =========================================================================
    # 4. Account & Observability Endpoints (/v2/team/credit-usage, /queue-status)
    # =========================================================================
    def get_credit_usage(self) -> Optional[Dict[str, Any]]:
        """Fetches live Firecrawl v2 team credit usage (camelCase response fields)."""
        if not self.is_configured():
            return None
        try:
            response = self.client.get(f"{self.base_url}/v2/team/credit-usage", headers=self._get_headers())
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data", {}) or {}
            return {
                "success": payload.get("success", True),
                "remaining_credits": data.get("remainingCredits"),
                "plan_credits": data.get("planCredits"),
                "billing_period_start": data.get("billingPeriodStart"),
                "billing_period_end": data.get("billingPeriodEnd")
            }
        except Exception as e:
            logger.error(f"Firecrawl v2 credit-usage check failed: {e}")
            return {"success": False, "error": str(e)}

    def get_queue_status(self) -> Optional[Dict[str, Any]]:
        """Fetches live Firecrawl v2 concurrent browser queue availability."""
        if not self.is_configured():
            return None
        try:
            response = self.client.get(f"{self.base_url}/v2/team/queue-status", headers=self._get_headers())
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Firecrawl v2 queue-status check failed: {e}")
            return {"success": False, "error": str(e)}

    # =========================================================================
    # 5. Domain & Target Scoping Policy
    # =========================================================================
    def is_permitted_url(self, url: str, title: str = "", description: str = "") -> bool:
        """Enforces domain routing policy and SSRF (Server-Side Request Forgery) protection:
        1. Validates scheme and blocks localhost, loopback, cloud metadata, and RFC 1918 private IPs.
        2. Strictly excludes Instagram, TikTok, LinkedIn, Pinterest, and X/Twitter (X is handled natively by xAI API).
        3. Allows Irish housing & institutional links (registered seed sources + related Irish pages).
        4. Allows Facebook ONLY for public communities, groups, and discussion hubs relating to HomePilot / Irish FTB.
        """
        if not url:
            return False

        try:
            import ipaddress
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https"):
                return False

            hostname = (parsed.hostname or "").lower()
            if not hostname:
                return False

            # SSRF Protection: Block localhost, loopbacks, and cloud metadata IPs
            blocked_hosts = {
                "localhost", "127.0.0.1", "0.0.0.0", "::1",
                "169.254.169.254", "metadata.google.internal", "instance-data"
            }
            if hostname in blocked_hosts or hostname.endswith(".internal") or hostname.endswith(".local"):
                logger.warning(f"SSRF attempt blocked for host '{hostname}': {url}")
                return False

            # Block private RFC 1918 / loopback / link-local IP addresses
            try:
                ip = ipaddress.ip_address(hostname)
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    logger.warning(f"SSRF private IP blocked for '{hostname}': {url}")
                    return False
            except ValueError:
                pass  # Hostname is a standard domain name, not a raw IP
        except Exception as e:
            logger.warning(f"URL parsing failed for {url}: {e}")
            return False

        low_url = url.lower()

        # Rule 1: Exclude Instagram, TikTok, X/Twitter, LinkedIn, and Pinterest
        if any(domain in low_url for domain in self.STRICT_EXCLUDED_DOMAINS):
            return False

        # Rule 2: Facebook Policy - Allowed ONLY for HomePilot / Irish housing communities & groups
        if "facebook.com" in low_url:
            text = f"{low_url} {title.lower()} {description.lower()}"
            is_group_or_community = "/groups/" in low_url or "/community/" in low_url
            has_ftb_context = any(kw in text for kw in [
                "first time buyer", "ftb", "homebuyers", "mortgage",
                "housing", "property", "homepilot", "new homes ireland",
                "irish property", "dublin housing", "first home scheme"
            ])
            return is_group_or_community or has_ftb_context

        # Rule 3: Allow all institutional Irish housing links and related web sources
        return True

    # =========================================================================
    # 6. Search-then-Scrape Two-Step Pattern
    # =========================================================================
    def search_then_scrape(
        self,
        query: str,
        search_limit: int = 10,
        scrape_limit: int = 3,
        keyword_filters: Optional[List[str]] = None,
        actions: Optional[List[Dict[str, Any]]] = None,
        sources: Optional[List[str]] = None,
        tbs: Optional[str] = None,
        max_age: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Implements the documented Search-Then-Scrape Two-Step Pattern on Firecrawl v2.

        Step 1: Executes lightweight /v2/search to collect candidate URLs and free Search Highlights.
        Step 2: Applies heuristic relevancy & domain policy filtering (allowing Facebook communities,
                excluding Instagram/TikTok/X/LinkedIn, and focusing on Irish housing links).
        Step 3: Dispatches selective full markdown scraping ONLY to the top relevant URLs.
        """
        logger.info(f"Executing v2 search-then-scrape for query: '{query}' (Search Limit: {search_limit}, Scrape Limit: {scrape_limit})")

        # Step 1: Lightweight Candidate Search (with v2 free Search Highlights)
        candidates = self.search(query=query, limit=search_limit, sources=sources, tbs=tbs)
        if not candidates:
            return []

        # Step 2: Relevance and domain filtering
        filtered_candidates = []
        filter_terms = [k.lower() for k in (keyword_filters or ["housing", "mortgage", "home", "buyer", "scheme", "rate", "property", "price"])]

        for item in candidates:
            item_url = item.get("url", "")
            item_title = item.get("title", "")
            item_desc = item.get("description", "")

            if not self.is_permitted_url(url=item_url, title=item_title, description=item_desc):
                continue

            text = f"{item_title} {item_desc} {item_url}".lower()
            relevance_match = any(term in text for term in filter_terms)
            if relevance_match or not keyword_filters:
                filtered_candidates.append(item)

        selected_candidates = filtered_candidates[:scrape_limit]

        # Step 3: Deep extraction
        scraped_results = []
        for candidate in selected_candidates:
            target_url = candidate["url"]
            scrape_res = self.scrape_url(
                url=target_url,
                formats=["markdown"],
                only_main_content=True,
                remove_base64_images=True,
                actions=actions,
                max_age=max_age
            )
            scraped_results.append({
                "url": target_url,
                "title": scrape_res.get("title") or candidate.get("title"),
                "description": candidate.get("description", ""),
                "markdown": scrape_res.get("markdown", ""),
                "status": scrape_res.get("status", 200)
            })

        return scraped_results

    def search_facebook_communities(
        self,
        query: str = "Irish First Time Buyers",
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Dedicated search for Facebook communities and public discussion groups relating to HomePilot / Irish FTB."""
        search_query = f"site:facebook.com/groups/ {query}"
        logger.info(f"Searching Facebook communities via Firecrawl v2: '{search_query}'")
        return self.search_then_scrape(
            query=search_query,
            search_limit=limit * 2,
            scrape_limit=limit,
            keyword_filters=["buyer", "home", "property", "mortgage", "group", "community"]
        )

    # =========================================================================
    # 7. Interactive Actions Helpers (v2 OpenAPI compliant)
    # =========================================================================
    @staticmethod
    def build_wait_action(milliseconds: int = 1500) -> Dict[str, Any]:
        """Creates a v2 wait action for dynamic client hydration."""
        return {"type": "wait", "milliseconds": milliseconds}

    @staticmethod
    def build_click_action(selector: str, all_matches: bool = False) -> Dict[str, Any]:
        """Creates a v2 click action (e.g. cookie consent banner dismissal)."""
        action: Dict[str, Any] = {"type": "click", "selector": selector}
        if all_matches:
            action["all"] = True
        return action

    @staticmethod
    def build_scroll_action(direction: str = "down", selector: Optional[str] = None) -> Dict[str, Any]:
        """Creates a v2 page or element scroll action (OpenAPI: direction + optional selector)."""
        action: Dict[str, Any] = {"type": "scroll", "direction": direction}
        if selector:
            action["selector"] = selector
        return action

    @staticmethod
    def build_write_action(text: str) -> Dict[str, Any]:
        """Creates a v2 text write action into the currently focused element (pair with a preceding click)."""
        return {"type": "write", "text": text}

    @staticmethod
    def build_click_and_write_actions(selector: str, text: str) -> List[Dict[str, Any]]:
        """Convenience helper returning the v2 click-to-focus + write action pair."""
        return [
            {"type": "click", "selector": selector},
            {"type": "write", "text": text}
        ]

    # =========================================================================
    # 8. Outbound Citation & Entity Extraction (For Synapse Mesh Feedback)
    # =========================================================================
    @staticmethod
    def extract_outbound_entities(markdown: str, source_url: str = "") -> List[Dict[str, Any]]:
        """Parses scraped markdown content to discover outbound statutory citations,
        Irish government/municipal hyperlinks, PDF assets, and housing scheme entities.

        Feeds directly into the MongoDB discovered_entities collection for Exa AI lateral expansion.
        """
        if not markdown:
            return []

        entities: List[Dict[str, Any]] = []
        seen = set()

        # 1. Statutory Circulars & Instruments (e.g. Circular Housing 14/2024, S.I. No. 412 of 2023)
        circular_patterns = [
            r"(?:Circular\s+(?:Housing\s+)?\d+/\d{4})",
            r"(?:S\.?I\.?\s+(?:No\.?\s+)?\d+(?:\s+of\s+|\/)\d{4})",
            r"(?:Section\s+\d+[A-Za-z]?\s+of\s+the\s+[A-Z][A-Za-z\s]+Act(?:\s+\d{4})?)",
            r"(?:Part\s+V\s+of\s+the\s+Planning\s+and\s+Development\s+Act)"
        ]
        for pattern in circular_patterns:
            for match in re.finditer(pattern, markdown, re.IGNORECASE):
                val = match.group(0).strip()
                if val.lower() not in seen:
                    seen.add(val.lower())
                    entities.append({
                        "type": "statutory_citation",
                        "entity": val,
                        "source_url": source_url,
                        "suggested_action": "EXA_STATUTORY_HUNT"
                    })

        # 2. Outbound Hyperlinks (especially Irish institutional domains and PDF assets)
        link_pattern = r"\[([^\]]+)\]\((https?://[^\)\s]+)\)"
        target_domains = [
            "gov.ie", "housing.gov.ie", "irishstatutebook.ie", "revenue.ie",
            "centralbank.ie", "pleanala.ie", "courts.ie", "ccpc.ie", "citizensinformation.ie"
        ]
        for match in re.finditer(link_pattern, markdown):
            anchor_text = match.group(1).strip()
            href = match.group(2).strip()

            from src.connectors.ireland_authorities import is_local_authority_url
            is_target_domain = any(domain in href.lower() for domain in target_domains) or href.lower().endswith(".pdf")
            is_council = is_local_authority_url(href)

            if (is_target_domain or is_council) and href not in seen and href != source_url:
                seen.add(href)
                entities.append({
                    "type": "outbound_link",
                    "entity": href,
                    "title": anchor_text,
                    "source_url": source_url,
                    "is_pdf": href.lower().endswith(".pdf"),
                    "suggested_action": "EXA_SIMILARITY_EXPANSION" if is_council else "FIRECRAWL_DEEP_SCRAPE"
                })

        # 3. An Bord Pleanála / Planning Codes (e.g. ABP-314562-22)
        abp_pattern = r"(?:ABP-\d{6}-\d{2}|PL\d{2}\.\d{6})"
        for match in re.finditer(abp_pattern, markdown, re.IGNORECASE):
            code = match.group(0).upper().strip()
            if code not in seen:
                seen.add(code)
                entities.append({
                    "type": "planning_code",
                    "entity": code,
                    "source_url": source_url,
                    "suggested_action": "EXA_PLANNING_HUNT"
                })

        return entities
