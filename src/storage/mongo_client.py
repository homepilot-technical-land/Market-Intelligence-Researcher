import os
import logging
from typing import Optional
from dotenv import load_dotenv

load_dotenv()
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.database import Database
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

logger = logging.getLogger(__name__)

class MongoDBManager:
    """Manages MongoDB connections, collection indexes, and schema enforcement across all 21 collections
    (including the Synchronized Tri-Directional Mesh collections optimized for Atlas Free M0)."""
    
    COLLECTIONS = [
        "sources",
        "source_candidates",
        "discovered_urls",
        "documents",
        "document_versions",
        "change_events",
        "research_objectives",
        "research_runs",
        "intelligence_findings",
        "evidence_records",
        "campaign_opportunities",
        "content_assets",
        "agent_runs",
        "audience_personas",
        "canonical_entities",
        "knowledge_relationships",
        "atomic_claims",
        "research_opportunities",
        "synapse_queue",
        "discovered_entities",
        "exa_cache"
    ]

    def __init__(self, uri: Optional[str] = None, db_name: Optional[str] = None):
        raw_uri = (uri if uri is not None else os.getenv("MONGODB_URI", "")).strip()
        self.uri = raw_uri if raw_uri else "mongodb://localhost:27017"
        extracted_db = None
        try:
            from urllib.parse import urlparse
            parsed_path = urlparse(self.uri).path.lstrip('/')
            if parsed_path:
                extracted_db = parsed_path.split('?')[0]
        except Exception:
            pass

        self.db_name = db_name or os.getenv("MONGODB_DB_NAME") or extracted_db or "marketintelligenceresearch"
        self.client: Optional[MongoClient] = None
        self.db: Optional[Database] = None

    def connect(self) -> bool:
        """Connect to MongoDB with TLS CA verification (via certifi for Atlas/TLS URIs)
        and environment-appropriate timeouts."""
        if not self.uri or not (self.uri.startswith("mongodb://") or self.uri.startswith("mongodb+srv://")):
            logger.warning("MongoDB URI invalid or empty. Operating with memory fallback.")
            self.client = None
            self.db = None
            return False

        is_tls_uri = self.uri.startswith("mongodb+srv://") or "tls=true" in self.uri.lower() or "ssl=true" in self.uri.lower()
        is_local = "localhost" in self.uri or "127.0.0.1" in self.uri
        timeout_ms = 2000 if (is_local and not is_tls_uri) else 10000

        client_kwargs = {"serverSelectionTimeoutMS": timeout_ms}
        if is_tls_uri:
            try:
                import certifi
                client_kwargs["tlsCAFile"] = certifi.where()
            except ImportError:
                pass

        try:
            self.client = MongoClient(self.uri, **client_kwargs)
            self.client.admin.command("ping")
            self.db = self.client[self.db_name]
            logger.info(f"Connected to MongoDB database: {self.db_name}")
            return True
        except (ConnectionFailure, ServerSelectionTimeoutError, Exception) as e:
            logger.warning(f"MongoDB connection failed for database '{self.db_name}': {e}. Operating with memory fallback.")
            self.client = None
            self.db = None
            return False

    def is_connected(self) -> bool:
        return self.db is not None

    def get_database(self) -> Optional[Database]:
        """Returns the active PyMongo Database instance (or None when operating in memory fallback)."""
        return self.db

    def initialize_indexes(self):
        """Creates compound indexes across all 21 core and Synchronized Mesh collections
        aligned with MongoDB Atlas Free M0 RAM & storage constraints."""
        if not self.is_connected():
            return

        # 1. sources
        self.db.sources.create_index([("source_id", ASCENDING)], unique=True)
        self.db.sources.create_index([("active", ASCENDING), ("cadence", ASCENDING)])

        # 2. source_candidates
        self.db.source_candidates.create_index([("candidate_id", ASCENDING)], unique=True)
        self.db.source_candidates.create_index([("review_status", ASCENDING)])

        # 3. discovered_urls (3-month / 90-day TTL on skipped operational discovery logs)
        self.db.discovered_urls.create_index([("url_hash", ASCENDING)], unique=True)
        self.db.discovered_urls.create_index([("source_id", ASCENDING), ("ingestion_status", ASCENDING)])
        self.db.discovered_urls.create_index([("semantic_score", DESCENDING)])
        self.db.discovered_urls.create_index(
            [("discovered_at", ASCENDING)],
            expireAfterSeconds=7776000,
            partialFilterExpression={"ingestion_status": "skipped"}
        )

        # 4. documents (6-month / 180-day raw markdown body pruning index)
        self.db.documents.create_index([("doc_id", ASCENDING)], unique=True)
        self.db.documents.create_index([("url", ASCENDING), ("version", DESCENDING)])
        self.db.documents.create_index([("url", ASCENDING), ("content_hash", ASCENDING)])
        self.db.documents.create_index([("content_hash", ASCENDING)])
        self.db.documents.create_index([("markdown_expires_at", ASCENDING)])

        # 5. document_versions
        self.db.document_versions.create_index([("version_id", ASCENDING)], unique=True)
        self.db.document_versions.create_index([("doc_id", ASCENDING), ("version", DESCENDING)])

        # 6. change_events
        self.db.change_events.create_index([("change_id", ASCENDING)], unique=True)
        self.db.change_events.create_index([("doc_id", ASCENDING), ("detected_at", DESCENDING)])

        # 7. research_objectives
        self.db.research_objectives.create_index([("objective_id", ASCENDING)], unique=True)
        self.db.research_objectives.create_index([("active", ASCENDING)])

        # 8. research_runs
        self.db.research_runs.create_index([("run_id", ASCENDING)], unique=True)
        self.db.research_runs.create_index([("objective_id", ASCENDING)])

        # 9. intelligence_findings
        self.db.intelligence_findings.create_index([("insight_id", ASCENDING)], unique=True)
        self.db.intelligence_findings.create_index([("scoring.composite_score", DESCENDING)])
        self.db.intelligence_findings.create_index([("primary_category", ASCENDING)])

        # 10. evidence_records
        self.db.evidence_records.create_index([("evidence_id", ASCENDING)], unique=True)
        self.db.evidence_records.create_index([("doc_id", ASCENDING)])

        # 11. campaign_opportunities
        self.db.campaign_opportunities.create_index([("campaign_id", ASCENDING)], unique=True)
        self.db.campaign_opportunities.create_index([("status", ASCENDING)])

        # 12. content_assets
        self.db.content_assets.create_index([("asset_id", ASCENDING)], unique=True)
        self.db.content_assets.create_index([("campaign_id", ASCENDING)])
        self.db.content_assets.create_index([("review_status", ASCENDING)])

        # 13. agent_runs (3-month / 90-day TTL aligned with policy, terms & conditions)
        self.db.agent_runs.create_index([("run_id", ASCENDING)], unique=True)
        self.db.agent_runs.create_index([("agent_type", ASCENDING), ("created_at", DESCENDING)])
        self.db.agent_runs.create_index([("created_at", ASCENDING)], expireAfterSeconds=7776000)

        # 14. audience_personas
        self.db.audience_personas.create_index([("segment_id", ASCENDING)], unique=True)
        self.db.audience_personas.create_index([("active", ASCENDING)])
        self.db.audience_personas.create_index([("origin", ASCENDING)])

        # 15. canonical_entities
        self.db.canonical_entities.create_index([("canonical_id", ASCENDING)], unique=True)
        self.db.canonical_entities.create_index([("aliases", ASCENDING)])
        self.db.canonical_entities.create_index([("entity_type", ASCENDING)])

        # 16. knowledge_relationships
        self.db.knowledge_relationships.create_index([("relationship_id", ASCENDING)], unique=True)
        self.db.knowledge_relationships.create_index([("source_entity.entity_id", ASCENDING), ("relationship_type", ASCENDING)])
        self.db.knowledge_relationships.create_index([("target_entity.entity_id", ASCENDING)])
        self.db.knowledge_relationships.create_index([("relationship_type", ASCENDING)])

        # 17. atomic_claims
        self.db.atomic_claims.create_index([("claim_id", ASCENDING)], unique=True)
        self.db.atomic_claims.create_index([
            ("canonical_entity_id", ASCENDING),
            ("predicate", ASCENDING),
            ("temporal_validity.valid_time.effective_date", DESCENDING)
        ])
        self.db.atomic_claims.create_index([
            ("qualifiers.county", ASCENDING),
            ("verification_status", ASCENDING),
            ("source_tier", ASCENDING)
        ])
        self.db.atomic_claims.create_index([("verification_status", ASCENDING)])
        self.db.atomic_claims.create_index([("source_tier", ASCENDING)])

        # 18. research_opportunities
        self.db.research_opportunities.create_index([("opportunity_id", ASCENDING)], unique=True)
        self.db.research_opportunities.create_index([("status", ASCENDING), ("priority_score", DESCENDING)])
        self.db.research_opportunities.create_index([("opportunity_type", ASCENDING)])

        # 19. synapse_queue (Synchronized Tri-Directional Mesh Event Bus — 1-month / 30-day TTL on finished tasks)
        self.db.synapse_queue.create_index([("task_id", ASCENDING)], unique=True)
        self.db.synapse_queue.create_index([("status", ASCENDING), ("priority", ASCENDING), ("created_at", ASCENDING)])
        self.db.synapse_queue.create_index([("target_engine", ASCENDING), ("status", ASCENDING)])
        self.db.synapse_queue.create_index([("completed_at_dt", ASCENDING)], expireAfterSeconds=2592000)

        # 20. discovered_entities (Firecrawl <-> Exa Cross-Reference Graph)
        self.db.discovered_entities.create_index([("type", ASCENDING), ("entity", ASCENDING)])
        self.db.discovered_entities.create_index([("source_url", ASCENDING)])

        # 21. exa_cache (Exa AI Semantic Query Cache with 7-day Atlas M0 TTL)
        self.db.exa_cache.create_index([("query_hash", ASCENDING)], unique=True)
        self.db.exa_cache.create_index([("cached_at", ASCENDING)], expireAfterSeconds=604800)

        logger.info("Indexes initialized across all 21 MongoDB collections (Atlas M0 optimized).")
