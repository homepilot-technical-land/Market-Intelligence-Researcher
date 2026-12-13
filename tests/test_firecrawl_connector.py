import pytest
from unittest.mock import MagicMock
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.coordination.budget_tracker import BudgetGovernanceTracker


def test_firecrawl_configuration_check():
    empty_connector = FirecrawlConnector(api_key="")
    assert not empty_connector.is_configured()

    dummy_connector = FirecrawlConnector(api_key="your_firecrawl_api_key_here")
    assert not dummy_connector.is_configured()

    configured_connector = FirecrawlConnector(api_key="fc-live-test-key-123")
    assert configured_connector.is_configured()


def test_firecrawl_base_url_strips_legacy_version_suffix():
    c1 = FirecrawlConnector(api_key="fc-test", base_url="https://api.firecrawl.dev/v1/")
    assert c1.base_url == "https://api.firecrawl.dev"

    c2 = FirecrawlConnector(api_key="fc-test", base_url="https://api.firecrawl.dev/v2")
    assert c2.base_url == "https://api.firecrawl.dev"


def test_firecrawl_interact_action_builders():
    wait_act = FirecrawlConnector.build_wait_action(2000)
    assert wait_act == {"type": "wait", "milliseconds": 2000}

    click_act = FirecrawlConnector.build_click_action("button#accept")
    assert click_act == {"type": "click", "selector": "button#accept"}

    scroll_act = FirecrawlConnector.build_scroll_action("down", selector="#listings")
    assert scroll_act == {"type": "scroll", "direction": "down", "selector": "#listings"}
    assert "amount" not in scroll_act

    write_act = FirecrawlConnector.build_write_action("Kildare")
    assert write_act == {"type": "write", "text": "Kildare"}
    assert "selector" not in write_act

    pair = FirecrawlConnector.build_click_and_write_actions("input#county", "Kildare")
    assert pair == [
        {"type": "click", "selector": "input#county"},
        {"type": "write", "text": "Kildare"}
    ]


def test_firecrawl_domain_scoping_policy():
    connector = FirecrawlConnector(api_key="")

    # 1. Instagram, TikTok, LinkedIn, and X/Twitter must be strictly excluded from Firecrawl
    assert connector.is_permitted_url("https://www.instagram.com/p/irishhomes/") is False
    assert connector.is_permitted_url("https://www.tiktok.com/@housingtips") is False
    assert connector.is_permitted_url("https://x.com/ccpc_ie/status/123456") is False
    assert connector.is_permitted_url("https://twitter.com/RevenueIE/status/789") is False
    assert connector.is_permitted_url("https://www.linkedin.com/company/homepilot") is False

    # 2. Irish housing websites and institutional links must be permitted
    assert connector.is_permitted_url("https://www.revenue.ie/en/property/help-to-buy.aspx") is True
    assert connector.is_permitted_url("https://www.ccpc.ie/buying-a-home") is True
    assert connector.is_permitted_url("https://www.daft.ie/for-sale/dublin") is True
    assert connector.is_permitted_url("https://glenveagh.ie/developments") is True

    # 3. Facebook communities relating to HomePilot / Irish FTB are permitted
    assert connector.is_permitted_url(
        url="https://www.facebook.com/groups/firsttimebuyersireland/",
        title="First Time Buyers Ireland Discussion Group",
        description="Public peer support and mortgage guidance"
    ) is True
    assert connector.is_permitted_url(
        url="https://www.facebook.com/groups/homepilotftbcommunity/",
        title="HomePilot FTB Community",
        description="Buyer discussions"
    ) is True

    # 4. Generic non-community Facebook links without FTB context are rejected
    assert connector.is_permitted_url("https://www.facebook.com/randomuser/posts/1234") is False


def test_firecrawl_scrape_simulation_fallback():
    connector = FirecrawlConnector(api_key="")
    res = connector.scrape_url("https://www.ccpc.ie/buying-a-home")
    assert res["status"] == 200
    assert "Buying A Home" in res["title"]
    assert "Help to Buy" in res["markdown"]
    assert res["success"] is True


def test_firecrawl_search_simulation_fallback():
    connector = FirecrawlConnector(api_key="")
    results = connector.search("Irish mortgage interest relief")
    assert len(results) >= 2
    assert any("revenue.ie" in r["url"] for r in results)


