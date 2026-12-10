import os
import json
import pytest
from unittest.mock import MagicMock, patch
from src.connectors.exa_connector import ExaConnector
from src.connectors.firecrawl_connector import FirecrawlConnector

def test_exa_configuration_checks():
    empty_connector = ExaConnector(api_key="")
    assert not empty_connector.is_configured()

    dummy_connector = ExaConnector(api_key="your_exa_api_key_here")
    assert not dummy_connector.is_configured()

    prefix_connector = ExaConnector(api_key="exa-your-key-here")
    assert not prefix_connector.is_configured()

    live_connector = ExaConnector(api_key="live-exa-api-key-test-12345")
    assert live_connector.is_configured()

def test_exa_search_simulation_mode():
    connector = ExaConnector(api_key="")
    res = connector.search(
        query="Affordable Housing Scheme 2026",
        include_domains=["meath.ie"],
        num_results=1
    )
    assert res["success"] is True
    assert res.get("simulated") is True
    assert len(res["results"]) == 1
    assert "meath.ie" in res["results"][0]["url"]
    assert "highlights" in res["results"][0]

def test_exa_find_similar_simulation_mode():
    connector = ExaConnector(api_key="")
    res = connector.find_similar(
        url="https://www.meath.ie/housing/affordable-scheme",
        num_results=3
    )
    assert res["success"] is True
    assert res.get("simulated") is True
    assert len(res["results"]) == 3
    assert any("kildarecoco.ie" in r["url"] for r in res["results"])

def test_exa_get_contents_simulation_mode():
    connector = ExaConnector(api_key="")
    urls = ["https://www.meath.ie/housing/affordable-scheme"]
    res = connector.get_contents(
        urls=urls,
        text=True,
        highlights={"query": "purchase price ceiling", "numSentences": 2}
    )
    assert res["success"] is True
    assert res.get("simulated") is True
    assert len(res["results"]) == 1
    assert len(res["results"][0]["highlights"]) > 0

def test_firecrawl_outbound_entity_extraction():
    sample_markdown = """
    # Meath County Council Housing Strategy
    Applicants under the Local Authority Home Loan must satisfy statutory guidelines.
    As referenced in Circular Housing 14/2024 and governed by S.I. No. 412 of 2023.
    See details under Section 4 of the Planning and Development Act.
    
    Planning appeal lodged under code ABP-314562-22.
    
    Refer to official guidance on [Department of Housing](https://www.housing.gov.ie/circulars/housing-14-2024.pdf)
    and review neighboring provisions at [Kildare County Council](https://kildarecoco.ie/services/housing).
    """
    entities = FirecrawlConnector.extract_outbound_entities(sample_markdown, source_url="https://www.meath.ie")
    
    entity_types = {e["type"] for e in entities}
    assert "statutory_citation" in entity_types
    assert "outbound_link" in entity_types
    assert "planning_code" in entity_types
    
    citation_names = [e["entity"] for e in entities if e["type"] == "statutory_citation"]
    assert any("Circular Housing 14/2024" in c for c in citation_names)
    assert any("S.I. No. 412 of 2023" in c for c in citation_names)
    
    planning_codes = [e["entity"] for e in entities if e["type"] == "planning_code"]
    assert "ABP-314562-22" in planning_codes

    links = [e["entity"] for e in entities if e["type"] == "outbound_link"]
    assert "https://www.housing.gov.ie/circulars/housing-14-2024.pdf" in links
    assert "https://kildarecoco.ie/services/housing" in links

def test_all_31_local_authorities_present_in_registry():
    path = os.path.join(
        os.path.dirname(__file__),
        "../config/sources_registry.json"
    )
    with open(path, "r") as f:
        data = json.load(f)
    
    council_sources = [s for s in data["sources"] if s["id"].startswith("council_")]
    assert len(council_sources) == 31, f"Expected 31 Local Authorities, found {len(council_sources)}"
    
    provinces = {tag for s in council_sources for tag in s.get("tags", []) if tag in ["leinster", "munster", "connacht", "ulster"]}
    assert provinces == {"leinster", "munster", "connacht", "ulster"}
    
    councils_by_province = {
        "leinster": [s for s in council_sources if "leinster" in s.get("tags", [])],
        "munster": [s for s in council_sources if "munster" in s.get("tags", [])],
        "connacht": [s for s in council_sources if "connacht" in s.get("tags", [])],
        "ulster": [s for s in council_sources if "ulster" in s.get("tags", [])],
    }
    assert len(councils_by_province["leinster"]) == 15
    assert len(councils_by_province["munster"]) == 7
    assert len(councils_by_province["connacht"]) == 6
    assert len(councils_by_province["ulster"]) == 3


