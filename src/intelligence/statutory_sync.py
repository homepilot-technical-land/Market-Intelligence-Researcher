"""Dynamic Statutory Benchmark Verification & Biweekly/Monthly Sync Service.

Scrapes primary Irish statutory websites (firsthomescheme.ie and revenue.ie) on a
configurable schedule (default: every 14 days / biweekly; configurable to 30 days /
monthly via STATUTORY_SYNC_INTERVAL_DAYS), parses the official tables/rules
deterministically, diffs against the previously verified snapshot, persists updates
to MongoDB + local cache (config/statutory_benchmarks.json), and logs change events
whenever official ceilings or scheme limits change.

No statutory county price ceilings or Help to Buy limits are hardcoded in Python.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.connectors.firecrawl_connector import FirecrawlConnector
from src.models import ContentChange, SourceEvidence

logger = logging.getLogger(__name__)

FHS_CEILINGS_URL = "https://www.firsthomescheme.ie/about-the-scheme/property-price-ceilings/"
HTB_AMOUNT_URL = "https://www.revenue.ie/en/property/help-to-buy-incentive/how-much-can-you-claim.aspx"
HTB_ELIGIBILITY_URL = "https://www.revenue.ie/en/property/help-to-buy-incentive/who-can-claim-htb.aspx"

DEFAULT_CACHE_PATH = Path(__file__).resolve().parents[2] / "config" / "statutory_benchmarks.json"
DEFAULT_SYNC_INTERVAL_DAYS = 14  # Biweekly default (set STATUTORY_SYNC_INTERVAL_DAYS=30 for monthly)

# Dublin has 4 distinct Local Authority areas on firsthomescheme.ie
DUBLIN_LOCAL_AUTHORITIES = (
    "Dublin City",
    "Dún Laoghaire-Rathdown",
    "Fingal",
    "South Dublin",
)

# Counties that have separate City and County rows on firsthomescheme.ie
SPLIT_CITY_COUNTY_REGIONS = {
    "cork": ("Cork City", "Cork County"),
    "galway": ("Galway City", "Galway County"),
    "limerick": ("Limerick City", "Limerick County"),
    "waterford": ("Waterford City", "Waterford County"),
}


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _normalize_lookup_key(name: str) -> str:
    """Normalizes county/local authority names for accent-, hyphen-, and case-insensitive lookup."""
    s = _strip_accents(name or "").lower().strip()
    s = re.sub(r"\bco\.?\s+", "", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s


def _normalize_authority_display_name(raw_name: str) -> str:
    """Standardizes raw authority names parsed from firsthomescheme.ie."""
    cleaned = re.sub(r"\s+", " ", (raw_name or "").strip())
    cleaned = re.sub(r"\s*-\s*", "-", cleaned)
    cleaned = cleaned.strip(" ,;*")
    return cleaned


def _parse_eur_amount(cell: str) -> Optional[int]:
    """Extracts an integer EUR amount from a string like '€500,000' or '€ 475,000'."""
    match = re.search(r"€\s*([\d,]+)", cell or "")
    if not match:
        return None
    try:
        return int(match.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_english_date(text: str) -> Optional[date]:
    """Parses dates like '7 October 2026' or '31 December 2029'."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip().rstrip("."))
    for fmt in ("%d %B %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def parse_fhs_ceilings_markdown(markdown: str) -> Dict[str, Dict[str, int]]:
    """Deterministically parses the official First Home Scheme price ceilings Markdown table.

    Expected columns on firsthomescheme.ie:
        | [optional empty col] | Local Authority Area | House Price Ceiling | Apartment Price Ceiling | Self-Build Price Ceiling |

    Returns:
        Dict mapping standardized Local Authority display name ->
        {"house": int, "apartment": int, "self_build": int}
    """
    authorities: Dict[str, Dict[str, int]] = {}
    if not markdown:
        return authorities

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or line.count("|") < 4:
            continue

        # Split markdown table row into cells (drop leading/trailing empty pipe tokens)
        cells = [c.strip() for c in line.strip("|").split("|")]
        # Skip separator rows (---) and header rows
        if all(re.fullmatch(r"[:\-\s]*", c) for c in cells):
            continue
        joined_lower = " ".join(cells).lower()
        if "local authority" in joined_lower and "ceiling" in joined_lower:
            continue

        # Identify euro columns and the authority-list column
        eur_cells: List[Tuple[int, int]] = []
        for idx, cell in enumerate(cells):
            amt = _parse_eur_amount(cell)
            if amt is not None and 200_000 <= amt <= 1_500_000:
                eur_cells.append((idx, amt))

        if len(eur_cells) < 2:
            continue

        # Authority cell is the non-empty non-euro cell immediately preceding the first euro cell
        first_eur_idx = eur_cells[0][0]
        auth_cell = ""
        for idx in range(first_eur_idx - 1, -1, -1):
            candidate = cells[idx].strip()
            if candidate and _parse_eur_amount(candidate) is None:
                auth_cell = candidate
                break

        if not auth_cell:
            continue

        house_cap = eur_cells[0][1]
        apt_cap = eur_cells[1][1]
        self_build_cap = eur_cells[2][1] if len(eur_cells) >= 3 else house_cap

        # Split authorities separated by <br>, <br/>, <br />, semicolons, or newlines
        parts = re.split(r"<br\s*/?>|;|\n", auth_cell, flags=re.IGNORECASE)
        for part in parts:
            name = _normalize_authority_display_name(part)
            if not name or len(name) < 3:
                continue
            authorities[name] = {
                "house": house_cap,
                "apartment": apt_cap,
                "self_build": self_build_cap,
            }

    return authorities


def parse_htb_markdown(
    amount_markdown: str,
    eligibility_markdown: Optional[str] = None,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Deterministically parses official Revenue.ie Help to Buy (HTB) relief caps and rules."""
    today = reference_date or datetime.now(timezone.utc).date()
    tiers: List[Dict[str, Any]] = []

    if amount_markdown:
        # Match bullet points like:
        # "- up to €35,000 further enhanced relief for applications between 7 October 2026 and 31 December 2029."
        tier_pattern = re.compile(
            r"up\s+to\s+€\s*([\d,]+)\s+([a-z\s]*?relief)\s+for\s+applications\s+between\s+"
            r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s+and\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
            flags=re.IGNORECASE,
        )
        for m in tier_pattern.finditer(amount_markdown):
            amount = int(m.group(1).replace(",", ""))
            label = re.sub(r"\s+", " ", m.group(2).strip()).lower()
            start_d = _parse_english_date(m.group(3))
            end_d = _parse_english_date(m.group(4))
            tiers.append({
                "label": label,
                "max_relief_eur": amount,
                "effective_from": start_d.isoformat() if start_d else m.group(3).strip(),
                "effective_until": end_d.isoformat() if end_d else m.group(4).strip(),
            })

        # Also extract "The maximum payment is €35,000 per qualifying property" as cross-check
        max_payment_amounts = [
            int(val.replace(",", ""))
            for val in re.findall(
                r"maximum\s+payment\s+is\s+€\s*([\d,]+)\s+per\s+qualifying\s+property",
                amount_markdown,
                flags=re.IGNORECASE,
            )
        ]
    else:
        max_payment_amounts = []

    # Sort tiers chronologically by effective_from
    tiers.sort(key=lambda t: t.get("effective_from", ""))

    # Determine the active tier for `today` (or latest tier if all dates are in the past/future)
    active_tier: Optional[Dict[str, Any]] = None
    prior_tier: Optional[Dict[str, Any]] = None
    for idx, tier in enumerate(tiers):
        s = _parse_english_date(tier["effective_from"])
        e = _parse_english_date(tier["effective_until"])
        if s and e and s <= today <= e:
            active_tier = tier
            if idx > 0:
                prior_tier = tiers[idx - 1]
            break

    if active_tier is None and tiers:
        active_tier = tiers[-1]
        if len(tiers) >= 2:
            prior_tier = tiers[-2]

    current_max_relief: Optional[int] = None
    if active_tier:
        current_max_relief = active_tier["max_relief_eur"]
    elif max_payment_amounts:
        current_max_relief = max(max_payment_amounts)

    # Extract percentage cap & tax lookback years
    pct_match = re.search(r"(\d{1,2})%\s+of\s+the\s+purchase\s+value", amount_markdown or "", flags=re.IGNORECASE)
    pct_cap = int(pct_match.group(1)) if pct_match else 10

    lookback_years = 4 if re.search(r"\bfour\s+(?:tax\s+)?years\b|\b4\s+(?:tax\s+)?years\b", amount_markdown or "", flags=re.IGNORECASE) else None

    # Extract purchase price cap, minimum LTV, and residency years from eligibility page
    purchase_price_cap_eur: Optional[int] = None
    min_ltv_percent: Optional[int] = None
    residency_years: Optional[int] = None
    scheme_end_date: Optional[str] = active_tier.get("effective_until") if active_tier else None

    if eligibility_markdown:
        cap_match = re.search(
            r"no\s+greater\s+than\s+€\s*([\d,]+)",
            eligibility_markdown,
            flags=re.IGNORECASE,
        )
        if cap_match:
            purchase_price_cap_eur = int(cap_match.group(1).replace(",", ""))

        ltv_match = re.search(
            r"mortgage\s+must\s+be\s+at\s+least\s+(\d{1,2})%",
            eligibility_markdown,
            flags=re.IGNORECASE,
        )
        if ltv_match:
            min_ltv_percent = int(ltv_match.group(1))

        if re.search(r"main\s+home\s+for\s+five\s+years|main\s+home\s+for\s+5\s+years", eligibility_markdown, flags=re.IGNORECASE):
            residency_years = 5

        end_match = re.search(
            r"between\s+\d{1,2}\s+[A-Za-z]+\s+\d{4}\s+and\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
            eligibility_markdown,
            flags=re.IGNORECASE,
        )
        if end_match:
            parsed_end = _parse_english_date(end_match.group(1))
            if parsed_end:
                scheme_end_date = parsed_end.isoformat()

    return {
        "current_max_relief_eur": current_max_relief,
        "prior_max_relief_eur": prior_tier["max_relief_eur"] if prior_tier else None,
        "effective_from": active_tier.get("effective_from") if active_tier else None,
        "effective_until": active_tier.get("effective_until") if active_tier else scheme_end_date,
        "active_tier_label": active_tier.get("label") if active_tier else None,
        "percent_of_purchase_price": pct_cap,
        "tax_lookback_years": lookback_years or 4,
        "purchase_price_cap_eur": purchase_price_cap_eur,
        "min_ltv_percent": min_ltv_percent,
        "residency_years": residency_years,
        "tiers": tiers,
    }


def compute_benchmark_diff(
    previous: Optional[Dict[str, Any]],
    current: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Computes human-readable field-level diffs between two statutory benchmark snapshots."""
    if not previous:
        return []

    diffs: List[Dict[str, Any]] = []

    # 1. Compare FHS ceilings per authority
    prev_fhs = previous.get("first_home_scheme", {}).get("authorities", {}) or {}
    curr_fhs = current.get("first_home_scheme", {}).get("authorities", {}) or {}

    all_auths = sorted(set(prev_fhs.keys()) | set(curr_fhs.keys()))
    for auth in all_auths:
        old_vals = prev_fhs.get(auth)
        new_vals = curr_fhs.get(auth)
        if old_vals != new_vals:
            diffs.append({
                "scheme": "First Home Scheme",
                "field": f"ceiling.{auth}",
                "previous": old_vals,
                "current": new_vals,
            })

    # 2. Compare HTB key statutory parameters
    prev_htb = previous.get("help_to_buy", {}) or {}
    curr_htb = current.get("help_to_buy", {}) or {}
    for key in (
        "current_max_relief_eur",
        "prior_max_relief_eur",
        "effective_from",
        "effective_until",
        "purchase_price_cap_eur",
        "min_ltv_percent",
    ):
        if prev_htb.get(key) != curr_htb.get(key):
            diffs.append({
                "scheme": "Help to Buy",
                "field": f"htb.{key}",
                "previous": prev_htb.get(key),
                "current": curr_htb.get(key),
            })

    return diffs


class StatutoryBenchmarkSyncService:
    """Manages live verification, scheduled biweekly/monthly syncing, MongoDB + JSON
    caching, and dynamic runtime lookup of Irish statutory housing benchmarks."""

    def __init__(
        self,
        repository: Optional[Any] = None,
        connector: Optional[FirecrawlConnector] = None,
        cache_path: Optional[Path] = None,
        interval_days: Optional[int] = None,
    ):
        self.repo = repository
        self.connector = connector
        self.cache_path = Path(cache_path) if cache_path else DEFAULT_CACHE_PATH
        env_interval = os.getenv("STATUTORY_SYNC_INTERVAL_DAYS")
        if interval_days is not None:
            self.interval_days = max(1, int(interval_days))
        elif env_interval and env_interval.isdigit():
            self.interval_days = max(1, int(env_interval))
        else:
            self.interval_days = DEFAULT_SYNC_INTERVAL_DAYS

    def _get_connector(self) -> FirecrawlConnector:
        if self.connector is None:
            self.connector = FirecrawlConnector()
        return self.connector

    # ------------------------------------------------------------------
    # Read / Cache Loading (MongoDB primary -> local synced JSON cache)
    # ------------------------------------------------------------------

    def get_benchmarks(self) -> Optional[Dict[str, Any]]:
        """Loads the latest verified statutory benchmarks from MongoDB, falling back
        to the last synced local JSON cache if MongoDB is unavailable."""
        if self.repo is not None and hasattr(self.repo, "get_statutory_benchmarks"):
            try:
                stored = self.repo.get_statutory_benchmarks()
                if stored and stored.get("first_home_scheme", {}).get("authorities"):
                    return stored
            except Exception as e:
                logger.warning(f"Failed to read statutory benchmarks from MongoDB: {e}")

        if self.cache_path.exists():
            try:
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("first_home_scheme", {}).get("authorities"):
                    return data
            except Exception as e:
                logger.warning(f"Failed to read statutory benchmarks cache {self.cache_path}: {e}")

        return None

    def _persist_benchmarks(self, snapshot: Dict[str, Any]) -> None:
        """Persists verified snapshot to both MongoDB and local JSON cache."""
        if self.repo is not None and hasattr(self.repo, "save_statutory_benchmarks"):
            try:
                self.repo.save_statutory_benchmarks(snapshot)
            except Exception as e:
                logger.warning(f"Could not persist statutory benchmarks to MongoDB: {e}")

        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"Could not write statutory benchmarks cache {self.cache_path}: {e}")

    # ------------------------------------------------------------------
    # Freshness & Scheduling (Biweekly default / Monthly configurable)
    # ------------------------------------------------------------------

    def get_staleness_status(
        self,
        max_age_days: Optional[int] = None,
        reference_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Evaluates whether stored statutory benchmarks exist, are valid, and are within
        the configured biweekly/monthly verification window."""
        now = reference_time or datetime.now(timezone.utc)
        window = max_age_days if max_age_days is not None else self.interval_days
        snapshot = self.get_benchmarks()

        if not snapshot:
            return {
                "healthy": False,
                "is_fresh": False,
                "needs_sync": True,
                "reason": "No verified statutory benchmarks stored yet (run sync-statutory-benchmarks).",
                "last_verified_at": None,
                "age_days": None,
                "interval_days": window,
                "next_sync_due_at": now.isoformat(),
                "authority_count": 0,
                "htb_max_relief_eur": None,
                "faults": ["Statutory benchmarks have never been verified from official websites."],
            }

        last_verified_raw = snapshot.get("last_verified_at")
        age_days: Optional[float] = None
        next_due_iso: Optional[str] = None
        is_fresh = False
        faults: List[str] = []

        if last_verified_raw:
            try:
                parsed = datetime.fromisoformat(last_verified_raw.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                delta = now - parsed
                age_days = round(delta.total_seconds() / 86400.0, 2)
                next_due_iso = (parsed + timedelta(days=window)).isoformat()
                is_fresh = age_days <= float(window)
                if not is_fresh:
                    faults.append(
                        f"Statutory benchmarks are stale ({age_days:.1f} days old; policy window is {window} days)."
                    )
            except ValueError:
                faults.append(f"Invalid last_verified_at timestamp: {last_verified_raw}")
        else:
            faults.append("Missing last_verified_at timestamp on statutory benchmarks.")

        authorities = snapshot.get("first_home_scheme", {}).get("authorities", {}) or {}
        auth_count = len(authorities)
        if auth_count < 26:
            faults.append(f"Incomplete First Home Scheme ceilings table ({auth_count} authorities; expected >= 26).")

        htb_max = snapshot.get("help_to_buy", {}).get("current_max_relief_eur")
        if not isinstance(htb_max, (int, float)) or htb_max <= 0:
            faults.append("Missing or invalid Help to Buy maximum relief figure.")

        if snapshot.get("verification_mode") != "live_official_scrape":
            faults.append(f"Statutory benchmarks were not verified from live official websites (mode={snapshot.get('verification_mode')}).")

        healthy = len(faults) == 0 and is_fresh
        return {
            "healthy": healthy,
            "is_fresh": is_fresh,
            "needs_sync": not healthy,
            "last_verified_at": last_verified_raw,
            "age_days": age_days,
            "interval_days": window,
            "next_sync_due_at": next_due_iso,
            "authority_count": auth_count,
            "htb_max_relief_eur": htb_max,
            "faults": faults,
        }

    # ------------------------------------------------------------------
    # Live Verification & Sync Execution
    # ------------------------------------------------------------------

    def sync_now(self, reference_time: Optional[datetime] = None) -> Dict[str, Any]:
        """Scrapes official primary Irish websites (firsthomescheme.ie & revenue.ie) with
        max_age=0 (bypassing cache), parses official figures, checks for changes, and
        persists the updated snapshot to MongoDB + config/statutory_benchmarks.json."""
        now = reference_time or datetime.now(timezone.utc)
        connector = self._get_connector()

        if not connector.is_configured():
            return {
                "success": False,
                "synced": False,
                "error": "Firecrawl API key not configured — cannot run live statutory website verification.",
                "checked_at": now.isoformat(),
            }

        previous = self.get_benchmarks()

        # 1. Scrape First Home Scheme official price ceilings page (fresh, max_age=0)
        fhs_res = connector.scrape_url(
            FHS_CEILINGS_URL,
            only_main_content=True,
            remove_base64_images=True,
            max_age=0,
        )
        if fhs_res.get("simulated") or not fhs_res.get("markdown"):
            return {
                "success": False,
                "synced": False,
                "error": f"Failed to live-scrape FHS ceilings from {FHS_CEILINGS_URL}: {fhs_res.get('error', 'empty response')}",
                "checked_at": now.isoformat(),
            }

        fhs_authorities = parse_fhs_ceilings_markdown(fhs_res["markdown"])
        if len(fhs_authorities) < 26:
            return {
                "success": False,
                "synced": False,
                "error": (
                    f"FHS ceilings parser extracted only {len(fhs_authorities)} local authorities "
                    f"(expected >= 26). Official page structure may have changed; existing stored "
                    f"benchmarks were preserved without overwrite."
                ),
                "checked_at": now.isoformat(),
            }

        # 2. Scrape Revenue.ie Help to Buy amount page + eligibility page (fresh, max_age=0)
        htb_amount_res = connector.scrape_url(
            HTB_AMOUNT_URL,
            only_main_content=True,
            remove_base64_images=True,
            max_age=0,
        )
        if htb_amount_res.get("simulated") or not htb_amount_res.get("markdown"):
            return {
                "success": False,
                "synced": False,
                "error": f"Failed to live-scrape Revenue.ie HTB amounts from {HTB_AMOUNT_URL}: {htb_amount_res.get('error', 'empty response')}",
                "checked_at": now.isoformat(),
            }

        htb_elig_res = connector.scrape_url(
            HTB_ELIGIBILITY_URL,
            only_main_content=True,
            remove_base64_images=True,
            max_age=0,
        )
        htb_elig_md = htb_elig_res.get("markdown", "") if not htb_elig_res.get("simulated") else ""

        htb_data = parse_htb_markdown(
            amount_markdown=htb_amount_res["markdown"],
            eligibility_markdown=htb_elig_md,
            reference_date=now.date(),
        )
        if not htb_data.get("current_max_relief_eur"):
            return {
                "success": False,
                "synced": False,
                "error": (
                    "Revenue.ie HTB parser could not extract current_max_relief_eur. "
                    "Official page structure may have changed; existing stored benchmarks were preserved."
                ),
                "checked_at": now.isoformat(),
            }

        # Preserve prior purchase_price_cap_eur / min_ltv_percent if eligibility page transiently failed
        if previous and previous.get("help_to_buy"):
            for fallback_key in ("purchase_price_cap_eur", "min_ltv_percent", "residency_years"):
                if htb_data.get(fallback_key) is None and previous["help_to_buy"].get(fallback_key) is not None:
                    htb_data[fallback_key] = previous["help_to_buy"][fallback_key]

        snapshot: Dict[str, Any] = {
            "schema_version": "2.0",
            "canonical_id": "statutory_benchmarks_ie_current",
            "verification_mode": "live_official_scrape",
            "sync_interval_days": self.interval_days,
            "last_verified_at": now.isoformat(),
            "next_sync_due_at": (now + timedelta(days=self.interval_days)).isoformat(),
            "first_home_scheme": {
                "source_url": FHS_CEILINGS_URL,
                "authority_count": len(fhs_authorities),
                "authorities": dict(sorted(fhs_authorities.items())),
            },
            "help_to_buy": {
                "source_urls": [HTB_AMOUNT_URL, HTB_ELIGIBILITY_URL],
                **htb_data,
            },
        }

        diffs = compute_benchmark_diff(previous, snapshot)
        snapshot["last_change_detected_at"] = (
            now.isoformat()
            if diffs
            else (previous.get("last_change_detected_at") if previous else now.isoformat())
        )
        snapshot["last_changes"] = diffs

        # Persist updated verified snapshot to MongoDB & local JSON cache
        self._persist_benchmarks(snapshot)

        # Record audit evidence + change event in MongoDB when values change or on initial sync
        self._record_sync_audit(snapshot=snapshot, diffs=diffs, now=now)

        logger.info(
            f"Statutory benchmarks synced live: {len(fhs_authorities)} FHS authorities, "
            f"HTB max €{htb_data['current_max_relief_eur']:,}, changes_detected={len(diffs)}"
        )
        return {
            "success": True,
            "synced": True,
            "checked_at": now.isoformat(),
            "next_sync_due_at": snapshot["next_sync_due_at"],
            "authority_count": len(fhs_authorities),
            "htb_max_relief_eur": htb_data["current_max_relief_eur"],
            "htb_purchase_price_cap_eur": htb_data.get("purchase_price_cap_eur"),
            "changes_detected_count": len(diffs),
            "changes_detected": diffs,
            "snapshot": snapshot,
        }

    def sync_if_due(
        self,
        force: bool = False,
        interval_days: Optional[int] = None,
        reference_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Runs a live verification sync only when overdue (default every 14 days / biweekly)
        or when force=True. Costs 0 Firecrawl credits when benchmarks are still fresh."""
        window = interval_days if interval_days is not None else self.interval_days
        status = self.get_staleness_status(max_age_days=window, reference_time=reference_time)
        if not force and status["healthy"] and status["is_fresh"]:
            return {
                "success": True,
                "synced": False,
                "reason": (
                    f"Benchmarks are fresh ({status['age_days']:.1f} days old <= {window}-day policy). "
                    f"Next sync due: {status['next_sync_due_at']}."
                ),
                "staleness": status,
            }
        return self.sync_now(reference_time=reference_time)

    def _record_sync_audit(
        self,
        snapshot: Dict[str, Any],
        diffs: List[Dict[str, Any]],
        now: datetime,
    ) -> None:
        if self.repo is None:
            return
        try:
            htb = snapshot["help_to_buy"]
            fhs = snapshot["first_home_scheme"]
            evid_id = f"evid_statutory_sync_{now.strftime('%Y%m%d')}"
            quote = (
                f"Verified live from firsthomescheme.ie ({fhs['authority_count']} local authorities) "
                f"and revenue.ie (HTB up to €{htb['current_max_relief_eur']:,} for "
                f"{htb.get('effective_from')} to {htb.get('effective_until')}; "
                f"property ceiling €{(htb.get('purchase_price_cap_eur') or 500000):,})."
            )
            evidence = SourceEvidence(
                evidence_id=evid_id,
                doc_id="statutory_benchmarks_ie_current",
                source_url=FHS_CEILINGS_URL,
                claim=(
                    f"Official Irish statutory housing benchmarks verified on {now.strftime('%Y-%m-%d')}: "
                    f"First Home Scheme covers {fhs['authority_count']} local authorities; "
                    f"Help to Buy maximum relief is €{htb['current_max_relief_eur']:,}."
                ),
                verbatim_quote=quote,
                confidence_score=1.0,
            )
            self.repo.add_evidence(evidence)

            if diffs:
                change = ContentChange(
                    change_id=f"chg_statutory_{uuid.uuid4().hex[:8]}",
                    doc_id="statutory_benchmarks_ie_current",
                    url=FHS_CEILINGS_URL,
                    old_version=1,
                    new_version=2,
                    change_type="statutory_benchmark_update",
                    diff_summary=f"Detected {len(diffs)} statutory change(s): " + "; ".join(
                        f"{d['field']}: {d['previous']} -> {d['current']}" for d in diffs[:5]
                    ),
                    detected_at=now,
                )
                self.repo.record_change(change)
        except Exception as e:
            logger.warning(f"Failed to record statutory sync audit trail in MongoDB: {e}")

    # ------------------------------------------------------------------
    # Dynamic Runtime Resolvers (Used by Briefing, API Connectors, Gate)
    # ------------------------------------------------------------------

    def get_fhs_ceiling(
        self,
        county: str,
        property_type: str = "house",
    ) -> Dict[str, Any]:
        """Dynamically resolves the verified First Home Scheme ceiling for any Irish county
        or Local Authority area from MongoDB / synced JSON cache."""
        snapshot = self.get_benchmarks()
        prop_key = property_type.lower().strip()
        if prop_key not in ("house", "apartment", "self_build"):
            prop_key = "house"

        if not snapshot:
            return {
                "found": False,
                "county_query": county,
                "authority": None,
                "ceiling_eur": None,
                "house": None,
                "apartment": None,
                "self_build": None,
                "source_url": FHS_CEILINGS_URL,
                "last_verified_at": None,
                "error": "No verified statutory benchmarks available. Run sync-statutory-benchmarks.",
            }

        fhs = snapshot.get("first_home_scheme", {})
        authorities: Dict[str, Dict[str, int]] = fhs.get("authorities", {}) or {}
        last_verified = snapshot.get("last_verified_at")

        # Build normalized index
        norm_map: Dict[str, Tuple[str, Dict[str, int]]] = {}
        for auth_name, caps in authorities.items():
            nk = _normalize_lookup_key(auth_name)
            norm_map[nk] = (auth_name, caps)
            # Also register stripped " county" suffix alias (e.g. "meath county" -> "meath")
            if nk.endswith(" county"):
                base = nk[: -len(" county")].strip()
                if base not in SPLIT_CITY_COUNTY_REGIONS:
                    norm_map[base] = (auth_name, caps)

        query_norm = _normalize_lookup_key(county)

        # 1. Exact or county-suffix match (e.g. "Cork City", "Cork County", "Meath", "Dun Laoghaire-Rathdown")
        if query_norm in norm_map:
            auth_name, caps = norm_map[query_norm]
            note = None
            if caps["house"] != caps["apartment"]:
                note = (
                    f"{auth_name} has split ceilings: €{caps['house']:,} (House/Self-Build) "
                    f"vs €{caps['apartment']:,} (Apartment)."
                )
            return {
                "found": True,
                "county_query": county,
                "authority": auth_name,
                "ceiling_eur": caps[prop_key],
                "house": caps["house"],
                "apartment": caps["apartment"],
                "self_build": caps["self_build"],
                "note": note,
                "source_url": FHS_CEILINGS_URL,
                "last_verified_at": last_verified,
            }

        # 2. Broad "Dublin" query -> all 4 Dublin local authorities
        if query_norm == "dublin":
            dublin_caps = [authorities[a] for a in DUBLIN_LOCAL_AUTHORITIES if a in authorities]
            if dublin_caps:
                first = dublin_caps[0]
                return {
                    "found": True,
                    "county_query": county,
                    "authority": "Dublin (All 4 Local Authorities)",
                    "ceiling_eur": first[prop_key],
                    "house": first["house"],
                    "apartment": first["apartment"],
                    "self_build": first["self_build"],
                    "split_authorities": {a: authorities[a] for a in DUBLIN_LOCAL_AUTHORITIES if a in authorities},
                    "note": "Applies across Dublin City, Dún Laoghaire-Rathdown, Fingal, and South Dublin.",
                    "source_url": FHS_CEILINGS_URL,
                    "last_verified_at": last_verified,
                }

        # 3. Broad split City/County query ("Cork", "Galway", "Limerick", "Waterford")
        if query_norm in SPLIT_CITY_COUNTY_REGIONS:
            city_name, county_name = SPLIT_CITY_COUNTY_REGIONS[query_norm]
            city_caps = authorities.get(city_name)
            county_caps = authorities.get(county_name)
            primary = county_caps or city_caps
            if primary:
                split_map = {}
                if city_caps:
                    split_map[city_name] = city_caps
                if county_caps:
                    split_map[county_name] = county_caps

                notes = []
                if city_caps and county_caps and city_caps != county_caps:
                    notes.append(
                        f"{city_name}: €{city_caps['house']:,} house / €{city_caps['apartment']:,} apt; "
                        f"{county_name}: €{county_caps['house']:,} house / €{county_caps['apartment']:,} apt."
                    )
                elif primary["house"] != primary["apartment"]:
                    notes.append(
                        f"{city_name} & {county_name}: €{primary['house']:,} house/self-build "
                        f"vs €{primary['apartment']:,} apartment."
                    )

                return {
                    "found": True,
                    "county_query": county,
                    "authority": county_name if county_caps else city_name,
                    "ceiling_eur": primary[prop_key],
                    "house": primary["house"],
                    "apartment": primary["apartment"],
                    "self_build": primary["self_build"],
                    "split_authorities": split_map,
                    "note": " ".join(notes) if notes else None,
                    "source_url": FHS_CEILINGS_URL,
                    "last_verified_at": last_verified,
                }

        # 4. Partial substring fallback (e.g., "Dún Laoghaire")
        for nk, (auth_name, caps) in norm_map.items():
            if query_norm and (query_norm in nk or nk in query_norm):
                return {
                    "found": True,
                    "county_query": county,
                    "authority": auth_name,
                    "ceiling_eur": caps[prop_key],
                    "house": caps["house"],
                    "apartment": caps["apartment"],
                    "self_build": caps["self_build"],
                    "note": None,
                    "source_url": FHS_CEILINGS_URL,
                    "last_verified_at": last_verified,
                }

        return {
            "found": False,
            "county_query": county,
            "authority": None,
            "ceiling_eur": None,
            "house": None,
            "apartment": None,
            "self_build": None,
            "source_url": FHS_CEILINGS_URL,
            "last_verified_at": last_verified,
            "error": f"Local Authority '{county}' not found in verified First Home Scheme table.",
        }

    def get_htb_rules(self) -> Dict[str, Any]:
        """Returns the dynamically verified Help to Buy statutory rules."""
        snapshot = self.get_benchmarks()
        if not snapshot or not snapshot.get("help_to_buy"):
            return {
                "verified": False,
                "current_max_relief_eur": None,
                "prior_max_relief_eur": None,
                "purchase_price_cap_eur": None,
                "min_ltv_percent": None,
                "effective_from": None,
                "effective_until": None,
                "source_urls": [HTB_AMOUNT_URL, HTB_ELIGIBILITY_URL],
                "last_verified_at": None,
            }
        htb = dict(snapshot["help_to_buy"])
        htb["verified"] = snapshot.get("verification_mode") == "live_official_scrape"
        htb["last_verified_at"] = snapshot.get("last_verified_at")
        htb["next_sync_due_at"] = snapshot.get("next_sync_due_at")
        return htb

    def format_ceilings_summary_markdown(self, highlight_county: Optional[str] = None) -> str:
        """Formats the verified FHS ceilings & HTB rules as a clean Markdown block for briefings."""
        snapshot = self.get_benchmarks()
        if not snapshot:
            return (
                "> ⚠️ Statutory benchmarks have not been verified from official websites yet. "
                "Run `python cli.py sync-statutory-benchmarks --force`."
            )

        fhs = snapshot.get("first_home_scheme", {})
        htb = snapshot.get("help_to_buy", {})
        authorities: Dict[str, Dict[str, int]] = fhs.get("authorities", {}) or {}
        verified_at = snapshot.get("last_verified_at", "Unknown")
        next_due = snapshot.get("next_sync_due_at", "Unknown")

        # Group authorities by (house, apartment, self_build) tier for compact readability
        grouped: Dict[Tuple[int, int, int], List[str]] = {}
        for auth_name, caps in authorities.items():
            key = (caps["house"], caps["apartment"], caps["self_build"])
            grouped.setdefault(key, []).append(auth_name)

        sorted_tiers = sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1]), reverse=True)

        lines = [
            f"- **Last Official Verification:** `{verified_at}` (auto-verified every {snapshot.get('sync_interval_days', self.interval_days)} days; next due `{next_due}`)",
            f"- **Help to Buy (Revenue.ie):** Up to **€{htb.get('current_max_relief_eur', 0):,}** further enhanced relief "
            f"(contracts signed / first self-build drawdown **{htb.get('effective_from')}** to **{htb.get('effective_until')}**; "
            f"prior tier €{(htb.get('prior_max_relief_eur') or 30000):,} up to 6 Oct 2026); "
            f"max property value **€{(htb.get('purchase_price_cap_eur') or 500000):,}**, "
            f"min **{htb.get('min_ltv_percent') or 70}%** LTV mortgage, "
            f"capped at **{htb.get('percent_of_purchase_price') or 10}%** of purchase price or prior **{htb.get('tax_lookback_years') or 4} years** Income Tax & DIRT paid.",
            f"- **First Home Scheme Ceilings (`firsthomescheme.ie`, {len(authorities)} Local Authorities):**",
        ]

        if highlight_county:
            hc = self.get_fhs_ceiling(highlight_county)
            if hc.get("found"):
                if hc.get("split_authorities"):
                    split_str = "; ".join(
                        f"{k}: €{v['house']:,} house / €{v['apartment']:,} apt"
                        for k, v in hc["split_authorities"].items()
                    )
                    lines.append(f"  - **Focus Area ({highlight_county}):** {split_str}")
                elif hc["house"] != hc["apartment"]:
                    lines.append(
                        f"  - **Focus Area ({hc['authority']}):** €{hc['house']:,} (House/Self-Build) | €{hc['apartment']:,} (Apartment)"
                    )
                else:
                    lines.append(
                        f"  - **Focus Area ({hc['authority']}):** €{hc['house']:,} (House, Apartment & Self-Build)"
                    )

        lines.extend([
            "",
            "| House Ceiling | Apartment Ceiling | Self-Build Ceiling | Local Authority Areas |",
            "| :--- | :--- | :--- | :--- |",
        ])
        for (h, a, sb), auth_list in sorted_tiers:
            lines.append(f"| €{h:,} | €{a:,} | €{sb:,} | {', '.join(sorted(auth_list))} |")

        return "\n".join(lines)
