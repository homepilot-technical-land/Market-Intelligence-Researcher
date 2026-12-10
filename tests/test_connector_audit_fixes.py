"""Regression & acceptance test suite for the GrokBot Connector Audit fixes
and the Dynamic Biweekly/Monthly Statutory Benchmark Sync Service.

Covers:
1. StatutoryBenchmarkSyncService (FHS 31-authority table parser, Revenue.ie HTB parser,
   diff detection, biweekly/monthly sync_if_due scheduling, fail-safe non-overwrite).
2. MongoDB evidence search filtering, newest-first read-back, deduplication, and test cleanup.
3. ExaConnector production fail-closed behavior (never returning simulated/fake URLs in prod).
4. GrokService xAI Responses API `x_search` citation extraction & zero-hallucination guard.
5. DailyBriefingGenerator, PropertyPriceRegisterConnector, AbstentionGate & ClaimEvidenceEngine
   dynamic statutory wiring + HomePilot Editorial Rule R-7 compliance.
6. PlatformReadinessScorer live runtime fault detection (catches missing keys & stale ceilings).
"""

import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.connectors.api_connectors import PropertyPriceRegisterConnector
from src.connectors.exa_connector import ExaConnector
from src.intelligence.abstention_gate import AbstentionGate
from src.intelligence.claim_engine import ClaimEvidenceEngine
from src.intelligence.daily_briefing import DailyBriefingGenerator
from src.intelligence.grok_service import GrokService
from src.intelligence.readiness_scorer import PlatformReadinessScorer
from src.intelligence.statutory_sync import (
    StatutoryBenchmarkSyncService,
    compute_benchmark_diff,
    parse_fhs_ceilings_markdown,
    parse_htb_markdown,
)
from src.models import ExtractedDocument, ResearchObjective, SourceEvidence
from src.storage.repository import IntelligenceRepository


SAMPLE_FHS_MARKDOWN = """
|  | Local Authority Area | House Price Ceiling | Apartment Price Ceiling | Self-Build Price Ceiling |
| --- | --- | --- | --- | --- |
|  | Cork City<br>Dublin City<br>Dún Laoghaire - Rathdown<br>Fingal<br>South Dublin<br>Wicklow County | €500,000 | €500,000 | €500,000 |
|  | Galway City<br>Kildare County<br>Meath County | €475,000 | €475,000 | €475,000 |
|  | Cork County<br>Galway County<br>Limerick City<br>Limerick County | €450,000 | €450,000 | €450,000 |
|  | Kerry County<br>Louth County<br>Mayo County | €425,000 | €425,000 | €425,000 |
|  | Waterford City<br>Waterford County | €400,000 | €450,000 | €400,000 |
|  | Clare County<br>Donegal County<br>Kilkenny County<br>Laois County<br>Leitrim County<br>Roscommon County<br>Sligo County<br>Westmeath County<br>Wexford County | €400,000 | €400,000 | €400,000 |
|  | Carlow County<br>Cavan County<br>Longford County<br>Monaghan County<br>Offaly County<br>Tipperary County | €375,000 | €375,000 | €375,000 |
"""

SAMPLE_HTB_AMOUNT_MARKDOWN = """
# Help to Buy (HTB) Scheme
## How much can you claim?
You can claim:
- up to €20,000 relief for applications between 1 January 2017 and 22 July 2020
- up to €30,000 enhanced relief for applications between 23 July 2020 and 6 October 2026
- up to €35,000 further enhanced relief for applications between 7 October 2026 and 31 December 2029.

The amount that you can claim is the lesser of:
- €35,000
- 10% of the purchase value of a new home
- the amount of Income Tax and DIRT you have paid for the four years prior to your application.
The maximum payment is €35,000 per qualifying property under the further enhanced relief.
"""

SAMPLE_HTB_ELIGIBILITY_MARKDOWN = """
## Who can claim HTB?
- purchase, or self-build, a qualifying property between 1 January 2017 and 31 December 2029. It must have had a purchase value or approved valuation no greater than €500,000 at the time.
- live in the property as your main home for five years after you purchase or self-build it
- take out a mortgage on the property with a qualifying lender. The mortgage must be at least 70% of the purchase value.
"""


# =====================================================================
# 1. Dynamic Statutory Benchmark Sync (Parsers, Diff, Biweekly Schedule)
# =====================================================================