def test_exa_modern_search_payload_omits_autoprompt_and_uses_auto():
    connector = ExaConnector(api_key="exa-live-test-key")
    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "results": [
            {
                "url": "https://www.revenue.ie/htb",
                "title": "Help to Buy",
                "highlights": ["Maximum €30,000 relief."]
            }
        ]
    }
    mock_client.post.return_value = mock_resp
    connector.client = mock_client

    res = connector.search(
        query="Help to Buy Ireland",
        num_results=3,
        contents={"highlights": True, "livecrawl": "always"},
        use_cache=False
    )
    assert res["success"] is True
    payload = mock_client.post.call_args[1]["json"]
    assert payload["type"] == "auto"
    assert "useAutoprompt" not in payload
    assert payload["contents"]["maxAgeHours"] == 0
    assert "livecrawl" not in payload["contents"]


def test_exa_get_contents_uses_max_age_hours_not_livecrawl():
    connector = ExaConnector(api_key="exa-live-test-key")
    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"results": [{"url": "https://www.meath.ie/housing", "text": "Housing text"}]}
    mock_client.post.return_value = mock_resp
    connector.client = mock_client

    # Default omits deprecated livecrawl
    res1 = connector.get_contents(["https://www.meath.ie/housing"], use_cache=False)
    assert res1["success"] is True
    p1 = mock_client.post.call_args[1]["json"]
    assert "livecrawl" not in p1
    assert "maxAgeHours" not in p1

    # Explicit max_age_hours sends maxAgeHours
    res2 = connector.get_contents(["https://www.meath.ie/housing"], max_age_hours=24, use_cache=False)
    assert res2["success"] is True
    p2 = mock_client.post.call_args[1]["json"]
    assert p2["maxAgeHours"] == 24
    assert "livecrawl" not in p2


def test_exa_find_similar_falls_back_to_search_on_410():
    connector = ExaConnector(api_key="exa-live-test-key")
    mock_client = MagicMock()

    gone_resp = MagicMock()
    gone_resp.status_code = 410
    gone_resp.text = "Endpoint deprecated"

    search_resp = MagicMock()
    search_resp.status_code = 200
    search_resp.json.return_value = {
        "results": [
            {"url": "https://www.kildarecoco.ie/housing", "title": "Kildare Housing"}
        ]
    }
    mock_client.post.side_effect = [gone_resp, search_resp]
    connector.client = mock_client

    with patch("src.connectors.exa_connector.SSRFProtector.is_safe_url", return_value=(True, "OK")):
        res = connector.find_similar(
            url="https://www.meath.ie/housing/affordable-scheme",
            num_results=2,
            use_cache=False
        )

    assert res["success"] is True
    assert res["resolved_via"] == "search_fallback"
    assert res["results"][0]["url"] == "https://www.kildarecoco.ie/housing"
    assert mock_client.post.call_args_list[0][0][0].endswith("/findSimilar")
    assert mock_client.post.call_args_list[1][0][0].endswith("/search")


def test_grok_service_upgrades_retired_grok2_and_uses_active_reasoning_tiers():
    from src.intelligence.grok_service import GrokService

    # Legacy grok-2 config automatically upgrades to active grok-4.20-0309-non-reasoning
    grok = GrokService(api_key="", model="grok-2-latest")
    assert grok.model == "grok-4.20-0309-non-reasoning"
    assert grok.reasoning_model == "grok-4.20-0309-reasoning"

    t1 = grok.select_cognitive_tier("Help to Buy maximum relief €30,000")
    assert t1["tier"] == 1
    assert t1["model"] == "grok-4.20-0309-non-reasoning"

    t2 = grok.select_cognitive_tier("Conflicting rate 3.35% vs 4.0%", has_contradiction=True)
    assert t2["tier"] == 2
    assert t2["model"] == "grok-4.20-0309-reasoning"

    t3 = grok.select_cognitive_tier("Generate county gap queries", is_opportunity_spawn=True)
    assert t3["tier"] == 3
    assert t3["model"] == "grok-4.20-0309-reasoning"

