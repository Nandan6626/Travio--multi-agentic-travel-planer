"""TravelPlanningState - Shared Typed State for LangGraph Multi-Agent Workflow.

Defines the typed dictionary schema passed across all nodes in the
Travio AI travel planning graph, including intent, domain search results,
validation statuses, and revision history.
"""

from typing import TypedDict, Optional, List, Dict, Any, Annotated
import operator


class CoordinatesDict(TypedDict, total=False):
    latitude: float
    longitude: float


class TravelPlanningState(TypedDict, total=False):
    """Shared state for the LangGraph travel planning pipeline."""

    # 1. User & Session Context
    session_id: Optional[str]
    user_id: Optional[str]
    trip_id: Optional[str]
    user_request: str  # Raw user prompt

    # 2. Parsed Intent & Travel Preferences
    parsed_intent: Optional[Dict[str, Any]]
    destination: Optional[str]
    destination_coordinates: Optional[CoordinatesDict]
    origin: Optional[str]
    start_date: Optional[str]  # ISO format: YYYY-MM-DD
    end_date: Optional[str]    # ISO format: YYYY-MM-DD
    total_budget: Optional[float]
    currency: str              # e.g. "USD", "EUR"
    traveler_count: int
    interests: List[str]
    travel_style: Optional[str]
    preferences: Dict[str, Any]

    # 3. Clarification Flow
    needs_clarification: bool
    missing_fields: List[str]
    clarification_questions: List[str]

    # 4. Domain Agent Results (Real Provider Data)
    places_results: List[Dict[str, Any]]
    weather_results: Optional[Dict[str, Any]]
    flight_offers: List[Dict[str, Any]]
    hotel_offers: List[Dict[str, Any]]

    # 5. Itinerary & Validation
    itinerary_preview: Optional[Dict[str, Any]]
    budget_validation: Optional[Dict[str, Any]]
    schedule_validation: Optional[Dict[str, Any]]

    # 6. Revision Loop Guard
    revision_count: int
    max_revisions: int
    revision_notes: List[str]
    is_approved: bool

    # 7. Workflow Metadata & Errors
    status: str  # "planning", "needs_clarification", "ready", "revision", "failed"
    errors: Annotated[List[str], operator.add]
    agent_logs: Annotated[List[str], operator.add]

