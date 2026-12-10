import re
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone, timedelta
from src.storage.mongo_client import MongoDBManager
from src.storage.atlas_optimizer import AtlasM0Optimizer, InProcessReadCache
from src.models import (
    IntelligenceSource,
    SourceCandidate,
    DiscoveredURL,
    ExtractedDocument,
    ContentChange,
    SourceEvidence,
    MarketInsight,
    ResearchObjective,
    ResearchRun,
    CampaignOpportunity,
    GeneratedAsset,
    AgentRun,
    AudiencePersona,
    CanonicalEntity,
    KnowledgeRelationship,
    AtomicClaim,
    ResearchOpportunity
)

logger = logging.getLogger(__name__)

class IntelligenceRepository:
    """Unified repository supporting all 21 collections across MongoDB Atlas Free M0 and memory fallback."""

    RAW_MARKDOWN_RETENTION_DAYS = 180      # 6 months
    SYNAPSE_COMPLETED_RETENTION_DAYS = 30  # 1 month
    OPERATIONAL_LOGS_RETENTION_DAYS = 90   # 3 months (aligned with policy, terms & conditions)
    EXA_CACHE_RETENTION_DAYS = 7
    ATLAS_M0_WARNING_WATERMARK_MB = 410    # 80% of 512 MB Free M0 cap

    def __init__(self, db_manager: Optional[MongoDBManager] = None):
        self.db_manager = db_manager or MongoDBManager()
        self._connected = self.db_manager.connect()
        if self._connected:
            self.db_manager.initialize_indexes()

        self._store: Dict[str, Dict[str, Any]] = {
            c: {} for c in MongoDBManager.COLLECTIONS
        }
        self.read_cache = InProcessReadCache(default_ttl_seconds=300)
        self._atlas_compression_stats: Dict[str, int] = {
            "documents_compressed": 0,
            "bytes_saved": 0
        }

    # --- 1. sources ---
    def upsert_source(self, source: IntelligenceSource) -> bool:
        data = source.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.sources.update_one({"source_id": source.source_id}, {"$set": data}, upsert=True)
        self._store["sources"][source.source_id] = data
        return True

    def get_source(self, source_id: str) -> Optional[IntelligenceSource]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.sources.find_one({"source_id": source_id})
            if doc:
                doc.pop("_id", None)
                return IntelligenceSource(**doc)
        data = self._store["sources"].get(source_id)
        return IntelligenceSource(**data) if data else None

    def list_sources(self, active_only: bool = True) -> List[IntelligenceSource]:
        if self._connected and self.db_manager.db is not None:
            query = {"active": True} if active_only else {}
            cursor = self.db_manager.db.sources.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(IntelligenceSource(**doc))
            return results
        return [IntelligenceSource(**v) for v in self._store["sources"].values() if not active_only or v.get("active", True)]

    # --- 2. source_candidates ---
    def add_candidate_source(self, candidate: SourceCandidate) -> bool:
        data = candidate.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.source_candidates.update_one({"candidate_id": candidate.candidate_id}, {"$set": data}, upsert=True)
        self._store["source_candidates"][candidate.candidate_id] = data
        return True

    def list_candidate_sources(self, status: str = "pending_approval") -> List[SourceCandidate]:
        if self._connected and self.db_manager.db is not None:
            cursor = self.db_manager.db.source_candidates.find({"review_status": status})
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(SourceCandidate(**doc))
            return results
        return [SourceCandidate(**v) for v in self._store["source_candidates"].values() if v.get("review_status") == status]

    # --- 3. discovered_urls ---
    def upsert_url(self, url_item: DiscoveredURL) -> bool:
        data = url_item.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.discovered_urls.update_one({"url_hash": url_item.url_hash}, {"$set": data}, upsert=True)
        self._store["discovered_urls"][url_item.url_hash] = data
        return True

    # --- 4 & 5. documents & document_versions (Atlas M0 Compression + Policy Retention) ---
    def save_document(self, doc: ExtractedDocument) -> bool:
        data = doc.model_dump()
        now_utc = datetime.now(timezone.utc)
        # Atlas Free M0 optimization: compress markdown bodies >10KB before persisting
        compressed_payload = AtlasM0Optimizer.prepare_content_for_storage(doc.markdown)
        storage_data = dict(data)
        if compressed_payload["is_compressed"]:
            storage_data["markdown"] = compressed_payload["content"]
            storage_data["markdown_compressed"] = True
            self._atlas_compression_stats["documents_compressed"] += 1
            self._atlas_compression_stats["bytes_saved"] += max(
                0, compressed_payload["original_bytes"] - compressed_payload["stored_bytes"]
            )
        else:
            storage_data["markdown_compressed"] = False

        # Rule 2: Track 6-month (180-day) raw markdown body retention window while keeping url+hash permanent
        storage_data["markdown_pruned"] = False
        storage_data["markdown_expires_at"] = now_utc + timedelta(days=self.RAW_MARKDOWN_RETENTION_DAYS)

        # Rule 1: Eliminate double-storing full markdown in document_versions (metadata & hash lineage only)
        version_record = {
            "version_id": f"{doc.doc_id}_v{doc.version}",
            "doc_id": doc.doc_id,
            "url": doc.url,
            "version": doc.version,
            "content_hash": doc.content_hash,
            "markdown_bytes": compressed_payload["original_bytes"],
            "stored_bytes": compressed_payload["stored_bytes"],
            "markdown_compressed": storage_data["markdown_compressed"],
            "recorded_at": now_utc
        }

        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.documents.update_one({"doc_id": doc.doc_id}, {"$set": storage_data}, upsert=True)
            self.db_manager.db.document_versions.update_one(
                {"version_id": version_record["version_id"]},
                {"$set": version_record},
                upsert=True
            )
        self._store["documents"][doc.doc_id] = storage_data
        self._store["document_versions"][version_record["version_id"]] = version_record
        return True

    def prune_expired_raw_markdown(
        self,
        retention_days: Optional[int] = None,
        reference_time: Optional[datetime] = None
    ) -> int:
        """Rule 2 (6-Month Raw Markdown Retention):
        Strips raw markdown bodies older than `retention_days` (default 180 days / 6 months)
        while permanently preserving doc_id, url, title, and SHA-256 content_hash for CAS deduplication.
        """
        now_utc = reference_time or datetime.now(timezone.utc)
        days = retention_days if retention_days is not None else self.RAW_MARKDOWN_RETENTION_DAYS
        cutoff = now_utc - timedelta(days=days)
        pruned_count = 0

        if self._connected and self.db_manager.db is not None:
            res = self.db_manager.db.documents.update_many(
                {
                    "markdown_pruned": {"$ne": True},
                    "$or": [
                        {"markdown_expires_at": {"$lte": now_utc}},
                        {"retrieved_at": {"$lte": cutoff}}
                    ]
                },
                {"$set": {"markdown": "", "markdown_compressed": False, "markdown_pruned": True, "pruned_at": now_utc}}
            )
            pruned_count += res.modified_count

        for doc_id, doc_dict in self._store.get("documents", {}).items():
            if doc_dict.get("markdown_pruned"):
                continue
            exp_at = doc_dict.get("markdown_expires_at")
            ret_at = doc_dict.get("retrieved_at")
            is_expired = False
            if isinstance(exp_at, datetime):
                exp_aware = exp_at if exp_at.tzinfo else exp_at.replace(tzinfo=timezone.utc)
                if exp_aware <= now_utc:
                    is_expired = True
            if not is_expired and isinstance(ret_at, datetime):
                ret_aware = ret_at if ret_at.tzinfo else ret_at.replace(tzinfo=timezone.utc)
                if ret_aware <= cutoff:
                    is_expired = True
            if is_expired:
                doc_dict["markdown"] = ""
                doc_dict["markdown_compressed"] = False
                doc_dict["markdown_pruned"] = True
                doc_dict["pruned_at"] = now_utc
                if not self._connected:
                    pruned_count += 1

        return pruned_count

    def _hydrate_document(self, doc_dict: Dict[str, Any]) -> ExtractedDocument:
        hydrated = dict(doc_dict)
        hydrated.pop("_id", None)
        is_compressed = hydrated.pop("markdown_compressed", False)
        hydrated.pop("markdown_pruned", None)
        hydrated.pop("markdown_expires_at", None)
        hydrated.pop("pruned_at", None)
        if is_compressed:
            hydrated["markdown"] = AtlasM0Optimizer.restore_content_from_storage({
                "content": hydrated.get("markdown", ""),
                "is_compressed": True
            })
        return ExtractedDocument(**hydrated)

    def get_document(self, doc_id: str) -> Optional[ExtractedDocument]:
        """Retrieves an extracted document by doc_id, hydrating compressed markdown."""
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.documents.find_one({"doc_id": doc_id})
            if doc:
                return self._hydrate_document(doc)
        data = self._store["documents"].get(doc_id)
        return self._hydrate_document(data) if data else None

    def get_latest_document_by_url(self, url: str) -> Optional[ExtractedDocument]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.documents.find_one({"url": url, "is_active": True}, sort=[("version", -1)])
            if doc:
                return self._hydrate_document(doc)
        matches = [
            self._hydrate_document(v)
            for v in self._store["documents"].values()
            if v.get("url") == url and v.get("is_active", True)
        ]
        if matches:
            matches.sort(key=lambda x: x.version, reverse=True)
            return matches[0]
        return None

    # --- 6. change_events ---
    def record_change(self, change: ContentChange) -> bool:
        data = change.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.change_events.insert_one(data)
        self._store["change_events"][change.change_id] = data
        return True

    # --- 7 & 8. research_objectives & research_runs ---
    def save_research_objective(self, obj: ResearchObjective) -> bool:
        data = obj.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.research_objectives.update_one({"objective_id": obj.objective_id}, {"$set": data}, upsert=True)
        self._store["research_objectives"][obj.objective_id] = data
        return True

    def get_research_objective(self, objective_id: str) -> Optional[ResearchObjective]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.research_objectives.find_one({"objective_id": objective_id})
            if doc:
                doc.pop("_id", None)
                return ResearchObjective(**doc)
        data = self._store["research_objectives"].get(objective_id)
        return ResearchObjective(**data) if data else None

    def list_research_objectives(
        self,
        limit: int = 20,
        active_only: bool = False
    ) -> List[ResearchObjective]:
        """Lists research objectives / knowledge gaps sorted newest-first."""
        if self._connected and self.db_manager.db is not None:
            query = {"active": True} if active_only else {}
            cursor = self.db_manager.db.research_objectives.find(query).sort("_id", -1).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                try:
                    results.append(ResearchObjective(**doc))
                except Exception as e:
                    logger.warning(f"Skipping malformed research_objective document: {e}")
            return results
        items = list(reversed(list(self._store["research_objectives"].values())))
        if active_only:
            items = [i for i in items if i.get("active", True)]
        return [ResearchObjective(**v) for v in items[:limit]]

    def record_research_run(self, run: ResearchRun) -> bool:
        data = run.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.research_runs.insert_one(data)
        self._store["research_runs"][run.run_id] = data
        return True

    # --- 9. intelligence_findings ---
    def save_insight(self, insight: MarketInsight) -> bool:
        data = insight.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.intelligence_findings.update_one({"insight_id": insight.insight_id}, {"$set": data}, upsert=True)
        self._store["intelligence_findings"][insight.insight_id] = data
        return True

    def record_insight(self, insight: MarketInsight) -> bool:
        return self.save_insight(insight)

    def get_insight(self, insight_id: str) -> Optional[MarketInsight]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.intelligence_findings.find_one({"insight_id": insight_id})
            if doc:
                doc.pop("_id", None)
                return MarketInsight(**doc)
        data = self._store["intelligence_findings"].get(insight_id)
        return MarketInsight(**data) if data else None

    def list_insights(self, min_composite_score: float = 0.0) -> List[MarketInsight]:
        if self._connected and self.db_manager.db is not None:
            query = {"scoring.composite_score": {"$gte": min_composite_score}} if min_composite_score > 0 else {}
            cursor = self.db_manager.db.intelligence_findings.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(MarketInsight(**doc))
            return results
        return [
            MarketInsight(**v) for v in self._store["intelligence_findings"].values()
            if v.get("scoring", {}).get("composite_score", 0.0) >= min_composite_score
        ]

    # --- 10. evidence_records ---
    def add_evidence(self, evidence: SourceEvidence) -> bool:
        data = evidence.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.evidence_records.update_one(
                {"evidence_id": evidence.evidence_id},
                {"$set": data},
                upsert=True
            )
        self._store["evidence_records"][evidence.evidence_id] = data
        return True

    def get_evidence(self, evidence_id: str) -> Optional[SourceEvidence]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.evidence_records.find_one({"evidence_id": evidence_id})
            if doc:
                doc.pop("_id", None)
                return SourceEvidence(**doc)
        data = self._store["evidence_records"].get(evidence_id)
        return SourceEvidence(**data) if data else None

    def list_evidence(self, limit: int = 100) -> List[SourceEvidence]:
        """Lists evidence records newest-first so newly written records appear immediately."""
        if self._connected and self.db_manager.db is not None:
            cursor = self.db_manager.db.evidence_records.find().sort("_id", -1).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(SourceEvidence(**doc))
            return results
        items = list(reversed(list(self._store["evidence_records"].values())))
        return [SourceEvidence(**v) for v in items[:limit]]

    def search_evidence(self, query: str, limit: int = 5) -> List[SourceEvidence]:
        """Searches evidence_records by tokenized query matching across claim, verbatim_quote,
        doc_id, source_url, and evidence_id. Ranks by relevance + recency and deduplicates
        identical claims. Returns [] when no records match a non-empty query."""
        raw_query = (query or "").strip()
        if not raw_query:
            return self.list_evidence(limit=limit)

        stop_words = {
            "the", "and", "for", "of", "in", "to", "a", "an", "is", "are", "was", "were",
            "on", "with", "about", "what", "how", "when", "where", "who", "do", "does",
            "ireland", "irish", "by", "at", "from", "or", "as", "be", "it", "this", "that"
        }
        raw_tokens = re.findall(r"[a-z0-9_€]+", raw_query.lower())
        tokens = [t for t in raw_tokens if len(t) >= 2 and t not in stop_words]
        if not tokens:
            tokens = [t for t in raw_tokens if len(t) >= 2]
        if not tokens:
            return self.list_evidence(limit=limit)

        candidates: List[Dict[str, Any]] = []
        if self._connected and self.db_manager.db is not None:
            or_clauses = []
            for tok in tokens[:8]:
                escaped = re.escape(tok)
                for field in ("claim", "verbatim_quote", "doc_id", "source_url", "evidence_id"):
                    or_clauses.append({field: {"$regex": escaped, "$options": "i"}})
            cursor = (
                self.db_manager.db.evidence_records
                .find({"$or": or_clauses})
                .sort("_id", -1)
                .limit(max(limit * 10, 50))
            )
            for doc in cursor:
                doc.pop("_id", None)
                candidates.append(doc)
        else:
            candidates = list(reversed(list(self._store["evidence_records"].values())))

        phrase_lower = raw_query.lower()
        scored: List[tuple] = []
        seen_signatures = set()

        for recency_idx, doc in enumerate(candidates):
            haystack = " ".join([
                str(doc.get("evidence_id", "")),
                str(doc.get("doc_id", "")),
                str(doc.get("claim", "")),
                str(doc.get("verbatim_quote", "")),
                str(doc.get("source_url", "")),
            ]).lower()

            matched_tokens = sum(1 for tok in tokens if tok in haystack)
            if matched_tokens == 0:
                continue

            # Deduplicate identical seeded records (same doc_id + claim + verbatim_quote)
            sig = (
                str(doc.get("doc_id", "")).strip().lower(),
                str(doc.get("claim", "")).strip().lower(),
                str(doc.get("verbatim_quote", "")).strip().lower(),
            )
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)

            score = matched_tokens * 3.0
            if phrase_lower in haystack:
                score += 10.0
            if any(tok == str(doc.get("doc_id", "")).lower() or tok == str(doc.get("evidence_id", "")).lower() for tok in tokens):
                score += 15.0
            # Tie-break toward newer records (smaller recency_idx)
            recency_bonus = max(0.0, 1.0 - (recency_idx * 0.01))
            scored.append((score + recency_bonus, doc))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [SourceEvidence(**doc) for _, doc in scored[:limit]]

    # --- 11. campaign_opportunities ---
    def save_campaign(self, campaign: CampaignOpportunity) -> bool:
        data = campaign.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.campaign_opportunities.update_one({"campaign_id": campaign.campaign_id}, {"$set": data}, upsert=True)
        self._store["campaign_opportunities"][campaign.campaign_id] = data
        return True

    def get_campaign(self, campaign_id: str) -> Optional[CampaignOpportunity]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.campaign_opportunities.find_one({"campaign_id": campaign_id})
            if doc:
                doc.pop("_id", None)
                return CampaignOpportunity(**doc)
        data = self._store["campaign_opportunities"].get(campaign_id)
        return CampaignOpportunity(**data) if data else None

    def list_campaigns(self, status: Optional[str] = None) -> List[CampaignOpportunity]:
        if self._connected and self.db_manager.db is not None:
            query = {"status": status} if status else {}
            cursor = self.db_manager.db.campaign_opportunities.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(CampaignOpportunity(**doc))
            return results
        return [
            CampaignOpportunity(**v) for v in self._store["campaign_opportunities"].values()
            if not status or v.get("status") == status
        ]

    # --- 12. content_assets ---
    def save_asset(self, asset: GeneratedAsset) -> bool:
        data = asset.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.content_assets.update_one({"asset_id": asset.asset_id}, {"$set": data}, upsert=True)
        self._store["content_assets"][asset.asset_id] = data
        return True

    def get_asset(self, asset_id: str) -> Optional[GeneratedAsset]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.content_assets.find_one({"asset_id": asset_id})
            if doc:
                doc.pop("_id", None)
                return GeneratedAsset(**doc)
        data = self._store["content_assets"].get(asset_id)
        return GeneratedAsset(**data) if data else None

    def list_assets(self, review_statuses: Optional[List[str]] = None) -> List[GeneratedAsset]:
        if self._connected and self.db_manager.db is not None:
            query = {"review_status": {"$in": review_statuses}} if review_statuses else {}
            cursor = self.db_manager.db.content_assets.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(GeneratedAsset(**doc))
            return results
        return [
            GeneratedAsset(**v) for v in self._store["content_assets"].values()
            if not review_statuses or v.get("review_status") in review_statuses
        ]

    # --- 13. agent_runs ---
    def log_agent_run(self, run: AgentRun) -> bool:
        data = run.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.agent_runs.insert_one(data)
        self._store["agent_runs"][run.run_id] = data
        return True

    # --- 14. audience_personas ---
    def upsert_persona(self, persona: AudiencePersona) -> bool:
        data = persona.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.audience_personas.update_one({"segment_id": persona.segment_id}, {"$set": data}, upsert=True)
        self._store["audience_personas"][persona.segment_id] = data
        return True

    def get_persona(self, segment_id: str) -> Optional[AudiencePersona]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.audience_personas.find_one({"segment_id": segment_id})
            if doc:
                doc.pop("_id", None)
                return AudiencePersona(**doc)
        data = self._store["audience_personas"].get(segment_id)
        return AudiencePersona(**data) if data else None

    def list_personas(self, active_only: bool = True) -> List[AudiencePersona]:
        if self._connected and self.db_manager.db is not None:
            query = {"active": True} if active_only else {}
            cursor = self.db_manager.db.audience_personas.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(AudiencePersona(**doc))
            return results
        return [AudiencePersona(**v) for v in self._store["audience_personas"].values() if not active_only or v.get("active", True)]

    # --- 15. Dynamic Campaign Focus & Regional Spike Alerts (GrokBot MCP Bridge) ---
    def set_active_campaign_focus(
        self,
        campaign_name: str,
        target_counties: List[str],
        target_personas: Optional[List[str]] = None,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """Sets the active marketing campaign and its target geographic counties via GrokBot / MCP."""
        cleaned_counties = [c.strip().title() for c in target_counties if c.strip()]
        doc = {
            "focus_id": "current_active_campaign",
            "campaign_name": campaign_name,
            "target_counties": cleaned_counties or ["Meath"],
            "target_personas": target_personas or [],
            "notes": notes or "",
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.campaign_opportunities.update_one(
                {"focus_id": "current_active_campaign"},
                {"$set": doc},
                upsert=True
            )
        self._store.setdefault("active_campaign_focus", {})["current"] = doc
        logger.info(f"Updated active campaign focus: '{campaign_name}' targeting {doc['target_counties']}")
        return doc

    def get_active_campaign_focus(self) -> Dict[str, Any]:
        """Retrieves the active marketing campaign parameters and target regions."""
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.campaign_opportunities.find_one({"focus_id": "current_active_campaign"})
            if doc:
                doc.pop("_id", None)
                return doc
        return self._store.get("active_campaign_focus", {}).get("current", {
            "focus_id": "current_active_campaign",
            "campaign_name": "Commuter Belt Scheme Gap Sprint",
            "target_counties": ["Meath", "Kildare", "Wicklow"],
            "target_personas": ["seg_1_frustrated_ftb", "dyn_seg_commuter_cap_straddler"],
            "notes": "Targeting Dublin commuter belt first-time buyers navigating scheme cap boundaries."
        })

    def record_regional_spike_alert(self, alert_data: Dict[str, Any]) -> Dict[str, Any]:
        """Records an out-of-focus regional anomaly or breaking news spike alert."""
        import uuid
        alert_id = alert_data.get("alert_id") or f"spike_{uuid.uuid4().hex[:8]}"
        alert_data["alert_id"] = alert_id
        if "created_at" not in alert_data:
            alert_data["created_at"] = datetime.now(timezone.utc).isoformat()
        if "status" not in alert_data:
            alert_data["status"] = "active"

        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.intelligence_findings.update_one(
                {"alert_id": alert_id},
                {"$set": alert_data},
                upsert=True
            )
        self._store.setdefault("regional_spike_alerts", {})[alert_id] = alert_data
        logger.warning(f"🚨 Recorded out-of-focus regional spike alert for County {alert_data.get('county')}: {alert_data.get('headline')}")
        return alert_data

    def list_regional_spike_alerts(self, limit: int = 20, active_only: bool = True) -> List[Dict[str, Any]]:
        """Lists recorded out-of-focus regional alerts."""
        if self._connected and self.db_manager.db is not None:
            query = {"alert_id": {"$exists": True}}
            if active_only:
                query["status"] = "active"
            cursor = self.db_manager.db.intelligence_findings.find(query).sort("created_at", -1).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(doc)
            return results
        alerts = list(self._store.get("regional_spike_alerts", {}).values())
        if active_only:
            alerts = [a for a in alerts if a.get("status") == "active"]
        alerts.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return alerts[:limit]

    # --- 16. Campaign Social Spikes on X (Bilateral GrokBot Feed) ---
    def record_campaign_social_spike(self, spike_data: Dict[str, Any]) -> Dict[str, Any]:
        """Records a viral social discussion or buyer sentiment spike on X relating to the active campaign."""
        import uuid
        spike_id = spike_data.get("spike_id") or f"x_spike_{uuid.uuid4().hex[:8]}"
        spike_data["spike_id"] = spike_id
        if "created_at" not in spike_data:
            spike_data["created_at"] = datetime.now(timezone.utc).isoformat()
        if "status" not in spike_data:
            spike_data["status"] = "active"

        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.intelligence_findings.update_one(
                {"spike_id": spike_id},
                {"$set": spike_data},
                upsert=True
            )
        self._store.setdefault("campaign_social_spikes", {})[spike_id] = spike_data
        logger.info(f"💬 Recorded active campaign social spike on X: '{spike_data.get('topic')}' (campaign: {spike_data.get('campaign_name')})")
        return spike_data

    def list_campaign_social_spikes(self, limit: int = 10, active_only: bool = True) -> List[Dict[str, Any]]:
        """Lists recorded campaign social spikes on X."""
        if self._connected and self.db_manager.db is not None:
            query = {"spike_id": {"$exists": True}}
            if active_only:
                query["status"] = "active"
            cursor = self.db_manager.db.intelligence_findings.find(query).sort("created_at", -1).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(doc)
            return results
        spikes = list(self._store.get("campaign_social_spikes", {}).values())
        if active_only:
            spikes = [s for a in spikes if (s := a).get("status") == "active"]
        spikes.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return spikes[:limit]

    # --- 17. Canonical Entities ---
    def save_canonical_entity(self, entity: CanonicalEntity) -> bool:
        data = entity.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.canonical_entities.update_one(
                {"canonical_id": entity.canonical_id},
                {"$set": data},
                upsert=True
            )
        self._store.setdefault("canonical_entities", {})[entity.canonical_id] = data
        return True

    def get_canonical_entity(self, canonical_id: str) -> Optional[CanonicalEntity]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.canonical_entities.find_one({"canonical_id": canonical_id})
            if doc:
                doc.pop("_id", None)
                return CanonicalEntity(**doc)
        data = self._store.get("canonical_entities", {}).get(canonical_id)
        return CanonicalEntity(**data) if data else None

    def list_canonical_entities(self, entity_type: Optional[str] = None) -> List[CanonicalEntity]:
        if self._connected and self.db_manager.db is not None:
            query = {"entity_type": entity_type} if entity_type else {}
            cursor = self.db_manager.db.canonical_entities.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(CanonicalEntity(**doc))
            return results
        entities = list(self._store.get("canonical_entities", {}).values())
        if entity_type:
            entities = [e for e in entities if e.get("entity_type") == entity_type]
        return [CanonicalEntity(**e) for e in entities]

    def resolve_entity_by_alias(self, alias_or_term: str) -> Optional[CanonicalEntity]:
        """Looks up a canonical entity by exact name or registered alias."""
        clean = alias_or_term.strip().lower()
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.canonical_entities.find_one({
                "$or": [
                    {"canonical_id": alias_or_term},
                    {"name": {"$regex": f"^{re.escape(alias_or_term)}$", "$options": "i"}},
                    {"aliases": {"$regex": f"^{re.escape(alias_or_term)}$", "$options": "i"}}
                ]
            })
            if doc:
                doc.pop("_id", None)
                return CanonicalEntity(**doc)
        for e in self.list_canonical_entities():
            if e.matches_term(alias_or_term):
                return e
        return None

    # --- 18. Knowledge Relationships ---
    def save_relationship(self, rel: KnowledgeRelationship) -> bool:
        data = rel.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.knowledge_relationships.update_one(
                {"relationship_id": rel.relationship_id},
                {"$set": data},
                upsert=True
            )
        self._store.setdefault("knowledge_relationships", {})[rel.relationship_id] = data
        return True

    def get_relationship(self, relationship_id: str) -> Optional[KnowledgeRelationship]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.knowledge_relationships.find_one({"relationship_id": relationship_id})
            if doc:
                doc.pop("_id", None)
                return KnowledgeRelationship(**doc)
        data = self._store.get("knowledge_relationships", {}).get(relationship_id)
        return KnowledgeRelationship(**data) if data else None

    def find_relationships_by_entity(self, entity_id: str, direction: str = "both") -> List[KnowledgeRelationship]:
        """Finds edges where entity_id is source, target, or either."""
        if self._connected and self.db_manager.db is not None:
            if direction == "source":
                query = {"source_entity.entity_id": entity_id}
            elif direction == "target":
                query = {"target_entity.entity_id": entity_id}
            else:
                query = {"$or": [{"source_entity.entity_id": entity_id}, {"target_entity.entity_id": entity_id}]}
            cursor = self.db_manager.db.knowledge_relationships.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(KnowledgeRelationship(**doc))
            return results
        
        edges = list(self._store.get("knowledge_relationships", {}).values())
        results = []
        for e in edges:
            src = e.get("source_entity", {}).get("entity_id")
            tgt = e.get("target_entity", {}).get("entity_id")
            if direction == "source" and src == entity_id:
                results.append(KnowledgeRelationship(**e))
            elif direction == "target" and tgt == entity_id:
                results.append(KnowledgeRelationship(**e))
            elif direction == "both" and (src == entity_id or tgt == entity_id):
                results.append(KnowledgeRelationship(**e))
        return results

    def list_relationships(self, relationship_type: Optional[str] = None) -> List[KnowledgeRelationship]:
        if self._connected and self.db_manager.db is not None:
            query = {"relationship_type": relationship_type} if relationship_type else {}
            cursor = self.db_manager.db.knowledge_relationships.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(KnowledgeRelationship(**doc))
            return results
        edges = list(self._store.get("knowledge_relationships", {}).values())
        if relationship_type:
            edges = [e for e in edges if e.get("relationship_type") == relationship_type]
        return [KnowledgeRelationship(**e) for e in edges]

    # --- 19. Atomic Claims ---
    def save_claim(self, claim: AtomicClaim) -> bool:
        data = claim.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.atomic_claims.update_one(
                {"claim_id": claim.claim_id},
                {"$set": data},
                upsert=True
            )
        self._store.setdefault("atomic_claims", {})[claim.claim_id] = data
        return True

    def get_claim(self, claim_id: str) -> Optional[AtomicClaim]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.atomic_claims.find_one({"claim_id": claim_id})
            if doc:
                doc.pop("_id", None)
                return AtomicClaim(**doc)
        data = self._store.get("atomic_claims", {}).get(claim_id)
        return AtomicClaim(**data) if data else None

    def find_claims_by_entity_and_predicate(
        self,
        entity_id: str,
        predicate: Optional[str] = None
    ) -> List[AtomicClaim]:
        if self._connected and self.db_manager.db is not None:
            query = {"canonical_entity_id": entity_id}
            if predicate:
                query["predicate"] = predicate
            cursor = self.db_manager.db.atomic_claims.find(query)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(AtomicClaim(**doc))
            return results
        claims = list(self._store.get("atomic_claims", {}).values())
        filtered = [c for c in claims if c.get("canonical_entity_id") == entity_id]
        if predicate:
            filtered = [c for c in filtered if c.get("predicate") == predicate]
        return [AtomicClaim(**c) for c in filtered]

    def list_claims(
        self,
        status: Optional[str] = None,
        source_tier: Optional[int] = None,
        limit: int = 50
    ) -> List[AtomicClaim]:
        if self._connected and self.db_manager.db is not None:
            query = {}
            if status:
                query["verification_status"] = status
            if source_tier:
                query["source_tier"] = source_tier
            cursor = self.db_manager.db.atomic_claims.find(query).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(AtomicClaim(**doc))
            return results
        claims = list(self._store.get("atomic_claims", {}).values())
        if status:
            claims = [c for c in claims if c.get("verification_status") == status]
        if source_tier:
            claims = [c for c in claims if c.get("source_tier") == source_tier]
        return [AtomicClaim(**c) for c in claims[:limit]]

    # --- 20. Research Opportunities ---
    def save_opportunity(self, opp: ResearchOpportunity) -> bool:
        data = opp.model_dump()
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.research_opportunities.update_one(
                {"opportunity_id": opp.opportunity_id},
                {"$set": data},
                upsert=True
            )
        self._store.setdefault("research_opportunities", {})[opp.opportunity_id] = data
        return True

    def get_opportunity(self, opportunity_id: str) -> Optional[ResearchOpportunity]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.research_opportunities.find_one({"opportunity_id": opportunity_id})
            if doc:
                doc.pop("_id", None)
                return ResearchOpportunity(**doc)
        data = self._store.get("research_opportunities", {}).get(opportunity_id)
        return ResearchOpportunity(**data) if data else None

    def list_opportunities(
        self,
        status: Optional[str] = "pending",
        limit: int = 50
    ) -> List[ResearchOpportunity]:
        if self._connected and self.db_manager.db is not None:
            query = {"status": status} if status else {}
            cursor = self.db_manager.db.research_opportunities.find(query).sort("priority_score", -1).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(ResearchOpportunity(**doc))
            return results
        opps = list(self._store.get("research_opportunities", {}).values())
        if status:
            opps = [o for o in opps if o.get("status") == status]
        opps.sort(key=lambda x: x.get("priority_score", 0), reverse=True)
        return [ResearchOpportunity(**o) for o in opps[:limit]]

    # --- 21. Discovered Entities (Firecrawl <-> Exa Cross-Reference Graph) ---
    def save_discovered_entity(self, entity_record: Dict[str, Any]) -> bool:
        e_type = entity_record.get("type", "unknown")
        val = entity_record.get("entity", "")
        key = f"{e_type}::{val.lower()}"
        doc = {
            **entity_record,
            "entity_key": key,
            "discovered_at": entity_record.get("discovered_at") or datetime.now(timezone.utc).isoformat()
        }
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.discovered_entities.update_one(
                {"type": e_type, "entity": val},
                {"$set": doc},
                upsert=True
            )
        self._store.setdefault("discovered_entities", {})[key] = doc
        return True

    def list_discovered_entities(
        self,
        entity_type: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        if self._connected and self.db_manager.db is not None:
            query = {"type": entity_type} if entity_type else {}
            cursor = self.db_manager.db.discovered_entities.find(query).limit(limit)
            results = []
            for doc in cursor:
                doc.pop("_id", None)
                results.append(doc)
            return results
        items = list(self._store.get("discovered_entities", {}).values())
        if entity_type:
            items = [i for i in items if i.get("type") == entity_type]
        return items[:limit]

    # --- 22. Exa AI Query Cache (MongoDB exa_cache + Memory Fallback) ---
    def get_exa_cache(self, query_hash: str) -> Optional[Dict[str, Any]]:
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.exa_cache.find_one({"query_hash": query_hash})
            if doc:
                doc.pop("_id", None)
                return doc.get("response")
        entry = self._store.get("exa_cache", {}).get(query_hash)
        return entry.get("response") if entry else None

    def set_exa_cache(self, query_hash: str, response: Dict[str, Any], endpoint: str = "search") -> bool:
        record = {
            "query_hash": query_hash,
            "endpoint": endpoint,
            "response": response,
            "cached_at": datetime.now(timezone.utc)
        }
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.exa_cache.update_one(
                {"query_hash": query_hash},
                {"$set": record},
                upsert=True
            )
        self._store.setdefault("exa_cache", {})[query_hash] = record
        return True

    # --- 23. Statutory Benchmarks (Biweekly/Monthly Official Verification Store) ---
    def save_statutory_benchmarks(self, snapshot: Dict[str, Any]) -> bool:
        """Upserts the canonical Irish statutory housing benchmarks snapshot into MongoDB
        (canonical_entities collection) and memory store."""
        record = {
            **snapshot,
            "canonical_id": "statutory_benchmarks_ie_current",
            "entity_type": "statutory_benchmark_snapshot",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.canonical_entities.update_one(
                {"canonical_id": "statutory_benchmarks_ie_current"},
                {"$set": record},
                upsert=True
            )
        self._store.setdefault("canonical_entities", {})["statutory_benchmarks_ie_current"] = record
        return True

    def get_statutory_benchmarks(self) -> Optional[Dict[str, Any]]:
        """Retrieves the canonical Irish statutory housing benchmarks snapshot."""
        if self._connected and self.db_manager.db is not None:
            doc = self.db_manager.db.canonical_entities.find_one(
                {"canonical_id": "statutory_benchmarks_ie_current"}
            )
            if doc:
                doc.pop("_id", None)
                return doc
        return self._store.get("canonical_entities", {}).get("statutory_benchmarks_ie_current")

    # --- 24. Persisted Daily Briefings ---
    def save_daily_briefing(self, briefing_data: Dict[str, Any]) -> bool:
        """Persists a generated daily intelligence briefing to MongoDB so readers see
        the exact latest briefing across restarts."""
        briefing_id = briefing_data.get("briefing_id") or f"brief_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        record = {
            **briefing_data,
            "briefing_id": briefing_id,
            "insight_id": briefing_id,
            "record_type": "daily_briefing",
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        if self._connected and self.db_manager.db is not None:
            self.db_manager.db.intelligence_findings.update_one(
                {"briefing_id": briefing_id},
                {"$set": record},
                upsert=True
            )
        self._store.setdefault("daily_briefings", {})[briefing_id] = record
        return True

    def get_latest_daily_briefing(self, county_focus: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves the most recently persisted daily briefing (optionally filtered by county)."""
        if self._connected and self.db_manager.db is not None:
            query: Dict[str, Any] = {"record_type": "daily_briefing"}
            if county_focus:
                query["county_focus"] = {"$regex": f"^{re.escape(county_focus.strip())}$", "$options": "i"}
            doc = self.db_manager.db.intelligence_findings.find_one(query, sort=[("saved_at", -1)])
            if doc:
                doc.pop("_id", None)
                return doc
        items = list(self._store.get("daily_briefings", {}).values())
        if county_focus:
            items = [i for i in items if str(i.get("county_focus", "")).lower() == county_focus.strip().lower()]
        if not items:
            return None
        items.sort(key=lambda x: x.get("saved_at", ""), reverse=True)
        return items[0]

    # --- 25. Hygiene / Test Record Cleanup ---
    def delete_records_by_ids(
        self,
        doc_ids: Optional[List[str]] = None,
        objective_ids: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Deletes specified research documents (plus linked evidence/findings) and research objectives."""
        deleted = {
            "documents": 0,
            "document_versions": 0,
            "evidence_records": 0,
            "intelligence_findings": 0,
            "research_objectives": 0,
        }
        doc_ids = [d for d in (doc_ids or []) if d]
        objective_ids = [o for o in (objective_ids or []) if o]

        if self._connected and self.db_manager.db is not None:
            if doc_ids:
                deleted["documents"] += self.db_manager.db.documents.delete_many({"doc_id": {"$in": doc_ids}}).deleted_count
                deleted["document_versions"] += self.db_manager.db.document_versions.delete_many({"doc_id": {"$in": doc_ids}}).deleted_count
                deleted["evidence_records"] += self.db_manager.db.evidence_records.delete_many({"doc_id": {"$in": doc_ids}}).deleted_count
                deleted["intelligence_findings"] += self.db_manager.db.intelligence_findings.delete_many(
                    {"$or": [{"doc_id": {"$in": doc_ids}}, {"insight_id": {"$in": [f"ins_{d}" for d in doc_ids]}}]}
                ).deleted_count
            if objective_ids:
                deleted["research_objectives"] += self.db_manager.db.research_objectives.delete_many(
                    {"objective_id": {"$in": objective_ids}}
                ).deleted_count

        # Mirror deletion in in-memory store
        for did in doc_ids:
            self._store.get("documents", {}).pop(did, None)
            self._store.get("intelligence_findings", {}).pop(f"ins_{did}", None)
            for k in [k for k, v in list(self._store.get("evidence_records", {}).items()) if v.get("doc_id") == did]:
                self._store["evidence_records"].pop(k, None)
        for oid in objective_ids:
            self._store.get("research_objectives", {}).pop(oid, None)

        return deleted

    def count_simulated_exa_cache(self) -> int:
        """Counts any poisoned `simulated: True` responses stored in MongoDB exa_cache."""
        if self._connected and self.db_manager.db is not None:
            return int(self.db_manager.db.exa_cache.count_documents({"response.simulated": True}))
        return sum(
            1 for entry in self._store.get("exa_cache", {}).values()
            if (entry.get("response") or {}).get("simulated") is True
        )

    def purge_simulated_exa_cache(self) -> int:
        """Deletes any poisoned `simulated: True` responses from exa_cache (MongoDB + memory)."""
        removed = 0
        if self._connected and self.db_manager.db is not None:
            removed = int(self.db_manager.db.exa_cache.delete_many({"response.simulated": True}).deleted_count)
        for k in [
            k for k, v in list(self._store.get("exa_cache", {}).items())
            if (v.get("response") or {}).get("simulated") is True
        ]:
            self._store["exa_cache"].pop(k, None)
            if not self._connected:
                removed += 1
        return removed

    def verify_write_read_roundtrip(self) -> Dict[str, Any]:
        """Executes a lightweight live write -> read-back -> delete round-trip probe across
        documents, evidence_records, and research_objectives to verify persistence health."""
        import uuid
        probe_uid = uuid.uuid4().hex[:8]
        probe_doc_id = f"_health_doc_{probe_uid}"
        probe_ev_id = f"_health_ev_{probe_uid}"
        probe_gap_id = f"_health_gap_{probe_uid}"
        probe_token = f"probe_tok_{probe_uid}"

        try:
            doc = ExtractedDocument(
                doc_id=probe_doc_id,
                source_id="health_probe",
                url=f"health://probe/{probe_uid}",
                title=f"Health Probe {probe_token}",
                markdown=f"Round-trip probe {probe_token}",
                cleaned_text=f"Round-trip probe {probe_token}",
                content_hash=f"hash_{probe_uid}"
            )
            self.save_document(doc)
            self.add_evidence(SourceEvidence(
                evidence_id=probe_ev_id,
                doc_id=probe_doc_id,
                source_url=f"health://probe/{probe_uid}",
                claim=f"Round-trip verification {probe_token}",
                verbatim_quote=probe_token,
                confidence_tier=1
            ))
            self.save_research_objective(ResearchObjective(
                objective_id=probe_gap_id,
                title=f"Health Gap Probe {probe_token}",
                strategic_dimension="health_probe",
                core_questions=[f"Can gap {probe_token} be read back?"]
            ))

            doc_ok = self.get_document(probe_doc_id) is not None
            ev_hits = self.search_evidence(query=probe_token, limit=3)
            ev_ok = any(e.doc_id == probe_doc_id for e in ev_hits)
            gap_hits = self.list_research_objectives(limit=10)
            gap_ok = any(g.objective_id == probe_gap_id for g in gap_hits)

            return {
                "ok": bool(doc_ok and ev_ok and gap_ok),
                "doc_readback_ok": doc_ok,
                "evidence_search_readback_ok": ev_ok,
                "gap_readback_ok": gap_ok,
            }
        except Exception as e:
            return {
                "ok": False,
                "doc_readback_ok": False,
                "evidence_search_readback_ok": False,
                "gap_readback_ok": False,
                "error": str(e),
            }
        finally:
            try:
                self.delete_records_by_ids(doc_ids=[probe_doc_id], objective_ids=[probe_gap_id])
            except Exception:
                pass

    def get_storage_efficiency_stats(self) -> Dict[str, Any]:
        """Returns Atlas M0 Free Tier storage compression, cache efficiency & policy retention stats."""
        return {
            "mongodb_tier": "Atlas_M0_Free",
            "storage_limit_mb": 512,
            "warning_watermark_mb": self.ATLAS_M0_WARNING_WATERMARK_MB,
            "connected_to_mongo": self._connected,
            "documents_compressed": self._atlas_compression_stats["documents_compressed"],
            "bytes_saved_by_zlib": self._atlas_compression_stats["bytes_saved"],
            "discovered_entities_count": len(self._store.get("discovered_entities", {})),
            "exa_cache_entries": len(self._store.get("exa_cache", {})),
            "retention_policy": {
                "document_versions_store_markdown": False,
                "raw_markdown_retention_days": self.RAW_MARKDOWN_RETENTION_DAYS,
                "synapse_completed_retention_days": self.SYNAPSE_COMPLETED_RETENTION_DAYS,
                "operational_logs_retention_days": self.OPERATIONAL_LOGS_RETENTION_DAYS,
                "exa_cache_retention_days": self.EXA_CACHE_RETENTION_DAYS
            }
        }

