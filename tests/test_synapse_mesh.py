import pytest
from src.coordination.synapse_manager import SynapseManager
from src.coordination.mesh_director import MeshDirector
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.connectors.exa_connector import ExaConnector

def test_synapse_manager_lifecycle():
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()

    # 1. Enqueue tasks with different priorities
    t1 = synapse.enqueue_task(
        task_type="EXA_NEURAL_HUNT",
        payload={"query": "test query"},
        priority=3,
        source_engine="firecrawl",
        target_engine="exa"
    )
    t2 = synapse.enqueue_task(
        task_type="FIRECRAWL_BATCH_SCRAPE",
        payload={"urls": ["https://meath.ie"]},
        priority=1,  # Critical priority
        source_engine="grok",
        target_engine="firecrawl"
    )

    stats = synapse.get_queue_stats()
    assert stats["PENDING"] == 2

    # 2. Dequeue should return highest priority first (t2 with priority 1)
    task = synapse.dequeue_task()
    assert task is not None
    assert task["task_id"] == t2
    assert task["priority"] == 1
    assert task["status"] == "IN_PROGRESS"

    # 3. Complete task
    res = synapse.complete_task(t2, {"status": "ok"})
    assert res is True
    stats = synapse.get_queue_stats()
    assert stats["COMPLETED"] == 1
    assert stats["PENDING"] == 1

    # 4. Dequeue next task (t1) and fail it
    task2 = synapse.dequeue_task()
    assert task2 is not None
    assert task2["task_id"] == t1
    fail_res = synapse.fail_task(t1, "Rate limit reached")
    assert fail_res is True

    final_stats = synapse.get_queue_stats()
    assert final_stats["PENDING"] == 0
    assert final_stats["COMPLETED"] == 1
    assert final_stats["FAILED"] == 1

def test_mesh_director_firecrawl_to_exa_routing():
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()
    director = MeshDirector(synapse_manager=synapse)

    # Simulated entities extracted from a council page
    sample_entities = [
        {
            "type": "statutory_citation",
            "entity": "Circular Housing 14/2024",
            "source_url": "https://www.meath.ie"
        },
        {
            "type": "outbound_link",
            "entity": "https://kildarecoco.ie/services/housing",
            "source_url": "https://www.meath.ie",
            "is_pdf": False
        },
        {
            "type": "outbound_link",
            "entity": "https://housing.gov.ie/circulars/circular-14-2024.pdf",
            "source_url": "https://www.meath.ie",
            "is_pdf": True
        }
    ]

    enqueued = director.ingest_firecrawl_entities(sample_entities, source_url="https://www.meath.ie")
    assert len(enqueued) == 3

    stats = synapse.get_queue_stats()
    assert stats["PENDING"] == 3

def test_mesh_director_exa_to_firecrawl_routing():
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()
    director = MeshDirector(synapse_manager=synapse)

    # Simulated Exa search results
    exa_results = [
        {"url": "https://www.corkcoco.ie/affordable-homes"},
        {"url": "https://www.galwaycoco.ie/housing-scheme"}
    ]

    enqueued = director.ingest_exa_discovery(exa_results, origin_query="Affordable Homes Ireland")
    assert len(enqueued) == 1

    task = synapse.dequeue_task(target_engine="firecrawl")
    assert task is not None
    assert task["task_type"] == "FIRECRAWL_BATCH_SCRAPE"
    assert len(task["payload"]["urls"]) == 2

def test_mesh_director_grok_directive_and_cycle_execution():
    synapse = SynapseManager(mongo_manager=None)
    synapse.clear()
    director = MeshDirector(
        synapse_manager=synapse,
        firecrawl_connector=FirecrawlConnector(api_key=""),
        exa_connector=ExaConnector(api_key="")
    )

    # Grok dispatches legal snippet directive
    task_id = director.dispatch_grok_directive(
        directive_type="REQUEST_EXA_SNIPPET",
        target="Local Authority Home Loan statutory interest rate ceiling",
        priority=1,
        metadata={"reason": "Contradiction resolution"}
    )
    assert task_id is not None

    stats = synapse.get_queue_stats()
    assert stats["PENDING"] == 1

    # Run cycle to process task
    cycle_res = director.run_cycle(max_tasks=2)
    assert cycle_res["processed_count"] == 1
    assert cycle_res["error_count"] == 0

    final_stats = synapse.get_queue_stats()
    assert final_stats["PENDING"] == 0
    assert final_stats["COMPLETED"] == 1