def test_firecrawl_search_then_scrape_two_step():
    connector = FirecrawlConnector(api_key="")
    results = connector.search_then_scrape(
        query="Irish first home scheme",
        search_limit=5,
        scrape_limit=2,
        keyword_filters=["scheme", "home", "buyer"]
    )
    assert len(results) <= 2
    assert len(results) > 0
    for r in results:
        assert "url" in r
        assert "markdown" in r
        assert len(r["markdown"]) > 50


def test_firecrawl_facebook_community_search():
    connector = FirecrawlConnector(api_key="")
    results = connector.search_facebook_communities(query="First Time Buyers Ireland", limit=2)
    assert len(results) > 0
    for r in results:
        assert "url" in r
        assert "markdown" in r


def test_firecrawl_budget_tracker_enforcement():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    try:
        burn = tracker.get_current_burn()
        burn.firecrawl_credits_used = 5000
        tracker._local_burn_store[tracker._current_month()] = burn.model_dump()

        connector = FirecrawlConnector(api_key="fc-test", budget_tracker=tracker)
        res = connector.scrape_url("https://www.example.com")
        assert res["status"] == 429
        assert "Blocked by Budget Governor" in res["title"]
    finally:
        burn = tracker.get_current_burn()
        burn.firecrawl_credits_used = initial_credits
        tracker._local_burn_store[tracker._current_month()] = burn.model_dump()
        tracker._save_burn_state()


def test_firecrawl_budget_consumption_recording():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "success": True,
        "data": {
            "markdown": "# Test Title\nContent here",
            "metadata": {"title": "Test Title", "statusCode": 200, "cacheState": "miss"}
        }
    }
    mock_client.post.return_value = mock_resp

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    res = connector.scrape_url("https://www.revenue.ie/test-page", max_age=0)
    assert res["status"] == 200
    assert res["cache_state"] == "miss"
    assert tracker.get_current_burn().firecrawl_credits_used == initial_credits + 1

    # Verify v2 endpoint URL and maxAge=0 payload
    called_url = mock_client.post.call_args[0][0]
    called_payload = mock_client.post.call_args[1]["json"]
    assert called_url.endswith("/v2/scrape")
    assert called_payload["maxAge"] == 0


def test_firecrawl_v2_scrape_pdf_max_pages_and_change_tracking():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "success": True,
        "data": {
            "markdown": "# Housing Circular\n<!-- page 2 -->\nUpdated caps.",
            "changeTracking": {
                "previousScrapeAt": "2026-12-09T07:00:00Z",
                "changeStatus": "changed",
                "visibility": "visible"
            },
            "metadata": {"title": "Circular 14/2026", "statusCode": 200, "numPages": 4}
        }
    }
    mock_client.post.return_value = mock_resp

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    res = connector.scrape_url(
        "https://www.gov.ie/documents/housing-circular.pdf",
        change_tracking={"modes": ["git-diff"], "tag": "daily"}
    )
    assert res["success"] is True
    assert res["change_tracking"]["changeStatus"] == "changed"
    assert res["credits_used"] == 4
    assert tracker.get_current_burn().firecrawl_credits_used == initial_credits + 4

    called_payload = mock_client.post.call_args[1]["json"]
    assert "markdown" in called_payload["formats"]
    assert {"type": "changeTracking", "modes": ["git-diff"], "tag": "daily"} in called_payload["formats"]
    assert called_payload["parsers"] == [{
        "type": "pdf",
        "mode": "auto",
        "maxPages": FirecrawlConnector.DEFAULT_PDF_MAX_PAGES,
        "pageMarkers": True
    }]


