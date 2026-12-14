"""Travio AI - Deterministic Validation Engines.

This package contains pure Python, deterministic validation engines:
- BudgetEngine: Validates travel budgets, verified travel offers vs estimated costs, and spending breakdowns.
- ScheduleEngine: Validates activity sequencing, overlap detection, transit buffers, and pacing.
"""

from app.engines.budget_engine import (
    BudgetEngine,
    BudgetItemInput,
    BudgetItemCategory,
    BudgetCategorySummary,
    BudgetValidationResult,
)
from app.engines.schedule_engine import (
    ScheduleEngine,
    ScheduledActivityInput,
    DayScheduleInput,
    DayScheduleSummary,
    ScheduleValidationResult,
)

__all__ = [
    "BudgetEngine",
    "BudgetItemInput",
    "BudgetItemCategory",
    "BudgetCategorySummary",
    "BudgetValidationResult",
    "ScheduleEngine",
    "ScheduledActivityInput",
    "DayScheduleInput",
    "DayScheduleSummary",
    "ScheduleValidationResult",
]

