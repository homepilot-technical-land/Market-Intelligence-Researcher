import os
import uuid
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class SynapseManager:
    """Manages the MongoDB `synapse_queue` asynchronous task state machine,
    routing tasks bidirectionally between Exa AI, Firecrawl, and xAI Grok.
    
    Provides deterministic in-memory queue fallback for offline test environments.
    """

    TASK_TYPES = [
        "FIRECRAWL_BATCH_SCRAPE",
        "EXA_NEURAL_HUNT",
        "EXA_SIMILARITY_EXPANSION",
        "GROK_DIRECTIVE",
        "STATUTORY_ADJUDICATION"
    ]

    PRIORITIES = {
        "critical": 1,
        "high": 2,
        "normal": 3,
        "low": 4
    }

    def __init__(self, mongo_manager: Optional[Any] = None):
        self.mongo_manager = mongo_manager
        self.collection = None
        self._memory_queue: List[Dict[str, Any]] = []
        self._connect()

    def _connect(self):
        """Attempts to connect to MongoDB synapse_queue collection."""
        if self.mongo_manager:
            try:
                db = self.mongo_manager.get_database()
                if db is not None:
                    self.collection = db["synapse_queue"]
                    logger.info("Connected SynapseManager to MongoDB synapse_queue collection.")
                    return
            except Exception as e:
                logger.warning(f"Could not connect to MongoDB for synapse_queue: {e}")
        
        logger.info("SynapseManager operating with in-memory task queue.")
        self.collection = None

    def enqueue_task(
        self,
        task_type: str,
        payload: Dict[str, Any],
        priority: int = 2,
        source_engine: str = "mesh_director",
        target_engine: str = "exa"
    ) -> str:
        """Enqueues a new inter-engine task."""
        if task_type not in self.TASK_TYPES:
            raise ValueError(f"Unknown task_type: {task_type}. Allowed: {self.TASK_TYPES}")

        task_id = f"syn_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        task_doc = {
            "task_id": task_id,
            "task_type": task_type,
            "status": "PENDING",
            "priority": max(1, min(4, int(priority))),
            "source_engine": source_engine,
            "target_engine": target_engine,
            "payload": payload,
            "created_at": now_iso,
            "started_at": None,
            "completed_at": None,
            "result": None,
            "error": None
        }

        if self.collection is not None:
            try:
                self.collection.insert_one(task_doc)
                return task_id
            except Exception as e:
                logger.error(f"Failed to insert task {task_id} into MongoDB: {e}. Falling back to memory.")

        self._memory_queue.append(task_doc)
        return task_id

    def dequeue_task(self, target_engine: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Dequeues the highest priority PENDING task for the target engine."""
        now_iso = datetime.now(timezone.utc).isoformat()

        if self.collection is not None:
            try:
                query = {"status": "PENDING"}
                if target_engine:
                    query["target_engine"] = target_engine

                # Atomic find and update
                task = self.collection.find_one_and_update(
                    query,
                    {"$set": {"status": "IN_PROGRESS", "started_at": now_iso}},
                    sort=[("priority", 1), ("created_at", 1)]
                )
                if task:
                    task["_id"] = str(task["_id"])
                    return task
            except Exception as e:
                logger.error(f"Failed to dequeue task from MongoDB: {e}")

        # In-memory queue search
        pending_tasks = [
            t for t in self._memory_queue
            if t["status"] == "PENDING" and (not target_engine or t["target_engine"] == target_engine)
        ]
        if not pending_tasks:
            return None

        # Sort by priority (1 is highest) then created_at
        pending_tasks.sort(key=lambda x: (x["priority"], x["created_at"]))
        target_task = pending_tasks[0]
        target_task["status"] = "IN_PROGRESS"
        target_task["started_at"] = now_iso
        return target_task

    def complete_task(self, task_id: str, result: Dict[str, Any]) -> bool:
        """Marks an in-progress task as COMPLETED with execution results and 30-day TTL timestamp."""
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        if self.collection is not None:
            try:
                res = self.collection.update_one(
                    {"task_id": task_id},
                    {"$set": {"status": "COMPLETED", "completed_at": now_iso, "completed_at_dt": now_dt, "result": result}}
                )
                if res.modified_count > 0:
                    return True
            except Exception as e:
                logger.error(f"Failed to complete task {task_id} in MongoDB: {e}")

        for t in self._memory_queue:
            if t["task_id"] == task_id:
                t["status"] = "COMPLETED"
                t["completed_at"] = now_iso
                t["completed_at_dt"] = now_dt
                t["result"] = result
                return True
        return False

    def fail_task(self, task_id: str, error: str) -> bool:
        """Marks an in-progress task as FAILED with error diagnostic and 30-day TTL timestamp."""
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        if self.collection is not None:
            try:
                res = self.collection.update_one(
                    {"task_id": task_id},
                    {"$set": {"status": "FAILED", "completed_at": now_iso, "completed_at_dt": now_dt, "error": error}}
                )
                if res.modified_count > 0:
                    return True
            except Exception as e:
                logger.error(f"Failed to fail task {task_id} in MongoDB: {e}")

        for t in self._memory_queue:
            if t["task_id"] == task_id:
                t["status"] = "FAILED"
                t["completed_at"] = now_iso
                t["completed_at_dt"] = now_dt
                t["error"] = error
                return True
        return False

    def purge_expired_tasks(self, retention_days: int = 30, reference_time: Optional[datetime] = None) -> int:
        """Rule 3 (1-Month / 30-Day TTL on finished tasks):
        Removes COMPLETED/FAILED tasks older than `retention_days` (default 30 days)
        for memory-mode queues and explicit housekeeping (MongoDB enforces this natively via TTL index).
        """
        now_dt = reference_time or datetime.now(timezone.utc)
        cutoff = now_dt - timedelta(days=retention_days)
        purged = 0

        if self.collection is not None:
            try:
                res = self.collection.delete_many({
                    "status": {"$in": ["COMPLETED", "FAILED"]},
                    "completed_at_dt": {"$lte": cutoff}
                })
                purged += res.deleted_count
            except Exception as e:
                logger.warning(f"Failed to purge expired synapse tasks in MongoDB: {e}")

        kept = []
        for t in self._memory_queue:
            if t["status"] in ("COMPLETED", "FAILED") and isinstance(t.get("completed_at_dt"), datetime):
                c_dt = t["completed_at_dt"]
                c_aware = c_dt if c_dt.tzinfo else c_dt.replace(tzinfo=timezone.utc)
                if c_aware <= cutoff:
                    if self.collection is None:
                        purged += 1
                    continue
            kept.append(t)
        self._memory_queue = kept
        return purged

    def get_queue_stats(self) -> Dict[str, int]:
        """Returns counts of tasks grouped by status."""
        stats = {"PENDING": 0, "IN_PROGRESS": 0, "COMPLETED": 0, "FAILED": 0}

        if self.collection is not None:
            try:
                pipeline = [{"$group": {"_id": "$status", "count": {"$sum": 1}}}]
                for entry in self.collection.aggregate(pipeline):
                    status = entry["_id"]
                    if status in stats:
                        stats[status] = entry["count"]
                return stats
            except Exception as e:
                logger.error(f"Failed to get queue stats from MongoDB: {e}")

        for t in self._memory_queue:
            s = t["status"]
            if s in stats:
                stats[s] += 1
        return stats

    def clear(self):
        """Clears all tasks (for testing purposes)."""
        if self.collection is not None:
            try:
                self.collection.delete_many({})
            except Exception:
                pass
        self._memory_queue.clear()
