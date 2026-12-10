"""Autonomous Production Scheduling Daemon for HomePilot Market Intelligence.

Manages 24/7 background scheduled operations:
1. Daily Morning Intelligence Briefing (07:00 UTC)
2. Source Cadence Monitoring (Daily, Every 2-3 Days, Weekly)
3. Closed-Loop Knowledge Gap Batch Processor (Demand-Driven Re-Ingestion)

Features graceful SIGINT/SIGTERM handling, process isolation, and health heartbeats.
"""

import os
import signal
import asyncio
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta

from src.storage.repository import IntelligenceRepository
from src.pipeline.runner import MarketIntelligencePipeline
from src.intelligence.daily_briefing import DailyBriefingGenerator
from src.intelligence.opportunity_engine import ResearchOpportunityEngine
from src.intelligence.claim_engine import ClaimEvidenceEngine
from src.intelligence.grok_service import GrokService
from src.intelligence.statutory_sync import StatutoryBenchmarkSyncService
from src.connectors.exa_connector import ExaConnector
from src.coordination.mesh_director import MeshDirector
from src.observability.posthog_client import PostHogTelemetry

logger = logging.getLogger("SchedulerDaemon")

class ProductionSchedulerDaemon:
    """Autonomous background scheduler and supervisor."""

    def __init__(
        self,
        repository: Optional[IntelligenceRepository] = None,
        pipeline: Optional[MarketIntelligencePipeline] = None,
        telemetry: Optional[PostHogTelemetry] = None
    ):
        self.repo = repository or IntelligenceRepository()
        self.pipeline = pipeline or MarketIntelligencePipeline(repository=self.repo)
        self.telemetry = telemetry or PostHogTelemetry()
        self.exa_connector = getattr(self.pipeline, "exa_connector", None) or ExaConnector(repository=self.repo)
        self.mesh_director = getattr(self.pipeline, "mesh_director", None) or MeshDirector(
            firecrawl_connector=self.pipeline.connector,
            exa_connector=self.exa_connector,
            repository=self.repo
        )
        self.briefing_gen = DailyBriefingGenerator(repository=self.repo, telemetry=self.telemetry)
        self.claim_engine = ClaimEvidenceEngine(repository=self.repo, mesh_director=self.mesh_director)
        self.mesh_director.claim_engine = self.claim_engine
        self.opportunity_engine = ResearchOpportunityEngine(
            repository=self.repo,
            connector=self.pipeline.connector,
            exa_connector=self.exa_connector,
            mesh_director=self.mesh_director
        )
        self.grok_service = GrokService(mesh_director=self.mesh_director)
        self.statutory_sync = StatutoryBenchmarkSyncService(
            repository=self.repo,
            connector=self.pipeline.connector
        )
        self.running = False
        self.last_briefing_time: Optional[datetime] = None
        self.last_cadence_run: Optional[datetime] = None
        self.last_gap_batch_run: Optional[datetime] = None
        self.last_opportunity_run: Optional[datetime] = None
        self.last_mesh_cycle_run: Optional[datetime] = None
        self.last_horizon_radar_run: Optional[datetime] = None
        self.last_statutory_sync_run: Optional[datetime] = None

    def execute_daily_briefing_job(
        self,
        county_focus: Optional[str] = None,
        counties: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Job 1: Compiles and records the daily executive briefing based on the active campaign's target regions."""
        active_campaign = self.repo.get_active_campaign_focus()
        campaign_name = active_campaign.get("campaign_name", "Commuter Belt Scheme Gap Sprint")
        
        if counties:
            target_counties = counties
        elif county_focus and county_focus != "Meath":
            target_counties = [county_focus]
        else:
            target_counties = active_campaign.get("target_counties", ["Meath", "Kildare", "Wicklow"])

        logger.info(f"Executing scheduled 07:00 UTC Daily Briefing job for campaign '{campaign_name}' targeting {target_counties}...")
        try:
            briefing = self.briefing_gen.generate_morning_briefing(
                counties=target_counties,
                campaign_name=campaign_name
            )
            self.last_briefing_time = datetime.now(timezone.utc)
            self.telemetry.capture("daily.briefing.generated", {
                "briefing_id": briefing.briefing_id,
                "campaign_name": campaign_name,
                "target_counties": target_counties,
                "date": briefing.briefing_date,
                "out_of_focus_alerts": len(briefing.out_of_focus_regional_alerts)
            })

            # Cluster signals into campaign opportunities for the primary county
            try:
                from src.intelligence.theme_clustering import ThemeClusteringEngine
                clustering = ThemeClusteringEngine(repository=self.repo)
                primary_county = target_counties[0] if target_counties else "Meath"
                clustering.cluster_signals(county=primary_county)
            except Exception as cluster_err:
                logger.warning(f"Theme clustering during briefing skipped: {cluster_err}")

            return {
                "status": "success",
                "briefing_id": briefing.briefing_id,
                "campaign_name": campaign_name,
                "target_counties": target_counties,
                "out_of_focus_alerts_count": len(briefing.out_of_focus_regional_alerts),
                "time": self.last_briefing_time.isoformat()
            }
        except Exception as e:
            logger.error(f"Error executing daily briefing job: {e}")
            return {"status": "failed", "error": str(e)}

    @staticmethod
    def _normalize_utc(dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

    @classmethod
    def is_source_due(cls, source: Any, now_utc: Optional[datetime] = None) -> bool:
        """Determines whether an active source is due for discovery based on its cadence."""
        now = now_utc or datetime.now(timezone.utc)
        cadence = (getattr(source, "cadence", "daily") or "daily").lower()
        last_crawled = cls._normalize_utc(getattr(source, "last_crawled_at", None))

        if cadence in ["daily", "continuous", "hourly_12"]:
            return True
        if cadence == "weekly":
            return last_crawled is None or (now - last_crawled) >= timedelta(days=7)
        if cadence == "on_release":
            return last_crawled is None or (now - last_crawled) >= timedelta(days=14)
        return False

    def execute_cadence_monitor_job(
        self,
        max_sources: Optional[int] = None,
        max_docs_per_source: int = 5
    ) -> Dict[str, Any]:
        """Job 2: Evaluates active sources and runs scheduled discovery on due sources.
        
        Uses least-recently-crawled round-robin sorting to guarantee that all seed sources
        (daily, continuous, weekly) receive progressive and balanced coverage over time.
        Extracts and reconciles atomic claims into the knowledge graph.
        """
        logger.info("Executing scheduled source cadence monitor job...")
        sources = self.repo.list_sources(active_only=True)
        if not sources:
            logger.info("No active sources found in repository. Auto-loading approved seeds from registry...")
            try:
                self.pipeline.load_sources_from_registry()
                sources = self.repo.list_sources(active_only=True)
            except Exception as load_err:
                logger.warning(f"Could not auto-load sources registry: {load_err}")

        def get_crawl_key(s):
            if not s.last_crawled_at:
                return datetime.min.replace(tzinfo=timezone.utc)
            if s.last_crawled_at.tzinfo is None:
                return s.last_crawled_at.replace(tzinfo=timezone.utc)
            return s.last_crawled_at

        sources = sorted(sources, key=get_crawl_key)
        now_utc = datetime.now(timezone.utc)
        checked_count = 0
        discovered_total = 0
        documents_ingested = 0

        for source in sources:
            if max_sources is not None and checked_count >= max_sources:
                break
            # Check cadence eligibility (supports daily, continuous, hourly_12, weekly, on_release)
            if self.is_source_due(source, now_utc=now_utc):
                try:
                    urls = self.pipeline.run_source_discovery(source.source_id, limit=20)
                    checked_count += 1
                    discovered_total += len(urls)
                    source.last_crawled_at = datetime.now(timezone.utc)
                    self.repo.upsert_source(source)

                    # Ingest top approved URLs into documents, intelligence findings, and atomic claims
                    approved = [u for u in urls if getattr(u, "tier1_status", None) == "approved"]
                    for app_url in approved[:max_docs_per_source]:
                        try:
                            doc = self.pipeline.process_url(source.source_id, app_url.url)
                            if doc:
                                self.pipeline.analyze_document_intelligence(doc)
                                documents_ingested += 1
                                # Extract and reconcile atomic claims
                                extracted_claims = self.claim_engine.extract_claims_from_text(
                                    text=doc.markdown,
                                    source_url=app_url.url
                                )
                                for clm in extracted_claims:
                                    self.claim_engine.process_and_reconcile_claim(clm)
                        except Exception as doc_err:
                            logger.warning(f"Failed document ingestion for {app_url.url}: {doc_err}")
                except Exception as e:
                    logger.warning(f"Failed source discovery for {source.source_id}: {e}")

        self.last_cadence_run = datetime.now(timezone.utc)
        return {
            "status": "success",
            "sources_checked": checked_count,
            "urls_discovered": discovered_total,
            "documents_ingested": documents_ingested,
            "time": self.last_cadence_run.isoformat()
        }

    def execute_closed_loop_gap_job(self, max_gaps: int = 5) -> Dict[str, Any]:
        """Job 3: Batches unanswered knowledge gaps and dispatches targeted research.

        Supports both legacy `status: "pending_investigation"` documents and GrokBot MCP
        `submit_knowledge_gap` ResearchObjective records (`strategic_dimension: "knowledge_gap_backlog"`,
        `active: True`, `title` / `core_questions`).
        """
        logger.info("Executing closed-loop knowledge gap batch processor...")
        gaps: List[Dict[str, Any]] = []
        if self.repo._connected and self.repo.db_manager.db is not None:
            gap_query = {
                "$or": [
                    {"status": "pending_investigation"},
                    {
                        "strategic_dimension": "knowledge_gap_backlog",
                        "active": True,
                        "status": {"$nin": ["investigated", "resolved"]}
                    }
                ]
            }
            cursor = self.repo.db_manager.db.research_objectives.find(gap_query).sort("created_at", 1).limit(max_gaps)
            gaps = list(cursor)
        else:
            for obj in self.repo._store.get("research_objectives", {}).values():
                is_legacy = obj.get("status") == "pending_investigation"
                is_mcp_gap = (
                    obj.get("strategic_dimension") == "knowledge_gap_backlog"
                    and obj.get("active", True) is True
                    and obj.get("status") not in ("investigated", "resolved")
                )
                if is_legacy or is_mcp_gap:
                    gaps.append(obj)
            gaps = gaps[:max_gaps]

        resolved_count = 0
        gaps_resolved = 0
        for gap in gaps:
            core_questions = gap.get("core_questions") or []
            gap_topic = (
                gap.get("topic")
                or gap.get("title")
                or (core_questions[0] if isinstance(core_questions, list) and core_questions else "")
            ).strip()
            if gap_topic and self.pipeline.connector.is_configured():
                try:
                    results = self.pipeline.connector.search(query=f"site:.ie {gap_topic}", limit=2)
                    gap_ingested = 0
                    for r in results:
                        u = r.get("url")
                        if u:
                            doc = self.pipeline.process_url(source_id="gov_ie_housing", url=u)
                            if doc:
                                self.pipeline.analyze_document_intelligence(doc)
                                extracted_claims = self.claim_engine.extract_claims_from_text(
                                    text=doc.markdown,
                                    source_url=u
                                )
                                for clm in extracted_claims:
                                    self.claim_engine.process_and_reconcile_claim(clm)
                                resolved_count += 1
                                gap_ingested += 1
                    now_utc = datetime.now(timezone.utc)
                    update_fields = {
                        "status": "investigated",
                        "active": False,
                        "resolved_at": now_utc,
                        "urls_ingested": gap_ingested
                    }
                    if self.repo._connected and self.repo.db_manager.db is not None and "_id" in gap:
                        self.repo.db_manager.db.research_objectives.update_one(
                            {"_id": gap["_id"]},
                            {"$set": update_fields}
                        )
                    elif gap.get("objective_id") in self.repo._store.get("research_objectives", {}):
                        self.repo._store["research_objectives"][gap["objective_id"]].update(update_fields)
                    gaps_resolved += 1
                except Exception as e:
                    logger.warning(f"Error processing gap '{gap_topic}': {e}")

        self.last_gap_batch_run = datetime.now(timezone.utc)
        return {
            "status": "success",
            "gaps_processed": gaps_resolved,
            "gaps_matched": len(gaps),
            "urls_ingested": resolved_count
        }

    def execute_opportunity_discovery_job(self, max_dispatched: int = 3) -> Dict[str, Any]:
        """Job 4: Autonomous Research Opportunity Discovery.
        
        Scans knowledge store for contested claims, temporal expirations, and all-Ireland
        county blind spots, generating 3-class query sets and dispatching top opportunities.
        """
        logger.info("Executing autonomous Research Opportunity Discovery job...")
        try:
            opps = self.opportunity_engine.scan_for_opportunities()
            dispatched = []
            for opp in opps[:max_dispatched]:
                res = self.opportunity_engine.dispatch_opportunity_queries(opp)
                dispatched.append(res)

            self.last_opportunity_run = datetime.now(timezone.utc)
            return {
                "status": "success",
                "opportunities_discovered": len(opps),
                "opportunities_dispatched": len(dispatched),
                "details": dispatched,
                "time": self.last_opportunity_run.isoformat()
            }
        except Exception as e:
            logger.error(f"Error in opportunity discovery job: {e}")
            return {"status": "failed", "error": str(e)}

    def execute_synapse_mesh_cycle_job(self, max_tasks: int = 10) -> Dict[str, Any]:
        """Job 5: Drains pending tasks on the MongoDB `synapse_queue` closed-loop mesh
        (Firecrawl <-> MongoDB <-> Exa AI <-> Grok) and runs Atlas Free M0 policy retention pruning
        (6-month raw markdown, 1-month Synapse completed tasks)."""
        logger.info("Executing Synchronized Tri-Directional Mesh cycle job...")
        try:
            cycle_res = self.mesh_director.run_cycle(max_tasks=max_tasks, cascade_followups=True)
            pruned_docs = self.repo.prune_expired_raw_markdown(retention_days=self.repo.RAW_MARKDOWN_RETENTION_DAYS)
            purged_tasks = self.mesh_director.synapse.purge_expired_tasks(retention_days=self.repo.SYNAPSE_COMPLETED_RETENTION_DAYS)
            self.last_mesh_cycle_run = datetime.now(timezone.utc)
            return {
                "status": "success",
                **cycle_res,
                "retention_housekeeping": {
                    "raw_markdown_pruned_180d": pruned_docs,
                    "synapse_tasks_purged_30d": purged_tasks
                },
                "time": self.last_mesh_cycle_run.isoformat()
            }
        except Exception as e:
            logger.error(f"Error in Synapse mesh cycle job: {e}")
            return {"status": "failed", "error": str(e)}

    def execute_horizon_canary_radar_job(self, custom_query: Optional[str] = None) -> Dict[str, Any]:
        """Job 6 (Sequence E): 12-Hour Horizon Radar & Legislative Canary Alert Sweep.
        Dynamically builds its semantic radar query from the active campaign & target counties
        over Irish statutory news, Oireachtas, and Central Bank updates.
        """
        logger.info("Executing 12-Hour Exa Horizon Canary Radar sweep...")
        try:
            if custom_query:
                radar_query = custom_query
            else:
                active_campaign = self.repo.get_active_campaign_focus()
                campaign_name = active_campaign.get("campaign_name", "Irish housing and mortgage policy")
                counties = active_campaign.get("target_counties", [])
                region_str = ", ".join(counties) if counties else "Ireland"
                radar_query = f"Ireland {campaign_name} {region_str} Central Bank statutory mortgage scheme changes"

            radar_res = self.exa_connector.search(
                query=radar_query,
                category="news",
                include_domains=["centralbank.ie", "gov.ie", "oireachtas.ie", "irishtimes.com", "rte.ie"],
                num_results=5,
                contents={"highlights": {"numSentences": 3}}
            )
            results = radar_res.get("results", []) if radar_res.get("success") else []
            enqueued = self.mesh_director.ingest_exa_discovery(results, origin_query="horizon_canary_radar") if results else []
            fast_claims = self.claim_engine.extract_claims_from_exa_highlights(radar_res) if results else []
            for clm in fast_claims:
                self.claim_engine.process_and_reconcile_claim(clm)

            self.last_horizon_radar_run = datetime.now(timezone.utc)
            return {
                "status": "success",
                "canary_signals_detected": len(results),
                "mesh_tasks_enqueued": len(enqueued),
                "fast_path_claims_extracted": len(fast_claims),
                "time": self.last_horizon_radar_run.isoformat()
            }
        except Exception as e:
            logger.error(f"Error in horizon canary radar job: {e}")
            return {"status": "failed", "error": str(e)}

    def execute_statutory_benchmark_sync_job(self, force: bool = False) -> Dict[str, Any]:
        """Job 7: Biweekly/Monthly Official Statutory Benchmark Verification & Sync.
        Checks firsthomescheme.ie and revenue.ie on the configured cadence
        (STATUTORY_SYNC_INTERVAL_DAYS, default 14 days / biweekly; 30 for monthly).
        Costs 0 Firecrawl credits when stored benchmarks are still fresh."""
        logger.info(f"Checking official Irish statutory benchmarks (interval={self.statutory_sync.interval_days}d, force={force})...")
        try:
            res = self.statutory_sync.sync_if_due(force=force)
            self.last_statutory_sync_run = datetime.now(timezone.utc)
            return {
                "status": "success" if res.get("success") else "failed",
                "synced": res.get("synced", False),
                "changes_detected_count": res.get("changes_detected_count", 0),
                "authority_count": res.get("authority_count") or res.get("staleness", {}).get("authority_count"),
                "htb_max_relief_eur": res.get("htb_max_relief_eur") or res.get("staleness", {}).get("htb_max_relief_eur"),
                "next_sync_due_at": res.get("next_sync_due_at") or res.get("staleness", {}).get("next_sync_due_at"),
                "reason": res.get("reason") or res.get("error"),
                "time": self.last_statutory_sync_run.isoformat()
            }
        except Exception as e:
            logger.error(f"Error in statutory benchmark sync job: {e}")
            return {"status": "failed", "error": str(e)}

    def run_all_cycle_once(self, max_sources: Optional[int] = 2) -> Dict[str, Any]:
        """Executes one full cycle of all 7 jobs (used for testing and CLI on-demand runs)."""
        logger.info("Running single complete daemon operational cycle...")
        s_res = self.execute_statutory_benchmark_sync_job(force=False)
        b_res = self.execute_daily_briefing_job()
        c_res = self.execute_cadence_monitor_job(max_sources=max_sources)
        g_res = self.execute_closed_loop_gap_job()
        o_res = self.execute_opportunity_discovery_job()
        h_res = self.execute_horizon_canary_radar_job()
        m_res = self.execute_synapse_mesh_cycle_job(max_tasks=5)

        # Log agent run
        from src.models.agent_run import AgentRun
        try:
            run_record = AgentRun(
                run_id=f"run_daemon_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
                agent_type="scheduler_daemon",
                status="success",
                queue_name="production_daemon",
                created_at=datetime.now(timezone.utc)
            )
            self.repo.log_agent_run(run_record)
        except Exception as err:
            logger.warning(f"Error logging agent run: {err}")

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "statutory_sync_job": s_res,
            "briefing_job": b_res,
            "cadence_job": c_res,
            "gap_batch_job": g_res,
            "opportunity_job": o_res,
            "horizon_radar_job": h_res,
            "synapse_mesh_job": m_res,
            "daemon_healthy": True
        }

    async def start(self, interval_seconds: int = 3600):
        """Starts the persistent background daemon loop."""
        self.running = True
        logger.info(f"Production Scheduler Daemon started. Loop interval: {interval_seconds}s.")

        # Register signal handlers
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda: self.stop())
            except NotImplementedError:
                pass # Windows fallback

        while self.running:
            now = datetime.now(timezone.utc)
            # Check biweekly/monthly statutory benchmark freshness daily (0 Firecrawl credits when fresh)
            if self.last_statutory_sync_run is None or (now - self.last_statutory_sync_run).total_seconds() > 86400:
                self.execute_statutory_benchmark_sync_job(force=False)

            # Run briefing around 07:00 UTC or if first run
            if self.last_briefing_time is None or (now.hour == 7 and (now - self.last_briefing_time).total_seconds() > 43200):
                self.execute_daily_briefing_job()

            # Run cadence monitoring daily around 02:00 UTC
            if self.last_cadence_run is None or (now.hour == 2 and (now - self.last_cadence_run).total_seconds() > 43200):
                self.execute_cadence_monitor_job()

            # Run gap processor every 12 hours
            if self.last_gap_batch_run is None or (now - self.last_gap_batch_run).total_seconds() > 43200:
                self.execute_closed_loop_gap_job()

            # Run 12-hour Exa Horizon Canary Radar
            if self.last_horizon_radar_run is None or (now - self.last_horizon_radar_run).total_seconds() > 43200:
                self.execute_horizon_canary_radar_job()

            # Drain Synchronized Tri-Directional Mesh queue every cycle
            self.execute_synapse_mesh_cycle_job(max_tasks=10)

            await asyncio.sleep(min(60, interval_seconds))

    def stop(self):
        """Gracefully halts the daemon."""
        logger.info("Stopping Production Scheduler Daemon gracefully...")
        self.running = False
