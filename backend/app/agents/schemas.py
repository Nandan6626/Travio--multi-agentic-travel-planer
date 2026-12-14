"""Pydantic Schemas for AI Agents and Structured Outputs.

Enforces strict type safety, prevents hallucinated data,
and structures outputs for all specialized worker agents in Milestone 5.
"""

from datetime import date
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class ParsedTravelIntent(BaseModel):
    """Structured output representation of parsed user travel requests."""

    destination: Optional[str] = Field(
        None,
        description="Target destination city, region, or country (e.g. 'Paris, France', 'Tokyo')",
    )
    origin: Optional[str] = Field(
        None,
        description="Departure airport IATA code or city (e.g. 'NYC', 'JFK', 'London')",
    )
    start_date: Optional[str] = Field(
        None,
        description="Trip departure/start date in ISO format YYYY-MM-DD",
    )
    end_date: Optional[str] = Field(
        None,
        description="Trip return/end date in ISO format YYYY-MM-DD",
    )
    duration_days: Optional[int] = Field(
        None,
        ge=1,
        le=60,
        description="Explicit duration in days if stated in the request",
    )
    total_budget: Optional[float] = Field(
        None,
        ge=0.0,
        description="Total budget limit if specified (must not be fabricated if missing)",
    )
    currency: str = Field(
        default="USD",
        min_length=3,
        max_length=3,
        description="ISO 3-letter currency code (e.g. USD, EUR, INR)",
    )
    traveler_count: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Number of travelers",
    )
    interests: List[str] = Field(
        default_factory=list,
        description="List of traveler interests (e.g. ['museums', 'local food', 'nature'])",
    )
    travel_style: Optional[str] = Field(
        default="balanced",
        description="Pacing style: 'relaxed', 'balanced', 'fast-paced', 'budget', 'luxury'",
    )
    needs_clarification: bool = Field(
        default=False,
        description="Set to True if essential information is missing or ambiguous",
    )
    missing_fields: List[str] = Field(
        default_factory=list,
        description="Names of missing required fields (e.g. ['destination', 'start_date'])",
    )
    clarification_questions: List[str] = Field(
        default_factory=list,
        description="Targeted questions to ask the user to clarify missing parameters",
    )

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        clean = (v or "USD").strip().upper()
        if not clean.isalpha() or len(clean) != 3:
            return "USD"
        return clean

    @field_validator("start_date", "end_date")
    @classmethod
    def validate_date_format(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        clean = v.strip()
        try:
            date.fromisoformat(clean)
            return clean
        except ValueError:
            return None

    @model_validator(mode="after")
    def check_completeness_and_order(self) -> "ParsedTravelIntent":
        # Check date ordering if both exist
        if self.start_date and self.end_date:
            try:
                s = date.fromisoformat(self.start_date)
                e = date.fromisoformat(self.end_date)
                if e < s:
                    self.needs_clarification = True
                    if "end_date" not in self.missing_fields:
                        self.missing_fields.append("end_date")
                    self.clarification_questions.append(
                        f"End date ({self.end_date}) cannot be before start date ({self.start_date}). Please confirm your travel dates."
                    )
            except ValueError:
                pass

        # If destination is missing, prompt for it
        if not self.destination or not self.destination.strip():
            self.needs_clarification = True
            if "destination" not in self.missing_fields:
                self.missing_fields.append("destination")
            if not any("destination" in q.lower() or "where" in q.lower() for q in self.clarification_questions):
                self.clarification_questions.append("Where would you like to travel?")

        return self


class PlacesAgentOutput(BaseModel):
    """Structured output returned by PlacesAgent."""

    destination: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    places: List[Dict[str, Any]] = Field(default_factory=list)
    categories_searched: List[str] = Field(default_factory=list)
    is_success: bool = True
    error_message: Optional[str] = None


class WeatherAgentOutput(BaseModel):
    """Structured output returned by WeatherAgent."""

    destination: str
    latitude: float
    longitude: float
    forecast: Optional[Dict[str, Any]] = None
    is_success: bool = True
    error_message: Optional[str] = None


class FlightAgentOutput(BaseModel):
    """Structured output returned by FlightAgent."""

    origin: Optional[str] = None
    destination: Optional[str] = None
    offers: List[Dict[str, Any]] = Field(default_factory=list)
    total_found: int = 0
    is_success: bool = True
    error_message: Optional[str] = None


class HotelAgentOutput(BaseModel):
    """Structured output returned by HotelAgent."""

    destination: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    offers: List[Dict[str, Any]] = Field(default_factory=list)
    total_found: int = 0
    is_success: bool = True
    error_message: Optional[str] = None


class GeneratedActivity(BaseModel):
    """Represents a single planned activity in an itinerary."""

    activity_name: str = Field(..., description="Activity title or venue name")
    category: str = Field(default="sightseeing", description="Category: sightseeing, dining, culture, etc.")
    start_time: str = Field(..., description="Start time in HH:MM format (24-hour)")
    end_time: str = Field(..., description="End time in HH:MM format (24-hour)")
    duration_minutes: int = Field(..., ge=0, description="Duration in minutes")
    estimated_cost: float = Field(default=0.0, ge=0.0, description="Estimated activity cost")
    currency: str = Field(default="USD", min_length=3, max_length=3, description="Currency code")
    location_name: Optional[str] = Field(None, description="Location or venue name")
    address: Optional[str] = Field(None, description="Physical address if known")
    latitude: Optional[float] = Field(None, description="Latitude")
    longitude: Optional[float] = Field(None, description="Longitude")
    opening_hours: Optional[str] = Field(None, description="Opening hours note if known")
    order_index: int = Field(default=0, ge=0, description="Order index in the day schedule")
    transit_duration_minutes: Optional[int] = Field(
        None, ge=0, description="Estimated transit time from previous activity"
    )


class GeneratedDay(BaseModel):
    """Represents one day of scheduled itinerary."""

    day_number: int = Field(..., ge=1, description="Day index (1, 2, ...)")
    date: Optional[str] = Field(None, description="Calendar date YYYY-MM-DD if determined")
    theme: str = Field(..., description="Theme or focus for the day")
    weather_summary: Optional[str] = Field(None, description="Weather forecast summary for this day if known")
    activities: List[GeneratedActivity] = Field(default_factory=list, description="Activities scheduled for this day")


class GeneratedItinerary(BaseModel):
    """Complete day-by-day generated travel plan."""

    trip_title: str = Field(..., description="Descriptive trip itinerary title")
    destination: str = Field(..., description="Target destination")
    total_days: int = Field(..., ge=1, description="Number of itinerary days")
    currency: str = Field(default="USD", min_length=3, max_length=3, description="Currency")
    days: List[GeneratedDay] = Field(default_factory=list, description="Days list")
    total_estimated_activities_cost: float = Field(
        default=0.0, ge=0.0, description="Sum of estimated activity and dining costs"
    )
    notes: Optional[str] = Field(None, description="General trip pacing tips and reminders")