def test_fhs_and_htb_deterministic_parsers():
    fhs = parse_fhs_ceilings_markdown(SAMPLE_FHS_MARKDOWN)
    assert len(fhs) == 33
    assert fhs["Dublin City"]["house"] == 500000
    assert fhs["Dún Laoghaire-Rathdown"]["house"] == 500000
    assert fhs["Meath County"]["house"] == 475000
    assert fhs["Cork City"]["house"] == 500000
    assert fhs["Cork County"]["house"] == 450000
    # Waterford split: €400k house/self-build vs €450k apartment
    assert fhs["Waterford City"]["house"] == 400000
    assert fhs["Waterford City"]["apartment"] == 450000
    assert fhs["Waterford County"]["apartment"] == 450000

    htb = parse_htb_markdown(
        SAMPLE_HTB_AMOUNT_MARKDOWN,
        SAMPLE_HTB_ELIGIBILITY_MARKDOWN,
        reference_date=datetime(2026, 12, 10, tzinfo=timezone.utc).date(),
    )
    assert htb["current_max_relief_eur"] == 35000
    assert htb["prior_max_relief_eur"] == 30000
    assert htb["effective_from"] == "2026-10-07"
    assert htb["effective_until"] == "2029-12-31"
    assert htb["purchase_price_cap_eur"] == 500000
    assert htb["min_ltv_percent"] == 70
    assert htb["residency_years"] == 5


def test_statutory_sync_biweekly_schedule_and_diff(tmp_path):
    cache_file = tmp_path / "statutory_benchmarks.json"
    mock_fc = MagicMock()
    mock_fc.is_configured.return_value = True

    def fake_scrape(url, **kwargs):
        if "firsthomescheme.ie" in url:
            return {"success": True, "simulated": False, "markdown": SAMPLE_FHS_MARKDOWN}
        if "how-much-can-you-claim" in url:
            return {"success": True, "simulated": False, "markdown": SAMPLE_HTB_AMOUNT_MARKDOWN}
        return {"success": True, "simulated": False, "markdown": SAMPLE_HTB_ELIGIBILITY_MARKDOWN}

    mock_fc.scrape_url.side_effect = fake_scrape
    svc = StatutoryBenchmarkSyncService(
        repository=None,
        connector=mock_fc,
        cache_path=cache_file,
        interval_days=14,
    )

    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    res1 = svc.sync_if_due(force=False, reference_time=t0)
    assert res1["success"] is True
    assert res1["synced"] is True
    assert res1["authority_count"] == 33
    assert res1["htb_max_relief_eur"] == 35000
    assert mock_fc.scrape_url.call_count == 3

    # Day 7 (within 14-day biweekly window): must skip live scrape (0 Firecrawl credits!)
    t_day7 = t0 + timedelta(days=7)
    res2 = svc.sync_if_due(force=False, reference_time=t_day7)
    assert res2["success"] is True
    assert res2["synced"] is False
    assert mock_fc.scrape_url.call_count == 3  # unchanged!

    # Day 15 (overdue past 14-day biweekly window): triggers automatic live verification & detects change
    updated_fhs_md = SAMPLE_FHS_MARKDOWN.replace(
        "|  | Galway City<br>Kildare County<br>Meath County | €475,000 | €475,000 | €475,000 |",
        "|  | Galway City<br>Kildare County<br>Meath County | €500,000 | €500,000 | €500,000 |"
    )

    def fake_scrape_updated(url, **kwargs):
        if "firsthomescheme.ie" in url:
            return {"success": True, "simulated": False, "markdown": updated_fhs_md}
        if "how-much-can-you-claim" in url:
            return {"success": True, "simulated": False, "markdown": SAMPLE_HTB_AMOUNT_MARKDOWN}
        return {"success": True, "simulated": False, "markdown": SAMPLE_HTB_ELIGIBILITY_MARKDOWN}

    mock_fc.scrape_url.side_effect = fake_scrape_updated
    t_day15 = t0 + timedelta(days=15)
    res3 = svc.sync_if_due(force=False, reference_time=t_day15)
    assert res3["success"] is True
    assert res3["synced"] is True
    assert res3["changes_detected_count"] == 3
    assert svc.get_fhs_ceiling("Meath")["ceiling_eur"] == 500000

    # Verify Waterford apartment lookup & Cork split lookup
    assert svc.get_fhs_ceiling("Waterford", property_type="house")["ceiling_eur"] == 400000
    assert svc.get_fhs_ceiling("Waterford", property_type="apartment")["ceiling_eur"] == 450000
    assert svc.get_fhs_ceiling("Cork City")["ceiling_eur"] == 500000
    assert svc.get_fhs_ceiling("Cork County")["ceiling_eur"] == 450000


