import os
import json
import hashlib
import logging
from typing import Dict, Any, List, Optional
import httpx
from dotenv import load_dotenv

from src.security.ssrf_protector import SSRFProtector
from src.security.pii_scrubber import PIIScrubber

load_dotenv()

logger = logging.getLogger(__name__)


class ExaConnector:
    """Interface to Exa AI API (https://api.exa.ai) supporting Neural Search,
    Find Similar (Lateral Discovery), and Server-Side Highlights Extraction.

    Wired end-to-end with:
    - MongoDB `exa_cache` (via repository or cache_client) preventing redundant spend.
    - BudgetGovernanceTracker (`can_consume_exa` / `record_exa_consumption`) enforcing €50/mo (~$54 USD).
    - SSRFProtector defense on URL inputs (`find_similar`, `get_contents`).
    - PIIScrubber zero-trust redaction on returned snippets & highlights.
    - Deterministic offline simulation fallback when unconfigured.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        cache_client: Optional[Any] = None,
        budget_tracker: Optional[Any] = None,
        repository: Optional[Any] = None,
        allow_simulation: Optional[bool] = None
    ):
        if api_key is None:
            self.api_key = os.getenv("EXA_API_KEY", "")
        else:
            self.api_key = api_key

        self.base_url = (base_url or os.getenv("EXA_API_URL", "https://api.exa.ai")).rstrip("/")
        self.cache_client = cache_client or repository
        self.budget_tracker = budget_tracker
        self._memory_cache: Dict[str, Dict[str, Any]] = {}
        self.client = httpx.Client(timeout=45.0)
        if allow_simulation is not None:
            self.allow_simulation = allow_simulation
        else:
            is_production = (
                os.getenv("PYTHON_ENV", "").lower() == "production"
                or os.getenv("ENVIRONMENT", "").lower() == "production"
                or os.getenv("RENDER", "").lower() == "true"
            )
            in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
            self.allow_simulation = in_pytest and not is_production

    def _unconfigured_error(self, endpoint: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Fail-closed response returned whenever EXA_API_KEY is missing in production/non-test runtimes."""
        payload: Dict[str, Any] = {
            "success": False,
            "simulated": False,
            "configured": False,
            "endpoint": endpoint,
            "error": (
                "Exa AI API key (EXA_API_KEY) is not configured. "
                "Fail-closed mode is active so simulated/fake URLs are never returned in production. "
                "Set EXA_API_KEY in the environment (e.g. Render Environment Variables) to enable live Exa neural search."
            ),
            "results": []
        }
        if extra:
            payload.update(extra)
        return payload

    def is_configured(self) -> bool:
        """Determines if a valid Exa API key is present."""
        return bool(
            self.api_key
            and self.api_key != "your_exa_api_key_here"
            and not self.api_key.startswith("exa-your")
        )

    def _get_headers(self) -> Dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "Content-Type": "application/json"
        }

    @staticmethod
    def _make_cache_key(endpoint: str, payload: Dict[str, Any]) -> str:
        raw = json.dumps({"endpoint": endpoint, "payload": payload}, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _check_cache(self, cache_key: str) -> Optional[Dict[str, Any]]:
        """Reads cached Exa response, NEVER returning poisoned `simulated: True` entries
        when simulation is disabled (production / live API mode)."""
        if self.cache_client and hasattr(self.cache_client, "get_exa_cache"):
            cached = self.cache_client.get_exa_cache(cache_key)
            if cached:
                if cached.get("simulated") and not self.allow_simulation:
                    logger.warning("Ignoring poisoned simulated Exa cache entry in MongoDB.")
                    if hasattr(self.cache_client, "purge_simulated_exa_cache"):
                        try:
                            self.cache_client.purge_simulated_exa_cache()
                        except Exception:
                            pass
                else:
                    return {**cached, "cache_hit": True}
        if cache_key in self._memory_cache:
            mem = self._memory_cache[cache_key]
            if not (mem.get("simulated") and not self.allow_simulation):
                return {**mem, "cache_hit": True}
        return None

    def _store_cache(self, cache_key: str, response: Dict[str, Any], endpoint: str):
        if not response.get("success"):
            return
        self._memory_cache[cache_key] = response
        # NEVER persist simulated/fake URL responses into shared MongoDB exa_cache
        if response.get("simulated"):
            return
        if self.cache_client and hasattr(self.cache_client, "set_exa_cache"):
            try:
                self.cache_client.set_exa_cache(cache_key, response, endpoint=endpoint)
            except Exception as e:
                logger.warning(f"Failed to persist Exa cache entry: {e}")

    @staticmethod
    def _sanitize_results(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sanitized = []
        for item in results:
            clean_item = dict(item)
            if "text" in clean_item and isinstance(clean_item["text"], str):
                clean_item["text"], _ = PIIScrubber.scrub_text(clean_item["text"])
            if "highlights" in clean_item and isinstance(clean_item["highlights"], list):
                clean_item["highlights"] = [
                    PIIScrubber.scrub_text(h)[0] if isinstance(h, str) else h
                    for h in clean_item["highlights"]
                ]
            sanitized.append(clean_item)
        return sanitized

    @staticmethod
    def _is_blocked_internal_url(url: str) -> bool:
        """Fast check blocking loopback, RFC 1918, cloud metadata, and non-http(s) schemes."""
        from urllib.parse import urlparse
        import ipaddress
        if not url:
            return True
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return True
        host = (parsed.hostname or "").lower()
        if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "169.254.169.254", "metadata.google.internal"):
            return True
        try:
            ip_obj = ipaddress.ip_address(host)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                return True
        except ValueError:
            pass
        return False

    @staticmethod
    def _livecrawl_to_max_age_hours(livecrawl: Optional[str]) -> Optional[int]:
        """Maps deprecated Exa `livecrawl` modes to modern `maxAgeHours`."""
        if not livecrawl:
            return None
        mapping = {
            "always": 0,
            "never": -1,
            "fallback": 168,
            "preferred": 24
        }
        return mapping.get(livecrawl.lower().strip())

    @classmethod
    def _normalize_contents(
        cls,
        contents: Optional[Dict[str, Any]],
        max_age_hours: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """Normalizes Exa `contents` dict to modern schema (`maxAgeHours`, no deprecated `livecrawl`)."""
        if contents is None and max_age_hours is None:
            return None
        normalized = dict(contents or {})
        legacy_lc = normalized.pop("livecrawl", None)
        if max_age_hours is not None:
            normalized["maxAgeHours"] = max_age_hours
        elif "maxAgeHours" not in normalized and legacy_lc:
            mapped = cls._livecrawl_to_max_age_hours(legacy_lc)
            if mapped is not None:
                normalized["maxAgeHours"] = mapped
        return normalized

    # =========================================================================
    # 1. Semantic Search (/search) — Exa Modern Schema (type="auto", maxAgeHours)
    # =========================================================================
    def search(
        self,
        query: str,
        num_results: int = 10,
        search_type: str = "auto",
        category: Optional[str] = None,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        start_published_date: Optional[str] = None,
        end_published_date: Optional[str] = None,
        contents: Optional[Dict[str, Any]] = None,
        max_age_hours: Optional[int] = None,
        use_autoprompt: bool = True,
        use_cache: bool = True
    ) -> Dict[str, Any]:
        """Performs semantic web search via Exa POST /search.

        Modern Exa API schema updates:
        - Defaults to `type="auto"` (also supports "lite", "fast", "deep", "neural").
        - Omits deprecated/ignored `useAutoprompt` from outbound payload (kept in signature for compatibility).
        - Uses `contents.maxAgeHours` instead of deprecated `livecrawl`.
        """
        _ = use_autoprompt  # Deprecated & ignored by Exa API; retained in signature for backward compatibility
        payload: Dict[str, Any] = {
            "query": query,
            "numResults": num_results,
            "type": search_type
        }
        if category:
            payload["category"] = category
        if include_domains:
            payload["includeDomains"] = include_domains
        if exclude_domains:
            payload["excludeDomains"] = exclude_domains
        if start_published_date:
            payload["startPublishedDate"] = start_published_date
        if end_published_date:
            payload["endPublishedDate"] = end_published_date
        norm_contents = self._normalize_contents(contents, max_age_hours=max_age_hours)
        if norm_contents:
            payload["contents"] = norm_contents

        if not self.is_configured():
            if not self.allow_simulation:
                logger.error("Exa API key not configured and simulation disabled — failing closed for /search.")
                return self._unconfigured_error("search", {"query": query})
            cache_key = self._make_cache_key("search", payload)
            if use_cache:
                cached = self._check_cache(cache_key)
                if cached:
                    return cached
            logger.info("Exa API key not configured (test mode). Using deterministic simulation.")
            sim = self._simulate_search(query, include_domains, num_results)
            if use_cache:
                self._store_cache(cache_key, sim, "search")
            return sim

        cache_key = self._make_cache_key("search", payload)
        if use_cache:
            cached = self._check_cache(cache_key)
            if cached:
                logger.info(f"Exa search cache hit for query: '{query[:60]}'")
                return cached

        # Enforce Exa AI €50/mo (~$54 USD) budget governance
        if self.budget_tracker and hasattr(self.budget_tracker, "can_consume_exa"):
            allowed, msg = self.budget_tracker.can_consume_exa(estimated_cost_usd=0.005)
            if not allowed:
                logger.error(f"Exa search blocked by budget governor: {msg}")
                return {"success": False, "query": query, "error": msg, "results": []}

        url = f"{self.base_url}/search"
        try:
            resp = self.client.post(url, headers=self._get_headers(), json=payload)
            if resp.status_code == 200:
                data = resp.json()
                clean_results = self._sanitize_results(data.get("results", []))
                result = {
                    "success": True,
                    "query": query,
                    "results": clean_results,
                    "autoprompt_string": data.get("autopromptString")
                }
                if self.budget_tracker and hasattr(self.budget_tracker, "record_exa_consumption"):
                    self.budget_tracker.record_exa_consumption(cost_usd=0.005, endpoint="search", query=query)
                if use_cache:
                    self._store_cache(cache_key, result, "search")
                return result
            logger.error(f"Exa search failed with status {resp.status_code}: {resp.text}")
            return {
                "success": False,
                "query": query,
                "error": f"HTTP {resp.status_code}: {resp.text}",
                "results": []
            }
        except Exception as e:
            logger.error(f"Exa search exception for query '{query}': {str(e)}")
            return {
                "success": False,
                "query": query,
                "error": str(e),
                "results": []
            }

    # =========================================================================
    # 2. Lateral Discovery: Find Similar (/findSimilar with /search fallback)
    # =========================================================================
    @staticmethod
    def _build_similarity_search_query(url: str) -> str:
        """Builds a natural-language /search replacement query when /findSimilar is deprecated or unavailable."""
        from urllib.parse import urlparse
        parsed = urlparse(url)
        slug_words = parsed.path.replace("/", " ").replace("-", " ").replace("_", " ").strip()
        host = (parsed.hostname or "").replace("www.", "")
        if slug_words:
            return f"Official Irish pages similar to {slug_words} (reference: {host})"
        return f"Official pages similar to {url}"

    def find_similar(
        self,
        url: str,
        num_results: int = 10,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        contents: Optional[Dict[str, Any]] = None,
        max_age_hours: Optional[int] = None,
        prefer_search: bool = False,
        use_cache: bool = True
    ) -> Dict[str, Any]:
        """Finds structurally and contextually similar web documents for a target URL.

        Resilient to Exa's `/findSimilar` deprecation: if `prefer_search=True` or `/findSimilar`
        returns HTTP 400/404/410, automatically executes an equivalent natural-language `POST /search`.
        """
        if self._is_blocked_internal_url(url):
            return {"success": False, "target_url": url, "error": f"Blocked by SSRF policy: {url}", "results": []}

        norm_contents = self._normalize_contents(contents, max_age_hours=max_age_hours)
        payload: Dict[str, Any] = {
            "url": url,
            "numResults": num_results
        }
        if include_domains:
            payload["includeDomains"] = include_domains
        if exclude_domains:
            payload["excludeDomains"] = exclude_domains
        if norm_contents:
            payload["contents"] = norm_contents

        if not self.is_configured():
            if not self.allow_simulation:
                logger.error("Exa API key not configured and simulation disabled — failing closed for /findSimilar.")
                return self._unconfigured_error("findSimilar", {"target_url": url})
            cache_key = self._make_cache_key("findSimilar", payload)
            if use_cache:
                cached = self._check_cache(cache_key)
                if cached:
                    return cached
            logger.info("Exa API key not configured (test mode). Using deterministic simulation.")
            sim = self._simulate_find_similar(url, include_domains, num_results)
            if use_cache:
                self._store_cache(cache_key, sim, "findSimilar")
            return sim

        cache_key = self._make_cache_key("findSimilar", payload)
        if use_cache:
            cached = self._check_cache(cache_key)
            if cached:
                return cached

        if self.budget_tracker and hasattr(self.budget_tracker, "can_consume_exa"):
            allowed, msg = self.budget_tracker.can_consume_exa(estimated_cost_usd=0.005)
            if not allowed:
                return {"success": False, "target_url": url, "error": msg, "results": []}

        # Full DNS SSRF check prior to live API dispatch
        is_safe, ssrf_msg = SSRFProtector.is_safe_url(url)
        if not is_safe:
            return {"success": False, "target_url": url, "error": ssrf_msg, "results": []}

        def _fallback_to_search() -> Dict[str, Any]:
            from urllib.parse import urlparse
            src_host = (urlparse(url).hostname or "").replace("www.", "")
            eff_exclude = list(exclude_domains or [])
            if src_host and src_host not in eff_exclude and not include_domains:
                eff_exclude.append(src_host)
            search_res = self.search(
                query=self._build_similarity_search_query(url),
                num_results=num_results,
                search_type="auto",
                include_domains=include_domains,
                exclude_domains=eff_exclude or None,
                contents=norm_contents,
                use_cache=False
            )
            result = {
                "success": search_res.get("success", False),
                "target_url": url,
                "results": search_res.get("results", []),
                "resolved_via": "search_fallback"
            }
            if not result["success"] and search_res.get("error"):
                result["error"] = search_res["error"]
            if result["success"] and use_cache:
                self._store_cache(cache_key, result, "findSimilar")
            return result

        if prefer_search:
            return _fallback_to_search()

        endpoint = f"{self.base_url}/findSimilar"
        try:
            resp = self.client.post(endpoint, headers=self._get_headers(), json=payload)
            if resp.status_code == 200:
                data = resp.json()
                result = {
                    "success": True,
                    "target_url": url,
                    "results": self._sanitize_results(data.get("results", []))
                }
                if self.budget_tracker and hasattr(self.budget_tracker, "record_exa_consumption"):
                    self.budget_tracker.record_exa_consumption(cost_usd=0.005, endpoint="findSimilar", query=url)
                if use_cache:
                    self._store_cache(cache_key, result, "findSimilar")
                return result
            if resp.status_code in (400, 404, 410):
                logger.warning(f"Exa /findSimilar returned HTTP {resp.status_code}; falling back to modern /search.")
                return _fallback_to_search()
            logger.error(f"Exa findSimilar failed with status {resp.status_code}: {resp.text}")
            return {
                "success": False,
                "target_url": url,
                "error": f"HTTP {resp.status_code}: {resp.text}",
                "results": []
            }
        except Exception as e:
            logger.error(f"Exa findSimilar exception for URL '{url}': {str(e)}")
            return {
                "success": False,
                "target_url": url,
                "error": str(e),
                "results": []
            }

    # =========================================================================
    # 3. Server-Side Contents & Highlights Extraction (/contents)
    # =========================================================================
    def get_contents(
        self,
        urls: List[str],
        text: bool = True,
        highlights: Optional[Dict[str, Any]] = None,
        summary: Optional[Dict[str, Any]] = None,
        max_age_hours: Optional[int] = None,
        livecrawl: Optional[str] = None,
        use_cache: bool = True
    ) -> Dict[str, Any]:
        """Retrieves cleaned text and semantic highlights for specific URLs via Exa POST /contents.

        Uses modern `maxAgeHours` (translating legacy `livecrawl` values if explicitly supplied).
        """
        safe_urls = [u for u in urls if not self._is_blocked_internal_url(u)]
        if not safe_urls:
            return {"success": False, "error": "No safe public URLs supplied after SSRF filtering", "results": []}

        payload: Dict[str, Any] = {
            "urls": safe_urls,
            "text": text
        }
        if highlights:
            payload["highlights"] = highlights
        if summary:
            payload["summary"] = summary

        effective_max_age = max_age_hours if max_age_hours is not None else self._livecrawl_to_max_age_hours(livecrawl)
        if effective_max_age is not None:
            payload["maxAgeHours"] = effective_max_age

        if not self.is_configured():
            if not self.allow_simulation:
                logger.error("Exa API key not configured and simulation disabled — failing closed for /contents.")
                return self._unconfigured_error("contents")
            cache_key = self._make_cache_key("contents", payload)
            if use_cache:
                cached = self._check_cache(cache_key)
                if cached:
                    return cached
            logger.info("Exa API key not configured (test mode). Using deterministic simulation.")
            sim = self._simulate_get_contents(safe_urls, highlights)
            if use_cache:
                self._store_cache(cache_key, sim, "contents")
            return sim

        cache_key = self._make_cache_key("contents", payload)
        if use_cache:
            cached = self._check_cache(cache_key)
            if cached:
                return cached

        if self.budget_tracker and hasattr(self.budget_tracker, "can_consume_exa"):
            allowed, msg = self.budget_tracker.can_consume_exa(estimated_cost_usd=0.002 * len(safe_urls))
            if not allowed:
                return {"success": False, "error": msg, "results": []}

        endpoint = f"{self.base_url}/contents"
        try:
            resp = self.client.post(endpoint, headers=self._get_headers(), json=payload)
            if resp.status_code == 200:
                data = resp.json()
                result = {
                    "success": True,
                    "results": self._sanitize_results(data.get("results", []))
                }
                if self.budget_tracker and hasattr(self.budget_tracker, "record_exa_consumption"):
                    self.budget_tracker.record_exa_consumption(
                        cost_usd=0.002 * len(safe_urls),
                        endpoint="contents",
                        query=",".join(safe_urls[:3])
                    )
                if use_cache:
                    self._store_cache(cache_key, result, "contents")
                return result
            logger.error(f"Exa get_contents failed with status {resp.status_code}: {resp.text}")
            return {
                "success": False,
                "error": f"HTTP {resp.status_code}: {resp.text}",
                "results": []
            }
        except Exception as e:
            logger.error(f"Exa get_contents exception: {str(e)}")
            return {
                "success": False,
                "error": str(e),
                "results": []
            }

    # =========================================================================
    # Offline Deterministic Simulations (For Testing & Degraded Fallback)
    # =========================================================================
    def _simulate_search(
        self,
        query: str,
        include_domains: Optional[List[str]],
        num_results: int
    ) -> Dict[str, Any]:
        """Simulated response for test environments."""
        domain = include_domains[0] if include_domains else "meath.ie"
        clean_domain = domain.lstrip("*.").rstrip("/")
        mock_results = [
            {
                "id": f"https://www.{clean_domain}/housing/affordable-purchase-scheme-2026",
                "url": f"https://www.{clean_domain}/housing/affordable-purchase-scheme-2026",
                "title": f"Affordable Housing Scheme 2026 - {clean_domain.capitalize()}",
                "publishedDate": "2026-01-15T09:00:00.000Z",
                "author": f"{clean_domain.capitalize()} Housing Department",
                "score": 0.942,
                "highlights": [
                    "Income eligibility limit is set at €65,000 for a single applicant and €75,000 for joint applicants.",
                    "Help to Buy further enhanced maximum relief is up to €35,000 (from 7 Oct 2026) and Croi Conaithe vacant property grant up to €50,000."
                ]
            }
        ]
        return {
            "success": True,
            "simulated": True,
            "query": query,
            "results": mock_results[:num_results],
            "autoprompt_string": f"Here is the official affordable housing scheme guidelines for {query}:"
        }

    def _simulate_find_similar(
        self,
        url: str,
        include_domains: Optional[List[str]],
        num_results: int
    ) -> Dict[str, Any]:
        """Simulated response for find_similar test environments."""
        mock_councils = ["kildarecoco.ie", "wicklow.ie", "corkcoco.ie", "galwaycoco.ie"]
        results = []
        for council in mock_councils[:num_results]:
            results.append({
                "id": f"https://www.{council}/services/housing/affordable-purchase",
                "url": f"https://www.{council}/services/housing/affordable-purchase",
                "title": f"Affordable Housing Allocation Policy - {council.split('.')[0].capitalize()}",
                "score": 0.887
            })
        return {
            "success": True,
            "simulated": True,
            "target_url": url,
            "results": results
        }

    def _simulate_get_contents(
        self,
        urls: List[str],
        highlights: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Simulated response for get_contents test environments."""
        results = []
        for u in urls:
            results.append({
                "url": u,
                "id": u,
                "text": f"Simulated statutory document text extracted from {u}. Help to Buy maximum €35,000 relief applies.",
                "highlights": [
                    "Maximum purchase price ceiling is €385,000.",
                    "Minimum equity share retained by Local Authority is 15%."
                ] if highlights else []
            })
        return {
            "success": True,
            "simulated": True,
            "results": results
        }