def test_firecrawl_v2_map_object_links_and_search():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "success": True,
        "links": [
            {
                "url": "https://www.firsthomescheme.ie/about/price-caps/",
                "title": "Price Caps by County",
                "description": "Updated county price ceilings"
            },
            {
                "url": "https://www.firsthomescheme.ie/eligibility/",
                "title": "Eligibility Criteria",
                "description": "First-time buyer rules"
            }
        ]
    }
    mock_client.post.return_value = mock_resp

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    rich = connector.map_urls_rich("https://www.firsthomescheme.ie/about/", limit=20, search="price caps")
    assert len(rich) == 2
    assert rich[0]["url"] == "https://www.firsthomescheme.ie/about/price-caps/"
    assert rich[0]["title"] == "Price Caps by County"

    urls_only = connector.map_urls("https://www.firsthomescheme.ie/about/", limit=20, search="price caps")
    assert urls_only == [
        "https://www.firsthomescheme.ie/about/price-caps/",
        "https://www.firsthomescheme.ie/eligibility/"
    ]

    called_url = mock_client.post.call_args[0][0]
    called_payload = mock_client.post.call_args[1]["json"]
    assert called_url.endswith("/v2/map")
    assert called_payload["search"] == "price caps"
    assert called_payload["sitemap"] == "include"
    assert tracker.get_current_burn().firecrawl_credits_used == initial_credits + 2


def test_firecrawl_v2_search_grouped_results_and_no_lang():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "success": True,
        "data": {
            "web": [
                {
                    "url": "https://www.centralbank.ie/mortgage-measures",
                    "title": "Mortgage Measures",
                    "description": "4x LTI limit for first-time buyers",
                    "position": 1
                }
            ],
            "news": [
                {
                    "url": "https://www.rte.ie/news/housing-update",
                    "title": "Irish Mortgage Rates Fall",
                    "snippet": "Major Irish banks cut fixed mortgage rates",
                    "date": "2 hours ago",
                    "position": 1
                }
            ]
        }
    }
    mock_client.post.return_value = mock_resp

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    results = connector.search(
        query="Central Bank mortgage rules",
        limit=5,
        sources=["web", "news"],
        tbs="sbd:1,qdr:w"
    )
    assert len(results) == 2
    assert results[0]["source"] == "web"
    assert results[0]["url"] == "https://www.centralbank.ie/mortgage-measures"
    assert results[1]["source"] == "news"
    assert results[1]["description"] == "Major Irish banks cut fixed mortgage rates"
    assert results[1]["date"] == "2 hours ago"

    called_url = mock_client.post.call_args[0][0]
    called_payload = mock_client.post.call_args[1]["json"]
    assert called_url.endswith("/v2/search")
    assert "lang" not in called_payload
    assert called_payload["country"] == "IE"
    assert called_payload["location"] == "Ireland"
    assert called_payload["tbs"] == "sbd:1,qdr:w"
    assert "instagram.com" in called_payload["excludeDomains"]
    # 5 limit * 2 sources = 10 results -> 2 credits
    assert tracker.get_current_burn().firecrawl_credits_used == initial_credits + 2


def test_firecrawl_v2_batch_scrape_async_polling_and_pagination():
    tracker = BudgetGovernanceTracker()
    initial_credits = tracker.get_current_burn().firecrawl_credits_used

    mock_client = MagicMock()
    submit_resp = MagicMock()
    submit_resp.status_code = 200
    submit_resp.json.return_value = {
        "success": True,
        "id": "batch-123",
        "url": "https://api.firecrawl.dev/v2/batch/scrape/batch-123"
    }
    mock_client.post.return_value = submit_resp

    poll_1 = MagicMock()
    poll_1.status_code = 200
    poll_1.json.return_value = {"status": "scraping", "completed": 1, "total": 2, "data": []}

    poll_2 = MagicMock()
    poll_2.status_code = 200
    poll_2.json.return_value = {
        "status": "completed",
        "completed": 2,
        "total": 2,
        "creditsUsed": 2,
        "next": "https://api.firecrawl.dev/v2/batch/scrape/batch-123?skip=1",
        "data": [
            {
                "markdown": "# Meath Housing",
                "metadata": {"title": "Meath", "sourceURL": "https://www.meath.ie/housing", "statusCode": 200}
            }
        ]
    }

    poll_3 = MagicMock()
    poll_3.status_code = 200
    poll_3.json.return_value = {
        "status": "completed",
        "next": None,
        "data": [
            {
                "markdown": "# Kildare Housing",
                "metadata": {"title": "Kildare", "sourceURL": "https://www.kildarecoco.ie/housing", "statusCode": 200}
            }
        ]
    }
    mock_client.get.side_effect = [poll_1, poll_2, poll_3]

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    results = connector.batch_scrape_urls(
        ["https://www.meath.ie/housing", "https://www.kildarecoco.ie/housing"],
        poll_interval=0.0
    )

    assert len(results) == 2
    assert results[0]["url"] == "https://www.meath.ie/housing"
    assert results[1]["url"] == "https://www.kildarecoco.ie/housing"
    assert len(results[0]["content_hash"]) == 64
    # Must NOT have fallen back to sequential /v2/scrape calls
    assert mock_client.post.call_count == 1
    assert mock_client.post.call_args[0][0].endswith("/v2/batch/scrape")
    assert mock_client.post.call_args[1]["json"]["ignoreInvalidURLs"] is True
    assert tracker.get_current_burn().firecrawl_credits_used == initial_credits + 2