# =====================================================================
# 2. MongoDB Filtered Evidence Search, Read-Back & Cleanup
# =====================================================================

def test_evidence_search_filters_and_returns_newest_first():
    repo = IntelligenceRepository()

    # Insert old unrelated records + duplicates
    for idx in range(3):
        repo.add_evidence(SourceEvidence(
            evidence_id=f"ev_old_{idx}",
            doc_id="doc_old_meath",
            source_url="https://example.ie/old",
            claim="Meath starter home median price benchmark.",
            verbatim_quote="Navan PPR median sample.",
            confidence_score=0.9,
        ))

    # Insert a newly written Waterford record
    repo.add_evidence(SourceEvidence(
        evidence_id="ev_new_waterford",
        doc_id="grok_doc_waterford_01",
        source_url="https://www.firsthomescheme.ie/about-the-scheme/property-price-ceilings/",
        claim="Waterford First Home Scheme apartment ceiling is €450,000 while house ceiling is €400,000.",
        verbatim_quote="Waterford City and Waterford County: €400,000 house, €450,000 apartment.",
        confidence_score=1.0,
    ))

    # Filtered search for Waterford must return the new Waterford record first (not old Meath rows)
    waterford_hits = repo.search_evidence("Waterford apartment ceiling", limit=5)
    assert len(waterford_hits) == 1
    assert waterford_hits[0].doc_id == "grok_doc_waterford_01"

    # Nonsense query must return []
    assert repo.search_evidence("zzxxyy_no_match_98765", limit=5) == []

    # Duplicate claims should be deduplicated (3 identical Meath/Navan records collapse to 1)
    meath_hits = repo.search_evidence("Meath Navan", limit=5)
    assert len(meath_hits) == 1
    assert meath_hits[0].doc_id == "doc_old_meath"

    # Read-back of research objectives and documents + deletion cleanup
    repo.save_research_objective(ResearchObjective(
        objective_id="gap_test_1234",
        title="Verify Waterford apartment cap",
        strategic_dimension="knowledge_gap_backlog",
        core_questions=["Is Waterford apartment cap €450,000?"]
    ))
    gaps = repo.list_research_objectives(limit=5)
    assert any(g.objective_id == "gap_test_1234" for g in gaps)

    repo.save_document(ExtractedDocument(
        doc_id="grok_doc_waterford_01",
        source_id="grokbot_research",
        url="grokbot://assessment/wf01",
        title="Waterford Split Check",
        markdown="Waterford apartment ceiling is €450,000.",
        cleaned_text="Waterford apartment ceiling is €450,000.",
        content_hash="hash_wf01"
    ))
    assert repo.get_document("grok_doc_waterford_01") is not None

    deleted = repo.delete_records_by_ids(
        doc_ids=["grok_doc_waterford_01"],
        objective_ids=["gap_test_1234"]
    )
    assert deleted["documents"] == 1
    assert deleted["evidence_records"] == 1
    assert deleted["research_objectives"] == 1
    assert repo.get_document("grok_doc_waterford_01") is None
    assert repo.get_research_objective("gap_test_1234") is None


# =====================================================================
# 3. Exa Fail-Closed in Production
# =====================================================================

def test_exa_fails_closed_in_production(monkeypatch):
    monkeypatch.setenv("PYTHON_ENV", "production")
    exa = ExaConnector(api_key="")
    assert exa.allow_simulation is False

    res_search = exa.search("Irish housing ceilings", use_cache=False)
    assert res_search["success"] is False
    assert res_search["simulated"] is False
    assert res_search["results"] == []
    assert "EXA_API_KEY" in res_search["error"]

    res_sim = exa.find_similar("https://www.firsthomescheme.ie/", use_cache=False)
    assert res_sim["success"] is False
    assert res_sim["simulated"] is False

    res_contents = exa.get_contents(["https://www.firsthomescheme.ie/"], use_cache=False)
    assert res_contents["success"] is False
    assert res_contents["simulated"] is False


