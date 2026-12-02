import logging
from typing import Dict, Any, List, Optional
from src.coordination.synapse_manager import SynapseManager
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.connectors.exa_connector import ExaConnector

logger = logging.getLogger(__name__)


class MeshDirector:
    """The central closed-loop router for the Tri-Directional Intelligence Mesh.

    Coordinates full bidirectional synchronization across MongoDB:
    - Firecrawl discovered citations & outbound links -> MongoDB `discovered_entities` -> Exa AI Neural & Similarity Hunts.
    - Exa AI discovered target URLs -> Firecrawl Precision Batch Scrapes (with hop guard).
    - Exa AI server-side highlights -> Zero-Token Fast-Path into ClaimEvidenceEngine.
    - xAI Grok cognitive directives -> Priority-1 task execution across Exa & Firecrawl.
    - Dead-link / HTTP 403-404 recovery -> Automatic Exa AI fallback hunt.
    """

    def __init__(
        self,
        synapse_manager: Optional[SynapseManager] = None,
        firecrawl_connector: Optional[FirecrawlConnector] = None,
        exa_connector: Optional[ExaConnector] = None,
        repository: Optional[Any] = None,
        claim_engine: Optional[Any] = None
    ):
        self.repo = repository
        if synapse_manager is not None:
            self.synapse = synapse_manager
        else:
            mongo_mgr = getattr(repository, "db_manager", None) if repository is not None else None
            self.synapse = SynapseManager(mongo_manager=mongo_mgr)

        self.firecrawl = firecrawl_connector or FirecrawlConnector(api_key="")
        self.exa = exa_connector or ExaConnector(api_key="", repository=repository)
        self.claim_engine = claim_engine

    # =========================================================================
    # 1. Firecrawl -> MongoDB -> Exa AI Ingestion Hook
    # =========================================================================
    def ingest_firecrawl_entities(
        self,
        entities: List[Dict[str, Any]],
        source_url: str = "",
        hop_count: int = 0
    ) -> List[str]:
        """Persists entities extracted by Firecrawl to `discovered_entities` and enqueues Exa AI / Firecrawl tasks."""
        enqueued_ids = []

        for item in entities:
            e_type = item.get("type")
            val = item.get("entity", "")

            if self.repo and hasattr(self.repo, "save_discovered_entity"):
                try:
                    self.repo.save_discovered_entity(item)
                except Exception as e:
                    logger.warning(f"Could not save discovered entity '{val}': {e}")

            if hop_count >= 2:
                # Prevent infinite feedback loops across hops
                continue

            if e_type == "statutory_citation":
                task_id = self.synapse.enqueue_task(
                    task_type="EXA_NEURAL_HUNT",
                    payload={
                        "query": f"Department of Housing {val} official guidance and legal parameters",
                        "include_domains": ["gov.ie", "housing.gov.ie", "irishstatutebook.ie"],
                        "highlights_requested": True,
                        "origin_source": source_url,
                        "hop_count": hop_count + 1
                    },
                    priority=2,
                    source_engine="firecrawl",
                    target_engine="exa"
                )
                enqueued_ids.append(task_id)

            elif e_type == "outbound_link":
                from src.connectors.ireland_authorities import is_local_authority_url
                is_council = is_local_authority_url(val)
                if is_council:
                    task_id = self.synapse.enqueue_task(
                        task_type="EXA_SIMILARITY_EXPANSION",
                        payload={
                            "url": val,
                            "include_domains": ["*.gov.ie", "*.ie"],
                            "origin_source": source_url,
                            "hop_count": hop_count + 1
                        },
                        priority=3,
                        source_engine="firecrawl",
                        target_engine="exa"
                    )
                    enqueued_ids.append(task_id)
                elif item.get("is_pdf"):
                    task_id = self.synapse.enqueue_task(
                        task_type="FIRECRAWL_BATCH_SCRAPE",
                        payload={
                            "urls": [val],
                            "origin_source": source_url,
                            "hop_count": hop_count + 1
                        },
                        priority=2,
                        source_engine="firecrawl",
                        target_engine="firecrawl"
                    )
                    enqueued_ids.append(task_id)

            elif e_type == "planning_code":
                task_id = self.synapse.enqueue_task(
                    task_type="EXA_NEURAL_HUNT",
                    payload={
                        "query": f"An Bord Pleanala determination appeal {val}",
                        "include_domains": ["pleanala.ie", "courts.ie"],
                        "highlights_requested": True,
                        "origin_source": source_url,
                        "hop_count": hop_count + 1
                    },
                    priority=3,
                    source_engine="firecrawl",
                    target_engine="exa"
                )
                enqueued_ids.append(task_id)

        return enqueued_ids

    # =========================================================================
    # 2. Exa AI -> Firecrawl Ingestion Hook
    # =========================================================================
    def ingest_exa_discovery(
        self,
        results: List[Dict[str, Any]],
        origin_query: str = "",
        hop_count: int = 0
    ) -> List[str]:
        """Examines URLs discovered by Exa AI and enqueues Firecrawl precision batch scrape jobs."""
        target_urls = [r.get("url") for r in results if r.get("url")]
        if not target_urls or hop_count >= 2:
            return []

        task_id = self.synapse.enqueue_task(
            task_type="FIRECRAWL_BATCH_SCRAPE",
            payload={
                "urls": target_urls,
                "origin_query": origin_query,
                "only_main_content": True,
                "hop_count": hop_count + 1
            },
            priority=2,
            source_engine="exa",
            target_engine="firecrawl"
        )
        return [task_id]

    # =========================================================================
    # 3. Dead-Link Recovery (Firecrawl HTTP 403/404 -> Exa AI Cache Hunt)
    # =========================================================================
    def trigger_dead_link_recovery(self, failed_url: str, topic_hint: str = "") -> str:
        """Enqueues an Exa neural hunt whenever Firecrawl encounters a dead/gated URL."""
        return self.synapse.enqueue_task(
            task_type="EXA_NEURAL_HUNT",
            payload={
                "query": topic_hint or f"official Irish housing document previously hosted at {failed_url}",
                "include_domains": ["*.gov.ie", "*.ie"],
                "highlights_requested": True,
                "origin_source": failed_url,
                "reason": "dead_link_recovery",
                "hop_count": 1
            },
            priority=2,
            source_engine="firecrawl",
            target_engine="exa"
        )

    # =========================================================================
    # 4. xAI Grok & Contradiction Adjudication Directive Dispatcher
    # =========================================================================
    def dispatch_grok_directive(
        self,
        directive_type: str,
        target: str,
        priority: int = 1,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Allows xAI Grok or ClaimEvidenceEngine to command Exa or Firecrawl dynamically."""
        meta = metadata or {}

        if directive_type == "REQUEST_EXA_SNIPPET":
            return self.synapse.enqueue_task(
                task_type="EXA_NEURAL_HUNT",
                payload={
                    "query": target,
                    "include_domains": meta.get("include_domains", ["irishstatutebook.ie", "gov.ie", "housing.gov.ie"]),
                    "highlights_requested": True,
                    "reason": meta.get("reason", "Contradiction adjudication"),
                    "hop_count": 1
                },
                priority=priority,
                source_engine=meta.get("source_engine", "grok"),
                target_engine="exa"
            )

        elif directive_type == "REQUEST_FIRECRAWL_DEEP":
            return self.synapse.enqueue_task(
                task_type="FIRECRAWL_BATCH_SCRAPE",
                payload={
                    "urls": [target],
                    "reason": meta.get("reason", "Full markdown/table extraction"),
                    "hop_count": 1
                },
                priority=priority,
                source_engine=meta.get("source_engine", "grok"),
                target_engine="firecrawl"
            )

        elif directive_type == "STATUTORY_ADJUDICATION":
            return self.synapse.enqueue_task(
                task_type="STATUTORY_ADJUDICATION",
                payload={
                    "query": target,
                    "include_domains": meta.get("include_domains", ["irishstatutebook.ie", "housing.gov.ie", "oireachtas.ie", "gov.ie"]),
                    "claim_ids": meta.get("claim_ids", []),
                    "reason": meta.get("reason", "Automated statutory contradiction adjudication"),
                    "hop_count": 1
                },
                priority=1,
                source_engine="claim_engine",
                target_engine="exa"
            )

        raise ValueError(f"Unknown Grok directive_type: {directive_type}")

    # =========================================================================
    # 5. Closed-Loop Cycle Runner
    # =========================================================================
    def run_cycle(self, max_tasks: int = 5, cascade_followups: bool = False) -> Dict[str, Any]:
        """Processes up to `max_tasks` pending tasks across the synchronized mesh."""
        processed = []
        errors = []
        claims_extracted_total = 0

        for _ in range(max_tasks):
            task = self.synapse.dequeue_task()
            if not task:
                break

            task_id = task["task_id"]
            t_type = task["task_type"]
            payload = task.get("payload", {})
            hop_count = payload.get("hop_count", 0)

            try:
                if t_type in ("EXA_NEURAL_HUNT", "STATUTORY_ADJUDICATION"):
                    query = payload.get("query", "")
                    domains = payload.get("include_domains")
                    contents = {"highlights": {"numSentences": 4}} if payload.get("highlights_requested", True) else None
                    res = self.exa.search(query=query, include_domains=domains, num_results=3, contents=contents)

                    # Fast-Path Highlight Extraction into ClaimEvidenceEngine (Sequence D)
                    extracted_count = 0
                    if self.claim_engine and res.get("success"):
                        if hasattr(self.claim_engine, "extract_claims_from_exa_highlights"):
                            fast_claims = self.claim_engine.extract_claims_from_exa_highlights(res)
                            for c in fast_claims:
                                self.claim_engine.process_and_reconcile_claim(c)
                            extracted_count = len(fast_claims)
                            claims_extracted_total += extracted_count

                    # Optionally close the Exa -> Firecrawl loop
                    if cascade_followups and res.get("results"):
                        self.ingest_exa_discovery(res["results"], origin_query=query, hop_count=hop_count)

                    self.synapse.complete_task(task_id, {**res, "claims_extracted": extracted_count})
                    processed.append({"task_id": task_id, "type": t_type, "success": True, "claims_extracted": extracted_count})

                elif t_type == "EXA_SIMILARITY_EXPANSION":
                    url = payload.get("url", "")
                    domains = payload.get("include_domains")
                    res = self.exa.find_similar(url=url, include_domains=domains, num_results=3)

                    if cascade_followups and res.get("results"):
                        self.ingest_exa_discovery(res["results"], origin_query=f"similar:{url}", hop_count=hop_count)

                    self.synapse.complete_task(task_id, res)
                    processed.append({"task_id": task_id, "type": t_type, "success": True})

                elif t_type == "FIRECRAWL_BATCH_SCRAPE":
                    urls = payload.get("urls", [])
                    res = self.firecrawl.batch_scrape_urls(urls=urls)
                    entities_found = 0
                    for item in res:
                        md = item.get("markdown", "")
                        src_u = item.get("url", "")
                        if md:
                            entities = FirecrawlConnector.extract_outbound_entities(md, source_url=src_u)
                            entities_found += len(entities)
                            if cascade_followups and entities:
                                self.ingest_firecrawl_entities(entities, source_url=src_u, hop_count=hop_count)
                            if self.claim_engine:
                                clms = self.claim_engine.extract_claims_from_text(md, source_url=src_u)
                                for c in clms:
                                    self.claim_engine.process_and_reconcile_claim(c)
                                claims_extracted_total += len(clms)

                    self.synapse.complete_task(task_id, {"scraped_count": len(res), "entities_discovered": entities_found})
                    processed.append({"task_id": task_id, "type": t_type, "success": True, "entities_discovered": entities_found})

                else:
                    self.synapse.complete_task(task_id, {"status": "unhandled_mock_completed"})
                    processed.append({"task_id": task_id, "type": t_type, "success": True})

            except Exception as e:
                err_msg = str(e)
                logger.error(f"Execution error on task {task_id}: {err_msg}")
                self.synapse.fail_task(task_id, err_msg)
                errors.append({"task_id": task_id, "error": err_msg})

        return {
            "processed_count": len(processed),
            "error_count": len(errors),
            "claims_extracted": claims_extracted_total,
            "processed": processed,
            "errors": errors,
            "queue_stats": self.synapse.get_queue_stats()
        }