def test_firecrawl_v2_credit_usage_and_budget_sync():
    tracker = BudgetGovernanceTracker()
    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "success": True,
        "data": {
            "remainingCredits": 4320,
            "planCredits": 5000,
            "billingPeriodStart": "2026-12-01T00:00:00Z",
            "billingPeriodEnd": "2026-12-31T23:59:59Z"
        }
    }
    mock_client.get.return_value = mock_resp

    connector = FirecrawlConnector(api_key="fc-live-key", budget_tracker=tracker)
    connector.client = mock_client

    usage = connector.get_credit_usage()
    assert usage["success"] is True
    assert usage["remaining_credits"] == 4320
    assert usage["plan_credits"] == 5000
    assert mock_client.get.call_args[0][0].endswith("/v2/team/credit-usage")

    synced = tracker.sync_with_firecrawl_usage(usage)
    assert synced.firecrawl_credit_limit == 5000
    assert synced.firecrawl_credits_used == 680


def test_runner_semantic_score_uses_v2_map_title_and_description():
    from src.pipeline.runner import MarketIntelligencePipeline
    pipeline = MarketIntelligencePipeline(connector=FirecrawlConnector(api_key=""))

    # Opaque council URL would score 0.30 on URL alone (< 0.50 threshold)
    url_only = pipeline.evaluate_semantic_score("https://www.meath.ie/node/4812")
    assert url_only < 0.5

    # With Firecrawl v2 Map title + description, it crosses the 0.50 ingestion threshold
    with_v2_meta = pipeline.evaluate_semantic_score(
        url="https://www.meath.ie/node/4812",
        title="Affordable Housing Scheme Guidelines",
        description="First-time buyer mortgage deposit eligibility in Meath"
    )
    assert with_v2_meta >= 0.8


def test_mcp_instagram_direct_url_blocked_by_v2_policy():
    from src.mcp_server import extract_social_thread, firecrawl_conn
    original_search = firecrawl_conn.search
    firecrawl_conn.search = lambda query, limit=2, **kwargs: [
        {"url": "https://www.instagram.com/p/test/", "title": "Test", "description": "Public snippet"}
    ]
    try:
        res = extract_social_thread("instagram", "https://www.instagram.com/p/irishhomes/")
        assert res["platform"] == "instagram"
        assert res["status"] == "blocked_by_domain_policy"
        assert res["http_status"] == 403
        assert res["available_search_snippets"] == ["Public snippet"]
    finally:
        firecrawl_conn.search = original_search


def test_firecrawl_production_mode_fails_closed_without_simulation(monkeypatch):
    monkeypatch.setenv("PYTHON_ENV", "production")

    # 1. Missing API key in production must fail closed (never return simulated data)
    unconfigured = FirecrawlConnector(api_key="")
    assert unconfigured.allow_simulation is False

    scrape_res = unconfigured.scrape_url("https://www.ccpc.ie/buying-a-home")
    assert scrape_res["success"] is False
    assert scrape_res["status"] == 503
    assert scrape_res["markdown"] == ""

    assert unconfigured.map_urls_rich("https://www.ccpc.ie") == []
    assert unconfigured.search("Help to Buy Ireland") == []

    # 2. Live API errors in production for map/search must also fail closed
    configured = FirecrawlConnector(api_key="fc-live-prod-key")
    mock_client = MagicMock()
    mock_client.post.side_effect = RuntimeError("HTTP 502 Bad Gateway")
    configured.client = mock_client

    assert configured.map_urls_rich("https://www.ccpc.ie") == []
    assert configured.search("Help to Buy Ireland") == []


