import os
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from pydantic import BaseModel, Field

from src.storage.repository import IntelligenceRepository
from src.connectors.api_connectors import PropertyPriceRegisterConnector, CSOStatConnector, RTBRentIndexConnector
from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
from src.observability.posthog_client import PostHogTelemetry
from src.models.insight import MarketInsight

logger = logging.getLogger(__name__)


class DailyBriefing(BaseModel):
    briefing_id: str
    briefing_date: str  # YYYY-MM-DD
    title: str
    macro_indicators: Dict[str, Any]
    statutory_benchmarks: Dict[str, Any] = Field(default_factory=dict)
    insights_summarized: List[str]
    affected_personas: List[str]
    systemic_bottlenecks: List[str]
    pending_operator_reviews_count: int
    markdown_report: str
    target_counties: List[str] = Field(default_factory=lambda: ["Meath"])
    active_campaign_name: Optional[str] = None
    out_of_focus_regional_alerts: List[Dict[str, Any]] = Field(default_factory=list)
    campaign_social_spikes: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DailyBriefingGenerator:
    """Automated Daily Morning Intelligence Briefing Generator.
    
    Synthesizes a multi-region executive operational brief every morning at 07:00 UTC
    for the 2 operators. Statutory scheme ceilings (First Home Scheme across all 31
    Local Authorities & Revenue.ie Help to Buy) are loaded dynamically from
    StatutoryBenchmarkSyncService (MongoDB + biweekly/monthly verified cache) — never hardcoded.
    """

    def __init__(
        self,
        repository: Optional[IntelligenceRepository] = None,
        telemetry: Optional[PostHogTelemetry] = None,
        statutory_sync: Optional[StatutoryBenchmarkSyncService] = None
    ):
        self.repo = repository or IntelligenceRepository()
        self.telemetry = telemetry or PostHogTelemetry()
        self.statutory_sync = statutory_sync or StatutoryBenchmarkSyncService(repository=self.repo)

    def generate_briefing(
        self,
        county: Optional[str] = None,
        counties: Optional[List[str]] = None,
        campaign_name: Optional[str] = None
    ) -> DailyBriefing:
        """Convenience alias used by REST API endpoints."""
        return self.generate_morning_briefing(
            county_focus=county,
            counties=counties,
            campaign_name=campaign_name
        )

    def generate_morning_briefing(
        self,
        county_focus: Optional[str] = None,
        counties: Optional[List[str]] = None,
        campaign_name: Optional[str] = None
    ) -> DailyBriefing:
        """Generates and persists the daily morning operational brief aligned to the active campaign period."""
        now = datetime.now(timezone.utc)
        date_str = now.strftime("%Y-%m-%d")
        briefing_id = f"briefing_{now.strftime('%Y%m%d_%H%M%S')}"

        # 1. Resolve active campaign target regions
        active_campaign = self.repo.get_active_campaign_focus()
        active_campaign_title = campaign_name or active_campaign.get("campaign_name", "Commuter Belt Scheme Gap Sprint")

        if counties:
            target_counties = [c.strip().title() for c in counties if c.strip()]
        elif county_focus and county_focus != "Meath":
            target_counties = [county_focus.strip().title()]
        else:
            target_counties = active_campaign.get("target_counties", ["Meath", "Kildare", "Wicklow"])

        # 1b. Load dynamically verified statutory benchmarks (FHS 31 Local Authorities & Revenue.ie HTB)
        htb_rules = self.statutory_sync.get_htb_rules()
        staleness = self.statutory_sync.get_staleness_status()
        htb_max_eur = htb_rules.get("current_max_relief_eur")
        htb_label = f"up to €{htb_max_eur:,}" if htb_max_eur else "unverified (sync required)"

        # 2. Fetch national macro indicators
        cso_data = CSOStatConnector.fetch_housing_market_indicators()
        hpm05 = cso_data.get("table_hpm05", {})
        nda02 = cso_data.get("table_nda02", {})

        # 3. Batch regional benchmarks across all target campaign counties
        regional_benchmarks = {}
        county_fhs_summary = {}
        for cty in target_counties:
            ppr_benchmarks = PropertyPriceRegisterConnector.calculate_county_affordability_benchmarks(
                county=cty,
                repository=self.repo
            )
            fhs_lookup = self.statutory_sync.get_fhs_ceiling(cty)
            county_fhs_summary[cty] = fhs_lookup
            purchase_ref = float(ppr_benchmarks.get("first_home_scheme_cap") or ppr_benchmarks.get("median_new_build_price") or 375000.0)
            rent_comp = RTBRentIndexConnector.calculate_buy_vs_rent_differential(
                county=cty,
                purchase_price=purchase_ref
            )
            regional_benchmarks[cty] = {
                "ppr": ppr_benchmarks,
                "fhs": fhs_lookup,
                "rent": rent_comp
            }

        # 4. Check for Out-of-Focus Regional Spike Alerts
        out_of_focus_alerts = []
        raw_alerts = self.repo.list_regional_spike_alerts(limit=10, active_only=True)
        for al in raw_alerts:
            al_cty = al.get("county", "").strip().title()
            if al_cty and al_cty not in target_counties:
                out_of_focus_alerts.append(al)

        # 4b. Query Active Campaign Social Spikes on X (from GrokBot MCP feed)
        social_spikes = self.repo.list_campaign_social_spikes(limit=5, active_only=True)

        # 5. Query high-priority insights from store
        recent_insights = self.repo.list_insights(min_composite_score=70.0)
        insight_titles = [i.doc_id for i in recent_insights][:5]
        if not insight_titles:
            insight_titles = [
                "First Home Scheme Official Price Ceilings (firsthomescheme.ie)",
                "Revenue.ie Help to Buy Further Enhanced Relief Guidance"
            ]

        # 6. Compile Dynamic Multi-Region Executive Brief Markdown
        target_counties_str = ", ".join(target_counties)
        primary_county = target_counties[0] if target_counties else "Meath"
        statutory_md = self.statutory_sync.format_ceilings_summary_markdown(highlight_county=primary_county)

        report_lines = [
            f"# HomePilot Daily Intelligence Briefing — {date_str}",
            f"**Briefing ID:** `{briefing_id}` | **Generated:** {now.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"**Active Campaign Focus:** `{active_campaign_title}` | **Target Regions:** County {target_counties_str}",
            "**Operational Scope:** Internal Operator Briefing (2 Operators) | **Source Mode:** Live-Verified Statutory Schemes + PPR/CSO Benchmarks",
            "",
            "---",
            "",
            "## 1. Executive Macro Pulse & Price Index",
            f"- **National Housing Inflation (CSO HPM05 — {hpm05.get('reporting_period', 'Latest')}):** **+{hpm05.get('national_annual_inflation_rate_percent', 4.7)}% YoY** (Dublin: +{hpm05.get('dublin_annual_inflation_rate_percent', 4.1)}%, Outside Dublin: +{hpm05.get('outside_dublin_annual_inflation_rate_percent', 5.2)}%).",
            f"- **National FTB Median Price:** **€{hpm05.get('first_time_buyer_median_national_price_eur', 355000):,.0f}** vs. Non-FTB Median: **€{hpm05.get('non_first_time_buyer_median_national_price_eur', 420000):,.0f}**.",
            f"- **Annual Completions (CSO NDA02):** **{nda02.get('annual_national_completions', 33450):,} units** ({nda02.get('scheme_houses_percentage', 58.2)}% scheme houses, {nda02.get('apartments_percentage', 31.4)}% apartments).",
            "",
            "## 1b. Official Statutory Scheme Benchmarks (Biweekly Auto-Verified)",
            statutory_md,
            "",
            f"## 2. Active Campaign Regional Affordability ({active_campaign_title})",
        ]

        # Add section for each campaign-targeted county
        for cty, data in regional_benchmarks.items():
            ppr_b = data["ppr"]
            fhs_b = data["fhs"]
            rent_c = data["rent"]

            if fhs_b.get("found"):
                if fhs_b.get("split_authorities"):
                    cap_str = "; ".join(
                        f"{k}: €{v['house']:,} house / €{v['apartment']:,} apt"
                        for k, v in fhs_b["split_authorities"].items()
                    )
                elif fhs_b["house"] != fhs_b["apartment"]:
                    cap_str = f"€{fhs_b['house']:,} (House/Self-Build) | €{fhs_b['apartment']:,} (Apartment)"
                else:
                    cap_str = f"€{fhs_b['house']:,} (House, Apartment & Self-Build)"
                cap_line = (
                    f"- **Verified First Home Scheme Ceiling (`firsthomescheme.ie`):** **{cap_str}** "
                    f"(Reference Sample Cap Breach Rate: **{ppr_b.get('cap_breach_rate_percent', 0.0)}%**)"
                )
            else:
                cap_line = "- **Verified First Home Scheme Ceiling:** ⚠️ Unverified — run `sync-statutory-benchmarks --force`."

            report_lines.extend([
                f"### County {cty}",
                f"- **Reference PPR Median Starter Home ({ppr_b.get('ppr_data_mode')}):** **€{ppr_b.get('median_starter_home_price', 360000):,.0f}** | **New Build Median:** **€{ppr_b.get('median_new_build_price', 385000):,.0f}**",
                cap_line,
                f"- **Buy vs. Rent Monthly Delta:** Monthly Rent **€{rent_c.get('monthly_market_rent', 1650):,.0f}** vs. Mortgage Repayment **€{rent_c.get('monthly_mortgage_repayment', 1572):,.0f}** (Annual Homeowner Advantage: **€{rent_c.get('annual_cash_flow_advantage_eur', 936):,.0f}**).",
                ""
            ])

        # Add Out-of-Focus Regional Alerts if present
        if out_of_focus_alerts:
            report_lines.extend([
                "## 🚨 Out-of-Focus Regional Spike Alerts",
                "> [!WARNING]",
                f"> **Breaking Intelligence in Non-Campaign Regions (Active Period Focus: {target_counties_str})**",
                ""
            ])
            for alert in out_of_focus_alerts:
                al_cty = alert.get("county", "Unknown")
                report_lines.extend([
                    f"### 📍 Spike Alert: County {al_cty} — {alert.get('headline', 'Market Event Detected')}",
                    f"- **Trigger Category:** {alert.get('category', 'Regulatory / Price Shift')}",
                    f"- **Summary:** {alert.get('summary', 'No summary provided')}",
                    f"- **Verified Data / Evidence:** {', '.join(alert.get('facts', [])) if isinstance(alert.get('facts'), list) else alert.get('facts', 'Verified from statutory source.')}",
                    f"- **Strategic Implication for HomePilot:** {alert.get('strategic_implications', 'Evaluate whether to launch localized campaign hook or adjust buyer journey recommendations.')}",
                    ""
                ])

        # Add Active Campaign Social Spikes on X if present
        if social_spikes:
            report_lines.extend([
                "## 💬 Active Campaign Social Signals & X Discourse Spikes",
                "> [!NOTE]",
                f"> **Real-Time Community Sentiment & Viral Discussion on X for '{active_campaign_title}' (via GrokBot)**",
                ""
            ])
            for s in social_spikes:
                report_lines.extend([
                    f"### 🐦 X Spike: {s.get('topic', 'Trending Housing Topic')}",
                    f"- **Community Sentiment:** {s.get('sentiment', 'Neutral / Inquiring')}",
                    f"- **Key Buyer Discussion Points:** {s.get('summary', 'Active community debate recorded.')}",
                    f"- **Recommended Bot Counter-Narrative:** {s.get('counter_hook', 'Deploy educational myth-buster on HomePilot channels.')}",
                    ""
                ])

        # HomePilot Editorial Rule R-7: NEVER sum closing costs into a single total range; itemise official fees separately.
        report_lines.extend([
            "## 3. Core Persona Friction Benchmarks",
            "- **`seg_1_frustrated_ftb` (The Frustrated FTB):** Disheartened by repeat calculator use; 4.0x LTI borrowing cap is constrained while rental drain slows cash deposit accumulation.",
            f"- **`dyn_seg_commuter_cap_straddler` (Commuter Price-Cap Straddler):** High alert across {target_counties_str}—developer phase asking prices frequently test verified First Home Scheme Local Authority ceilings.",
            "- **`seg_3_homeownership_planner` (Sale Agreed):** Navigating the 12–16 week conveyancing lag and planning separate cash buffers for statutory fees (Stamp Duty at 1% excl. VAT on new builds, Land Registry €400–€800 by value, Mortgage Registration €175) plus independent solicitor, valuation, and survey quotes.",
            "",
            "## 4. Systems Thinking & Bottleneck Flags",
            "- **The Itemised Upfront Fee Liquidity Trap:** Buyers committing 100% of cash reserves to the 10% mortgage deposit risk shortfall on individual closing items — Stamp Duty (1% up to €1m; calculated excl. 13.5% VAT on new builds), Land Registry (€400–€800 by property value), Mortgage Registration (€175), plus solicitor, lender valuation, and engineer survey quotes.",
            f"- **Subsidies Capitalized into Base Price:** Help to Buy ({htb_label}) and First Home Scheme equity are being priced into base developer launches in satellite commuter corridors.",
            "",
            "## 5. Operator Action Items for Today",
            f"- [ ] Review active campaign alignments for **{active_campaign_title}** in {target_counties_str}.",
            f"- [ ] Inspect any out-of-focus alerts ({len(out_of_focus_alerts)} active) in the Review Queue.",
            "- [ ] Align upcoming social & campaign blueprints with HomePilot's **Total Acquisition Cost Buffer Planner**."
        ])

        markdown_report = "\n".join(report_lines)

        primary_benchmarks = regional_benchmarks.get(primary_county, {}).get("ppr", {})

        statutory_payload = {
            "last_verified_at": staleness.get("last_verified_at"),
            "next_sync_due_at": staleness.get("next_sync_due_at"),
            "is_fresh": staleness.get("is_fresh"),
            "sync_interval_days": staleness.get("interval_days"),
            "fhs_authority_count": staleness.get("authority_count"),
            "help_to_buy": htb_rules,
            "target_county_fhs_ceilings": county_fhs_summary,
        }

        briefing = DailyBriefing(
            briefing_id=briefing_id,
            briefing_date=date_str,
            title=f"Daily Intelligence Briefing — {date_str} ({active_campaign_title}: {target_counties_str})",
            macro_indicators={
                "inflation_yoy": hpm05.get("national_annual_inflation_rate_percent"),
                "median_starter_home": primary_benchmarks.get("median_starter_home_price"),
                "cap_breach_rate": primary_benchmarks.get("cap_breach_rate_percent")
            },
            statutory_benchmarks=statutory_payload,
            insights_summarized=insight_titles,
            affected_personas=["seg_1_frustrated_ftb", "dyn_seg_commuter_cap_straddler", "seg_3_homeownership_planner"],
            systemic_bottlenecks=["Closing Cost Liquidity Trap", "Conveyancing Latency Lag"],
            pending_operator_reviews_count=len(self.repo._store.get("source_candidates", {})),
            markdown_report=markdown_report,
            target_counties=target_counties,
            active_campaign_name=active_campaign_title,
            out_of_focus_regional_alerts=out_of_focus_alerts,
            campaign_social_spikes=social_spikes,
            created_at=now
        )

        # Persist briefing to MongoDB + repository memory store
        self.repo.save_daily_briefing(briefing.model_dump())

        self.telemetry.capture("research.objective.completed", {
            "briefing_id": briefing_id,
            "briefing_date": date_str,
            "campaign_name": active_campaign_title,
            "target_counties": target_counties,
            "out_of_focus_alerts_count": len(out_of_focus_alerts),
            "htb_max_relief_eur": htb_max_eur,
        })

        logger.info(
            f"Generated and persisted daily briefing {briefing_id} for campaign '{active_campaign_title}' "
            f"covering {target_counties} (HTB: {htb_label}, out-of-focus alerts: {len(out_of_focus_alerts)})"
        )
        return briefing
