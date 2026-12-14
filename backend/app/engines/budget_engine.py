"""BudgetEngine - Deterministic Travel Budget Validation Engine.

Pure Python, deterministic validation for travel budgets.
Validates planned expenses against overall budget limits, segregates
verified provider costs (e.g., Duffel flights/hotels) from estimated costs,
and produces actionable feedback for the LangGraph revision loop.
"""

from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence
from pydantic import BaseModel, Field, field_validator


class BudgetItemCategory(str, Enum):
    FLIGHT = "flight"
    HOTEL = "hotel"
    ACTIVITY = "activity"
    FOOD = "food"
    TRANSPORT = "transport"
    OTHER = "other"


def to_decimal(val: Any) -> Decimal:
    """Safely converts numeric or string values to 2-decimal-place Decimal."""
    if val is None:
        return Decimal("0.00")
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


class BudgetItemInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Item or activity name")
    category: str = Field(default=BudgetItemCategory.OTHER.value, description="Expense category")
    amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), description="Cost amount")
    currency: str = Field(default="USD", min_length=3, max_length=3, description="ISO currency code")
    is_verified: bool = Field(
        default=False,
        description="True if verified via provider API (e.g. Duffel), False if estimated",
    )
    day_number: Optional[int] = Field(None, ge=1, description="Day number of the item if applicable")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Additional item metadata")

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        clean = (v or "USD").strip().upper()
        if not clean.isalpha() or len(clean) != 3:
            raise ValueError("Currency must be a 3-letter ISO code")
        return clean

    @field_validator("category")
    @classmethod
    def normalize_category(cls, v: str) -> str:
        clean = (v or "other").strip().lower()
        valid = {c.value for c in BudgetItemCategory}
        return clean if clean in valid else BudgetItemCategory.OTHER.value

    @field_validator("amount", mode="before")
    @classmethod
    def coerce_amount(cls, v: Any) -> Decimal:
        return to_decimal(v)


class BudgetCategorySummary(BaseModel):
    category: str
    total_amount: Decimal
    verified_amount: Decimal
    estimated_amount: Decimal
    percentage_of_total: float
    item_count: int


class BudgetValidationResult(BaseModel):
    is_valid: bool
    total_budget: Decimal
    currency: str
    total_cost: Decimal
    verified_total: Decimal
    estimated_total: Decimal
    variance: Decimal  # positive = surplus, negative = deficit
    utilization_percentage: float
    by_category: Dict[str, BudgetCategorySummary]
    violations: List[str]
    warnings: List[str]
    suggestions: List[str]