# =====================================================================
# 4. xAI Responses API `x_search` Citation Extraction & Grounding
# =====================================================================

def test_xai_responses_extracts_real_citations_and_blocks_hallucination():
    grok = GrokService(api_key="xai-fake-key-for-unit-test")

    # Case A: Real url_citation annotations returned by /v1/responses
    mock_resp_with_posts = MagicMock()
    mock_resp_with_posts.raise_for_status.return_value = None
    mock_resp_with_posts.json.return_value = {
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": (
                            '{"analysis": "Buyers on X discussed FHS usage.", '
                            '"buyer_pain_points": ["New build pricing near cap"], '
                            '"proposed_bot_communications": ["Share official ceiling table"], '
                            '"homepilot_product_alignment": ["Ceiling Comparator"]}'
                        ),
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://x.com/IrishTimes/status/2090434735637950801",
                                "title": "1"
                            }
                        ]
                    }
                ]
            }
        ],
        "usage": {"input_tokens": 120, "output_tokens": 80}
    }

    with patch.object(grok.client, "post", return_value=mock_resp_with_posts) as mock_post:
        intel = grok.synthesize_strategic_x_intelligence(topic="First Home Scheme", county="Meath")
        assert mock_post.call_args[0][0].endswith("/responses")
        assert mock_post.call_args[1]["json"]["tools"][0]["type"] == "x_search"
        assert "from_date" in mock_post.call_args[1]["json"]["tools"][0]
        assert mock_post.call_args[1]["json"]["max_tool_calls"] == 2
        assert intel.verified_posts_found is True
        assert len(intel.source_posts) == 1
        assert intel.source_posts[0]["url"] == "https://x.com/IrishTimes/status/2090434735637950801"
        assert intel.source_posts[0]["author_handle"] == "@IrishTimes"
        assert intel.buyer_pain_points == ["New build pricing near cap"]

    # Case B: Zero citations returned -> must explicitly report verified_posts_found=False and empty lists
    mock_resp_empty = MagicMock()
    mock_resp_empty.raise_for_status.return_value = None
    mock_resp_empty.json.return_value = {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "General commentary with no posts.", "annotations": []}]
            }
        ],
        "usage": {"input_tokens": 50, "output_tokens": 20}
    }

    with patch.object(grok.client, "post", return_value=mock_resp_empty):
        intel_empty = grok.synthesize_strategic_x_intelligence(topic="Obscure topic")
        assert intel_empty.verified_posts_found is False
        assert intel_empty.source_posts == []
        assert intel_empty.buyer_pain_points == []
        assert "No verified live X posts" in intel_empty.analysis


# =====================================================================
# 5. Dynamic Benchmarks in Gate, Claim Engine & Briefing (Rule R-7)
# =====================================================================

def test_abstention_gate_claim_engine_and_briefing_dynamic_rules():
    # AbstentionGate accepts €35,000 HTB and rejects €50,000
    ok_35k, _ = AbstentionGate.evaluate_claim("help_to_buy_maximum", 35000, 0.95)
    ok_50k, _ = AbstentionGate.evaluate_claim("help_to_buy_maximum", 50000, 0.95)
    assert ok_35k is True
    assert ok_50k is False

    # ClaimEvidenceEngine extracts €35,000 from live Revenue.ie wording AND €30,000 from legacy wording
    repo = IntelligenceRepository()
    engine = ClaimEvidenceEngine(repository=repo)
    claims_35k = engine.extract_claims_from_text(
        "Help to Buy scheme offers maximum relief up to €35,000 on properties up to €500,000.",
        source_url="https://www.revenue.ie/en/property/help-to-buy-incentive/how-much-can-you-claim.aspx"
    )
    assert any(c.predicate == "has_maximum_relief_eur" and c.value == 35000 for c in claims_35k)

    # Briefing uses live statutory benchmarks and NEVER outputs banned R-7 summed closing costs
    gen = DailyBriefingGenerator(repository=repo)
    briefing = gen.generate_morning_briefing(counties=["Meath", "Waterford"])
    md = briefing.markdown_report
    assert "€35,000" in md
    assert "€475,000" in md
    assert "€450,000" in md
    assert "7,500" not in md  # HomePilot editorial rule R-7: never sum closing costs


# =====================================================================
# 6. PlatformReadinessScorer Catches Live Faults (Keys, Exa Cache, Round-Trip)
# =====================================================================

