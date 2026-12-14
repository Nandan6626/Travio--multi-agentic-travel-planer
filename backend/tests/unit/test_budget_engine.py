"""Unit tests for BudgetEngine.

Validates deterministic budget calculations, category breakdown,
verified vs estimated segregation, threshold warnings, and revision feedback.
"""

from decimal import Decimal
import pytest
from app.engines.budget_engine import (
    BudgetEngine,
    BudgetItemInput,
    BudgetItemCategory,
    BudgetValidationResult,
)


@pytest.fixture
def budget_engine():
    return BudgetEngine(warning_threshold_pct=90.0)


def test_budget_within_limit_is_valid(budget_engine):
    items = [
        BudgetItemInput(
            name="Flight to Paris",
            category=BudgetItemCategory.FLIGHT.value,
            amount=Decimal("450.00"),
            currency="USD",
            is_verified=True,
        ),
        BudgetItemInput(
            name="Hotel Stay",
            category=BudgetItemCategory.HOTEL.value,
            amount=Decimal("350.00"),
            currency="USD",
            is_verified=True,
        ),
        BudgetItemInput(
            name="Louvre Museum",
            category=BudgetItemCategory.ACTIVITY.value,
            amount=Decimal("40.00"),
            currency="USD",
            is_verified=False,
        ),
    ]

    result = budget_engine.validate(total_budget=1000.0, currency="USD", items=items)

    assert result.is_valid is True
    assert result.total_cost == Decimal("840.00")
    assert result.verified_total == Decimal("800.00")
    assert result.estimated_total == Decimal("40.00")
    assert result.variance == Decimal("160.00")
    assert result.utilization_percentage == 84.0
    assert len(result.violations) == 0
    assert len(result.warnings) == 0


def test_budget_exceeded_returns_invalid_with_violations(budget_engine):
    items = [
        BudgetItemInput(
            name="Flight",
            category="flight",
            amount=Decimal("800.00"),
            is_verified=True,
        ),
        BudgetItemInput(
            name="Luxury Hotel",
            category="hotel",
            amount=Decimal("600.00"),
            is_verified=True,
        ),
    ]

    result = budget_engine.validate(total_budget=1000.0, currency="USD", items=items)

    assert result.is_valid is False
    assert result.total_cost == Decimal("1400.00")
    assert result.variance == Decimal("-400.00")
    assert result.utilization_percentage == 140.0
    assert len(result.violations) == 1
    assert "Budget exceeded by 400.00 USD" in result.violations[0]
    assert len(result.suggestions) > 0


def test_budget_high_utilization_warning(budget_engine):
    # warning threshold is 90%
    items = [
        BudgetItemInput(name="Hotel", category="hotel", amount=Decimal("920.00")),
    ]

    result = budget_engine.validate(total_budget=1000.0, currency="USD", items=items)

    assert result.is_valid is True
    assert result.utilization_percentage == 92.0
    assert len(result.violations) == 0
    assert len(result.warnings) == 1
    assert "utilization is high at 92.0%" in result.warnings[0]


def test_currency_mismatch_warning(budget_engine):
    items = [
        BudgetItemInput(name="Local Museum", category="activity", amount=Decimal("25.00"), currency="EUR"),
    ]

    result = budget_engine.validate(total_budget=500.0, currency="USD", items=items)

    assert len(result.warnings) == 1
    assert "differs from trip currency 'USD'" in result.warnings[0]


def test_empty_items_is_valid(budget_engine):
    result = budget_engine.validate(total_budget=500.0, currency="USD", items=[])

    assert result.is_valid is True
    assert result.total_cost == Decimal("0.00")
    assert result.variance == Decimal("500.00")
    assert result.utilization_percentage == 0.0
    assert len(result.violations) == 0


def test_negative_budget_records_violation(budget_engine):
    result = budget_engine.validate(total_budget=-100.0, currency="USD", items=[])

    assert len(result.violations) == 1
    assert "Total budget cannot be negative" in result.violations[0]


def test_category_summaries_calculation(budget_engine):
    items = [
        BudgetItemInput(name="Flight 1", category="flight", amount=Decimal("300.00"), is_verified=True),
        BudgetItemInput(name="Dinner", category="food", amount=Decimal("50.00"), is_verified=False),
        BudgetItemInput(name="Lunch", category="food", amount=Decimal("30.00"), is_verified=False),
    ]

    result = budget_engine.validate(total_budget=500.0, currency="USD", items=items)

    assert "flight" in result.by_category
    assert "food" in result.by_category

    food_summary = result.by_category["food"]
    assert food_summary.item_count == 2
    assert food_summary.total_amount == Decimal("80.00")
    assert food_summary.verified_amount == Decimal("0.00")
    assert food_summary.estimated_amount == Decimal("80.00")
    assert food_summary.percentage_of_total == pytest.approx(21.05, abs=0.1)


def test_from_offers_and_itinerary_helper(budget_engine):
    class MockFlight:
        price = Decimal("250.00")
        currency = "USD"
        airline_name = "Delta Air Lines"

    class MockHotel:
        price = Decimal("300.00")
        currency = "USD"
        accommodation_name = "Grand Hotel"

    mock_days = [
        {
            "day_number": 1,
            "items": [
                {"activity_name": "City Tour", "category": "activity", "estimated_cost": Decimal("40.00"), "currency": "USD"},
                {"activity_name": "Welcome Dinner", "category": "food", "estimated_cost": Decimal("60.00"), "currency": "USD"},
            ],
        }
    ]

    result = budget_engine.from_offers_and_itinerary(
        total_budget=700.0,
        currency="USD",
        flights=[MockFlight()],
        hotels=[MockHotel()],
        itinerary_days=mock_days,
    )

    assert result.is_valid is True
    assert result.total_cost == Decimal("650.00")
    assert result.verified_total == Decimal("550.00")
    assert result.estimated_total == Decimal("100.00")
    assert result.variance == Decimal("50.00")
    assert len(result.violations) == 0

