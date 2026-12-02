"""Bi-Temporal Intelligence Model for HomePilot.

Implements Deliverable 3 of HomePilot Research Intelligence Architecture v2.
Tracks two orthogonal timelines:
1. Transaction Time: When the system recorded or superseded an assertion.
2. Valid Time: When the fact or policy is true in the real world (effective to expiry).
"""

from enum import Enum
from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel, Field


class LifecycleStatus(str, Enum):
    DRAFT = "draft"
    PROPOSED = "proposed"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REPEALED = "repealed"


class TransactionTime(BaseModel):
    recorded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when fact was ingested into HomePilot"
    )
    superseded_at: Optional[datetime] = Field(
        default=None,
        description="Timestamp when a newer record superseded this fact in storage"
    )
    recorded_by: str = Field(
        default="pipeline_harvester",
        description="Agent or process that recorded the transaction"
    )


class ValidTime(BaseModel):
    effective_date: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Start date when policy/rate becomes legally binding"
    )
    expiry_date: Optional[datetime] = Field(
        default=None,
        description="End date of scheme, sunset clause, or rate validity"
    )
    review_date: Optional[datetime] = Field(
        default=None,
        description="Scheduled date when policy must be re-verified"
    )


class BiTemporalRecord(BaseModel):
    transaction_time: TransactionTime = Field(default_factory=TransactionTime)
    valid_time: ValidTime = Field(default_factory=ValidTime)
    lifecycle_status: LifecycleStatus = Field(
        default=LifecycleStatus.ACTIVE,
        description="Current legal/operational lifecycle state"
    )

    def is_active_at(self, target_date: Optional[datetime] = None) -> bool:
        """Evaluates whether the fact was in force at target_date (defaults to current UTC time)."""
        check_time = target_date or datetime.now(timezone.utc)
        if self.lifecycle_status in [LifecycleStatus.REPEALED, LifecycleStatus.SUPERSEDED]:
            return False

        if check_time < self.valid_time.effective_date:
            return False

        if self.valid_time.expiry_date and check_time > self.valid_time.expiry_date:
            return False

        return True

    def is_current(self) -> bool:
        """Evaluates whether this is the currently active version in transaction time."""
        return self.transaction_time.superseded_at is None and self.lifecycle_status == LifecycleStatus.ACTIVE

    def supersede(self, superseded_at: Optional[datetime] = None, recorded_by: str = "pipeline_supervisor") -> None:
        """Marks the current record as superseded by a newer transaction."""
        self.transaction_time.superseded_at = superseded_at or datetime.now(timezone.utc)
        self.transaction_time.recorded_by = recorded_by
        self.lifecycle_status = LifecycleStatus.SUPERSEDED