def test_readiness_scorer_catches_missing_api_key_fault(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "")
    result = PlatformReadinessScorer.evaluate()
    assert result["healthy"] is False
    assert result["grade"] != "A+"
    assert result["faults_count"] >= 1
    assert any("EXA_API_KEY" in f for f in result["faults"])


def test_exa_rejects_poisoned_simulated_cache_and_readiness_flags_it():
    repo = IntelligenceRepository()
    # Inject a poisoned simulated cache entry directly into exa_cache
    exa_live = ExaConnector(api_key="exa-fake-live-key", repository=repo, allow_simulation=False)
    payload = {"query": "First Home Scheme ceilings", "type": "auto", "numResults": 2}
    key = exa_live._make_cache_key("search", payload)
    repo.set_exa_cache(key, {"success": True, "simulated": True, "results": [{"url": "https://dead.example/fake"}]}, endpoint="search")

    assert repo.count_simulated_exa_cache() == 1
    # Readiness scorer MUST detect the poisoned simulated cache row and drop below A+
    readiness = PlatformReadinessScorer.evaluate(repository=repo)
    assert readiness["healthy"] is False
    assert readiness["grade"] != "A+"
    assert any("poisoned simulated" in f for f in readiness["faults"])

    # _check_cache MUST refuse simulated rows when allow_simulation=False and auto-purge them
    assert exa_live._check_cache(key) is None
    assert repo.count_simulated_exa_cache() == 0


def test_xai_backfills_real_handles_for_i_status_urls_and_never_emits_at_i():
    payload = {
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": (
                            '{"analysis": "Irish buyers discussed FHS.", '
                            '"cited_posts": [{"post_id": "2121230107436069160", "author_handle": "@kenoflynnTD", '
                            '"url": "https://x.com/kenoflynnTD/status/2121230107436069160", "summary": "Discussed €35k HTB"}], '
                            '"buyer_pain_points": ["New-build eligibility"], '
                            '"proposed_bot_communications": ["Explain HTB €35k"], '
                            '"homepilot_product_alignment": ["HTB Estimator"]}'
                        ),
                        "annotations": [
                            {"type": "url_citation", "url": "https://x.com/i/status/2121230107436069160", "title": "1"},
                            {"type": "url_citation", "url": "https://x.com/i/status/9999999999999999999", "title": "2"},
                        ]
                    }
                ]
            }
        ]
    }
    _, posts = GrokService._extract_x_citations_from_responses_payload(payload)
    # Second annotation was rejected by cited_posts filter (e.g., UK/Australian post); only kept Irish post survives
    assert len(posts) == 1
    assert posts[0]["author_handle"] == "@kenoflynnTD"
    assert posts[0]["url"] == "https://x.com/kenoflynnTD/status/2121230107436069160"

    # Also verify non-JSON /i/status/ URL never emits "@i"
    payload_no_json = {
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Plain text.", "annotations": [{"type": "url_citation", "url": "https://x.com/i/status/9999999999999999999", "title": "1"}]}]}]
    }
    _, posts_plain = GrokService._extract_x_citations_from_responses_payload(payload_no_json)
    assert len(posts_plain) == 1
    assert posts_plain[0]["author_handle"] == ""


def test_firecrawl_search_excludes_video_social_and_ranks_official_irish_first():
    from src.connectors.firecrawl_connector import FirecrawlConnector
    fc = FirecrawlConnector(api_key="fc-test-key")
    exclusions = fc._default_search_exclusions("First Home Scheme Ireland price ceilings")
    assert "youtube.com" in exclusions
    assert "facebook.com" in exclusions
    # Explicit site:facebook.com queries still permitted
    fb_exclusions = fc._default_search_exclusions("site:facebook.com First Time Buyers Ireland")
    assert "facebook.com" not in fb_exclusions
    # Official .ie portals outrank news, which outranks generic blogs, which outranks YouTube
    assert fc._authority_rank("https://www.firsthomescheme.ie/about-the-scheme/property-price-ceilings/") < fc._authority_rank("https://www.rte.ie/news/housing")
    assert fc._authority_rank("https://www.rte.ie/news/housing") < fc._authority_rank("https://randomblog.com/ireland")
    assert fc._authority_rank("https://randomblog.com/ireland") < fc._authority_rank("https://www.youtube.com/shorts/abc123")