class BudgetEngine:
    """Deterministic budget calculation and validation engine."""

    def __init__(self, warning_threshold_pct: float = 95.0):
        """
        Args:
            warning_threshold_pct: Percentage threshold of budget at which to issue a warning.
        """
        self.warning_threshold_pct = warning_threshold_pct

    def validate(
        self,
        total_budget: Any,
        currency: str,
        items: Sequence[BudgetItemInput],
    ) -> BudgetValidationResult:
        """Validates a list of budget items against the total budget limit.

        Args:
            total_budget: Target total budget (Decimal, int, float, or str).
            currency: Expected ISO currency code (e.g. "USD").
            items: Sequence of BudgetItemInput items.

        Returns:
            BudgetValidationResult with deterministic calculations and actionable feedback.
        """
        norm_currency = (currency or "USD").strip().upper()
        budget_dec = to_decimal(total_budget)

        violations: List[str] = []
        warnings: List[str] = []
        suggestions: List[str] = []

        if budget_dec < Decimal("0.00"):
            violations.append(f"Total budget cannot be negative: {budget_dec}")
            budget_dec = Decimal("0.00")

        # Category accumulation
        cat_verified: Dict[str, Decimal] = {}
        cat_estimated: Dict[str, Decimal] = {}
        cat_counts: Dict[str, int] = {}

        verified_total = Decimal("0.00")
        estimated_total = Decimal("0.00")

        for item in items:
            cat = item.category
            amt = item.amount

            # Currency mismatch check
            if item.currency != norm_currency:
                warnings.append(
                    f"Item '{item.name}' currency '{item.currency}' differs from trip currency '{norm_currency}'."
                )

            if cat not in cat_verified:
                cat_verified[cat] = Decimal("0.00")
                cat_estimated[cat] = Decimal("0.00")
                cat_counts[cat] = 0

            cat_counts[cat] += 1

            if item.is_verified:
                verified_total += amt
                cat_verified[cat] += amt
            else:
                estimated_total += amt
                cat_estimated[cat] += amt

        total_cost = (verified_total + estimated_total).quantize(Decimal("0.01"))
        variance = (budget_dec - total_cost).quantize(Decimal("0.01"))

        # Utilization calculation
        if budget_dec > Decimal("0.00"):
            utilization_pct = float(
                ((total_cost / budget_dec) * Decimal("100")).quantize(Decimal("0.01"))
            )
        else:
            utilization_pct = 100.0 if total_cost > Decimal("0.00") else 0.0

        # Construct category summaries
        by_category: Dict[str, BudgetCategorySummary] = {}
        all_categories = sorted(set(cat_counts.keys()))

        for cat in all_categories:
            v_amt = cat_verified.get(cat, Decimal("0.00"))
            e_amt = cat_estimated.get(cat, Decimal("0.00"))
            cat_tot = v_amt + e_amt
            pct = float(((cat_tot / total_cost) * Decimal("100")).quantize(Decimal("0.01"))) if total_cost > Decimal("0.00") else 0.0

            by_category[cat] = BudgetCategorySummary(
                category=cat,
                total_amount=cat_tot,
                verified_amount=v_amt,
                estimated_amount=e_amt,
                percentage_of_total=pct,
                item_count=cat_counts[cat],
            )

        # Validity and Violation rules
        is_valid = True
        if budget_dec > Decimal("0.00") and total_cost > budget_dec:
            is_valid = False
            overrun = total_cost - budget_dec
            violations.append(
                f"Budget exceeded by {overrun:.2f} {norm_currency}. "
                f"Total cost: {total_cost:.2f} {norm_currency}, "
                f"Budget limit: {budget_dec:.2f} {norm_currency} "
                f"({utilization_pct:.1f}% utilized)."
            )

            # Generate actionable suggestions for the revision agent
            highest_category = max(by_category.items(), key=lambda kv: kv[1].total_amount, default=None)
            if highest_category:
                suggestions.append(
                    f"Highest expense is '{highest_category[0]}' at {highest_category[1].total_amount:.2f} {norm_currency} "
                    f"({highest_category[1].percentage_of_total:.1f}% of total). Consider lower-cost alternatives."
                )

            # Suggest adjusting estimated activities if they exist
            if estimated_total > Decimal("0.00"):
                suggestions.append(
                    f"Estimated flexible expenses total {estimated_total:.2f} {norm_currency}. "
                    f"Trimming activities or dining can save up to {min(estimated_total, overrun):.2f} {norm_currency}."
                )

        elif budget_dec > Decimal("0.00") and utilization_pct >= self.warning_threshold_pct:
            warnings.append(
                f"Budget utilization is high at {utilization_pct:.1f}% "
                f"({total_cost:.2f} of {budget_dec:.2f} {norm_currency})."
            )

        return BudgetValidationResult(
            is_valid=is_valid,
            total_budget=budget_dec,
            currency=norm_currency,
            total_cost=total_cost,
            verified_total=verified_total,
            estimated_total=estimated_total,
            variance=variance,
            utilization_percentage=utilization_pct,
            by_category=by_category,
            violations=violations,
            warnings=warnings,
            suggestions=suggestions,
        )

    def from_offers_and_itinerary(
        self,
        total_budget: Any,
        currency: str,
        flights: Optional[Sequence[Any]] = None,
        hotels: Optional[Sequence[Any]] = None,
        itinerary_days: Optional[Sequence[Any]] = None,
    ) -> BudgetValidationResult:
        """Helper to build BudgetItemInput items directly from flights, hotels, and itinerary days."""
        items: List[BudgetItemInput] = []

        # Verified flights
        if flights:
            for flight in flights:
                price = getattr(flight, "price", 0.0)
                curr = getattr(flight, "currency", currency)
                airline = getattr(flight, "airline_name", "Flight")
                items.append(
                    BudgetItemInput(
                        name=f"Flight: {airline}",
                        category=BudgetItemCategory.FLIGHT.value,
                        amount=price,
                        currency=curr,
                        is_verified=True,
                        metadata={"type": "flight"},
                    )
                )

        # Verified hotels
        if hotels:
            for hotel in hotels:
                price = getattr(hotel, "price", 0.0)
                curr = getattr(hotel, "currency", currency)
                hotel_name = getattr(hotel, "accommodation_name", "Hotel Stay")
                items.append(
                    BudgetItemInput(
                        name=f"Hotel: {hotel_name}",
                        category=BudgetItemCategory.HOTEL.value,
                        amount=price,
                        currency=curr,
                        is_verified=True,
                        metadata={"type": "hotel"},
                    )
                )

        # Itinerary items
        if itinerary_days:
            for day in itinerary_days:
                day_num = getattr(day, "day_number", None)
                if isinstance(day, dict):
                    day_num = day.get("day_number", 1)
                    act_list = day.get("items", [])
                else:
                    act_list = getattr(day, "items", [])

                for act in act_list:
                    if isinstance(act, dict):
                        act_name = act.get("activity_name", act.get("name", "Activity"))
                        cat = act.get("category", "activity")
                        cost = act.get("estimated_cost", act.get("cost", 0.0))
                        curr = act.get("currency", currency)
                    else:
                        act_name = getattr(act, "activity_name", getattr(act, "name", "Activity"))
                        cat = getattr(act, "category", "activity")
                        cost = getattr(act, "estimated_cost", getattr(act, "cost", 0.0))
                        curr = getattr(act, "currency", currency)

                    items.append(
                        BudgetItemInput(
                            name=act_name,
                            category=cat,
                            amount=cost,
                            currency=curr,
                            is_verified=False,
                            day_number=day_num,
                        )
                    )

        return self.validate(total_budget=total_budget, currency=currency, items=items)

