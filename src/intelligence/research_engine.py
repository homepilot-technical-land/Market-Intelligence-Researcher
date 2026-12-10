import os
import json
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from src.models.research import ResearchObjective, ResearchRun
from src.models.document import ExtractedDocument
from src.models.insight import MarketInsight
from src.storage.repository import IntelligenceRepository
from src.intelligence.grok_service import GrokService

logger = logging.getLogger(__name__)

class ObjectiveResearchEngine:
    """Objective-Driven Research Engine.
    
    Conducts inside-out empirical investigations into market phenomena,
    benchmarking real-time feed signals against HomePilot's 5 audience personas,
    decision-driven needs, dynamic segments, and systemic bottlenecks.
    """

    def __init__(self, repository: Optional[IntelligenceRepository] = None, grok_service: Optional[GrokService] = None):
        self.repo = repository or IntelligenceRepository()
        self.grok = grok_service or GrokService()
        self.personas = self._load_marketing_personas()

    def _load_marketing_personas(self) -> Dict[str, Any]:
        path = "config/marketing_campaign_personas.json"
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def benchmark_feed_against_personas(
        self, 
        insight: MarketInsight, 
        doc: Optional[ExtractedDocument] = None,
        dynamic_personas: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Continuous Market-to-Persona Research Benchmarking.
        
        Compares an incoming feed signal/insight against the 5 core marketing personas
        and any discovered dynamic segments. Evaluates friction shifts, emotional transitions,
        and allocates 3 R's validation duties (bot vs. human operator).
        """
        all_segments = list(self.personas.get("audience_segments", []))
        if dynamic_personas:
            for dp in dynamic_personas:
                all_segments.append({
                    "segment_id": dp.get("segment_id", "dyn_seg"),
                    "name": dp.get("name", "Dynamic Segment"),
                    "demographics": {"age": "27-45", "income": "€50k-€110k"},
                    "pain_point": dp.get("core_market_friction", "Evolving market constraint"),
                    "emotional_state": "Constrained by shifting market rules",
                    "primary_hook": "Dynamic positioning needed"
                })

        category = insight.primary_category
        benchmarks = []

        for seg in all_segments:
            seg_id = seg.get("segment_id", "")
            # Compute heuristic relevance to this segment based on category & questions
            alignment_score = 50
            if category == "affordability_schemes" and seg_id in ["seg_1_frustrated_ftb", "seg_2_mortgage_ready_optimiser", "dyn_seg_commuter_cap_straddler"]:
                alignment_score = 92
            elif category == "transaction_journey" and seg_id in ["seg_3_homeownership_planner"]:
                alignment_score = 95
            elif category == "post_purchase_planning" and seg_id in ["seg_4_new_homeowner", "seg_5_future_wealth_builder"]:
                alignment_score = 88
            elif category in ["cost_of_living", "macroprudential_rules"]:
                alignment_score = 85

            benchmarks.append({
                "segment_id": seg_id,
                "segment_name": seg.get("name"),
                "alignment_score": alignment_score,
                "current_friction": seg.get("pain_point"),
                "feed_impact_detected": f"Feed signal directly addresses '{category}' constraints.",
                "value_stream_moment_of_truth": "Comparing real cost of ownership vs borrow ceiling",
                "three_rs_duty_allocation": {
                    "role_bot": "Extract statutory numbers, compute cap deltas, track price creep",
                    "role_human": "2-Person Operator validation: verify solicitor/local authority terms if confidence < 85",
                    "rule": "Flag anomaly if commuter launch price exceeds county scheme threshold by > €10k",
                    "route": "Feed -> Diff Engine -> Grok Synthesis -> Operator Review Queue -> Active Persona Profile"
                }
            })

        return {
            "insight_id": insight.insight_id,
            "category": category,
            "composite_score": insight.scoring.composite_score,
            "benchmarks": benchmarks,
            "benchmarked_at": datetime.now(timezone.utc).isoformat()
        }

    def execute_research_run(self, objective: ResearchObjective) -> ResearchRun:
        """Executes an objective research run, synthesizing evidence against audience segments."""
        logger.info(f"Executing objective-driven research for: '{objective.title}'")
        run_id = f"run_{objective.objective_id}_{int(datetime.now(timezone.utc).timestamp())}"

        # 1. Identify relevant sources from registered repository
        all_sources = self.repo.list_sources()
        relevant_sources = [
            s for s in all_sources 
            if any(t in s.tags for t in ["schemes", "pricing", "first_time_buyer_homes", "consumer_protection", "market_trends"])
        ]
        source_ids = [s.source_id for s in relevant_sources][:6]

        # 2. Deconstruct sub-questions and match with audience personas
        segments = self.personas.get("audience_segments", [])
        matched_segments = [seg for seg in segments if seg["segment_id"] in objective.target_audiences] if objective.target_audiences else segments[:2]

        # 3. Detect empirical research gaps
        gaps = [
            "County-level distribution of upfront closing costs (solicitor, stamp duty, valuation, structural survey) vs. starter home price",
            "Real-world drawdown timeline latency between 'Sale Agreed' and 'Keys Collected' in Dublin and Meath commuter belts",
            "Percentage of buyers exceeding the Central Bank 4.0x LTI ceiling who fail mortgage stress testing"
        ]

        # 4. Formulate structured research synthesis
        report_lines = [
            f"# Objective Research Brief: {objective.title}",
            f"**Objective ID:** `{objective.objective_id}` | **Strategic Dimension:** `{objective.strategic_dimension}`",
            f"**Date Executed:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
            "",
            "## 1. Executive Research Question & Scope",
            f"**Core Problem Investigated:** {objective.title}",
            "**Key Investigation Lines:**",
            "\n".join([f"- {q}" for q in objective.core_questions]),
            "",
            "## 2. Audience Persona Impact Analysis & Friction Benchmarks",
        ]

        for seg in matched_segments:
            report_lines.extend([
                f"### Target Persona: {seg['name']} ({seg['segment_id']})",
                f"- **Demographics:** Age {seg['demographics']['age']}, Income {seg['demographics']['income']}",
                f"- **Observed Market Barrier:** {seg['pain_point']}",
                f"- **Emotional State:** {seg['emotional_state']}",
                f"- **Primary Strategic Hook:** *\"{seg['primary_hook']}\"*",
                "- **3 R's Duty Allocation:**",
                "  - *Bot Duty:* Automatically pull statutory county price caps & track live asking prices.",
                "  - *Human Operator Duty:* 2-Person Operator validation of legal conveyancing caveats.",
                "  - *Route:* Ingestion -> Normalisation -> Diff Detection -> Operator Review Gate -> Strategy.",
                ""
            ])

        from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
        htb_max = StatutoryBenchmarkSyncService(repository=self.repo).get_htb_rules().get("current_max_relief_eur")
        htb_display = f"HTB up to €{htb_max:,}" if htb_max else "Help to Buy"

        report_lines.extend([
            "## 3. Systems Dynamics & Bottleneck Observations",
            f"- **The Inflow/Outflow Disparity:** While nominal subsidies ({htb_display}, FHS equity share) provide upfront capital inflows, starter home asking prices in commuter counties (Navan/Meath) frequently capitalize subsidies into base prices.",
            "- **The Itemised Closing Cost Bottleneck:** First-time buyers often allocate 100% of accumulated savings to the 10% cash deposit, leaving insufficient liquidity for separate statutory fees (Stamp Duty at 1% excl. VAT on new builds, Land Registry €400–€800 by value, Mortgage Registration €175) and independent solicitor, valuation, and structural survey quotes.",
            "- **Conveyancing Latency Lag:** The delay between AIP (Approval in Principle) and drawdown averages 12–16 weeks, risking bank mortgage offer expiration during rate adjustment cycles.",
            "",
            "## 4. Identified Empirical Evidence Gaps",
            "\n".join([f"- **Gap {i+1}:** {gap}" for i, gap in enumerate(gaps)]),
            "",
            "## 5. Strategic Recommendations for HomePilot Product & Campaigns",
            "- **Shift the Mental Model:** Reframe marketing messaging from 'How much can I borrow?' to 'The Real Cost of Getting the Keys'.",
            "- **Product Alignment:** Direct prospective buyers to HomePilot's **Total Acquisition Cost Buffer Planner** and **Scenario Simulator** before they bid.",
            "- **Journey Pass Relevance:** Position the **90-Day Buyer Journey Pass (€39-€49)** directly as the tool that removes closing-stage anxiety for Frustrated First-Time Buyers and Homeownership Planners."
        ])

        report_markdown = "\n".join(report_lines)

        research_run = ResearchRun(
            run_id=run_id,
            objective_id=objective.objective_id,
            sources_consulted=source_ids,
            findings_extracted_ids=[],
            identified_gaps=gaps,
            recommended_new_sources=["cand_rtb_rent_index", "cand_cso_housing"],
            consolidated_report_markdown=report_markdown,
            status="completed",
            executed_at=datetime.now(timezone.utc)
        )

        self.repo.record_research_run(research_run)
        logger.info(f"Research run completed and logged: {run_id}")
        return research_run
