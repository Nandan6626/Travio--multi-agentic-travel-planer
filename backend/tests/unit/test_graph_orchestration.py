"""Unit tests for LangGraph multi-agent orchestration and bounded revision loop.

Tests:
1. Complete successful graph execution.
2. Missing optional flight origin.
3. Missing hotel dates.
4. Provider failures resilience.
5. Clarification branch termination.
6. Revision loop on budget overrun.
7. Revision loop on schedule collision.
8. Maximum three revision attempts limit.
9. Graph state consistency.
"""

from decimal import Decimal
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.agents.state import TravelPlanningState
from app.agents.schemas import (
    ParsedTravelIntent,
    PlacesAgentOutput,
    WeatherAgentOutput,
    FlightAgentOutput,
    HotelAgentOutput,
    GeneratedItinerary,
    GeneratedDay,
    GeneratedActivity,
)
from app.agents.intent_agent import IntentParserAgent
from app.agents.places_agent import PlacesAgent
from app.agents.weather_agent import WeatherAgent
from app.agents.flight_agent import FlightAgent
from app.agents.hotel_agent import HotelAgent
from app.agents.itinerary_agent import ItineraryAgent
from app.engines.budget_engine import BudgetEngine
from app.engines.schedule_engine import ScheduleEngine
from app.agents.graph import create_travel_planning_graph


@pytest.fixture
def mock_intent_agent():
    agent = MagicMock(spec=IntentParserAgent)
    return agent


@pytest.fixture
def mock_places_agent():
    agent = MagicMock(spec=PlacesAgent)
    return agent


@pytest.fixture
def mock_weather_agent():
    agent = MagicMock(spec=WeatherAgent)
    return agent


@pytest.fixture
def mock_flight_agent():
    agent = MagicMock(spec=FlightAgent)
    return agent


@pytest.fixture
def mock_hotel_agent():
    agent = MagicMock(spec=HotelAgent)
    return agent


@pytest.fixture
def mock_itinerary_agent():
    agent = MagicMock(spec=ItineraryAgent)
    return agent


@pytest.mark.asyncio
async def test_complete_successful_graph_execution(
    mock_intent_agent,
    mock_places_agent,
    mock_weather_agent,
    mock_flight_agent,
    mock_hotel_agent,
    mock_itinerary_agent,
):
    # Setup intent
    mock_intent = ParsedTravelIntent(
        destination="Tokyo",
        origin="SFO",
        start_date="2026-05-01",
        end_date="2026-05-03",
        total_budget=5000.0,
        currency="USD",
        needs_clarification=False,
    )
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Tokyo",
        "origin": "SFO",
        "start_date": "2026-05-01",
        "end_date": "2026-05-03",
        "total_budget": 5000.0,
        "currency": "USD",
        "needs_clarification": False,
        "status": "planning",
    }

    mock_places_agent.side_effect = lambda state: {
        "places_results": [{"name": "Senso-ji", "category": "attraction"}],
        "destination_coordinates": {"latitude": 35.6762, "longitude": 139.6503},
    }

    mock_weather_agent.side_effect = lambda state: {
        "weather_results": {"current": {"temperature_celsius": 20.0}},
    }

    mock_flight_agent.side_effect = lambda state: {
        "flight_offers": [{"price": Decimal("800.00"), "currency": "USD", "airline_name": "ANA"}],
    }

    mock_hotel_agent.side_effect = lambda state: {
        "hotel_offers": [{"price": Decimal("600.00"), "currency": "USD", "accommodation_name": "Tokyo Hotel"}],
    }

    mock_itinerary = GeneratedItinerary(
        trip_title="Tokyo 3-Day Explorer",
        destination="Tokyo",
        total_days=3,
        currency="USD",
        days=[
            GeneratedDay(
                day_number=1,
                date="2026-05-01",
                theme="Historic Asakusa",
                activities=[
                    GeneratedActivity(
                        activity_name="Senso-ji Temple",
                        start_time="10:00",
                        end_time="12:00",
                        duration_minutes=120,
                        estimated_cost=20.0,
                    ),
                    GeneratedActivity(
                        activity_name="Ueno Park",
                        start_time="13:00",
                        end_time="15:00",
                        duration_minutes=120,
                        estimated_cost=15.0,
                    ),
                ],
            )
        ],
    )
    mock_itinerary_agent.side_effect = lambda state: {
        "itinerary_preview": mock_itinerary.model_dump(),
    }

    graph = create_travel_planning_graph(
        intent_agent=mock_intent_agent,
        places_agent=mock_places_agent,
        weather_agent=mock_weather_agent,
        flight_agent=mock_flight_agent,
        hotel_agent=mock_hotel_agent,
        itinerary_agent=mock_itinerary_agent,
    )

    initial_state: TravelPlanningState = {
        "user_request": "Trip to Tokyo from SFO with $5000 budget May 1 to May 3.",
    }

    final_state = await graph.ainvoke(initial_state)

    assert final_state["destination"] == "Tokyo"
    assert final_state["is_approved"] is True
    assert final_state["status"] == "ready"
    assert final_state["budget_validation"]["is_valid"] is True
    assert final_state["schedule_validation"]["is_valid"] is True
    assert len(final_state["places_results"]) == 1
    assert len(final_state["flight_offers"]) == 1
    assert len(final_state["hotel_offers"]) == 1


@pytest.mark.asyncio
async def test_clarification_stops_early_at_end(mock_intent_agent):
    mock_intent_agent.side_effect = lambda state: {
        "needs_clarification": True,
        "missing_fields": ["destination"],
        "clarification_questions": ["Where would you like to travel?"],
        "status": "needs_clarification",
    }

    graph = create_travel_planning_graph(intent_agent=mock_intent_agent)

    initial_state: TravelPlanningState = {
        "user_request": "I want to go on vacation next week.",
    }

    final_state = await graph.ainvoke(initial_state)

    assert final_state["needs_clarification"] is True
    assert "destination" in final_state["missing_fields"]
    # Should not have reached itinerary generation
    assert final_state.get("itinerary_preview") is None


@pytest.mark.asyncio
async def test_missing_optional_flight_origin_bypasses_flights_cleanly(mock_intent_agent):
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Lisbon",
        "origin": None,  # No origin
        "start_date": "2026-06-01",
        "end_date": "2026-06-03",
        "needs_clarification": False,
        "status": "planning",
    }

    graph = create_travel_planning_graph(intent_agent=mock_intent_agent)

    final_state = await graph.ainvoke({"user_request": "Plan a trip to Lisbon June 1 to June 3."})

    assert final_state["destination"] == "Lisbon"
    assert final_state["flight_offers"] == []
    assert any("skipping flight search" in log for log in final_state.get("agent_logs", []))


@pytest.mark.asyncio
async def test_missing_hotel_dates_bypasses_hotels_cleanly(mock_intent_agent):
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Prague",
        "start_date": None,  # No dates
        "end_date": None,
        "needs_clarification": False,
        "status": "planning",
    }

    graph = create_travel_planning_graph(intent_agent=mock_intent_agent)

    final_state = await graph.ainvoke({"user_request": "Things to do in Prague."})

    assert final_state["destination"] == "Prague"
    assert final_state["hotel_offers"] == []


@pytest.mark.asyncio
async def test_provider_failure_resilience(mock_intent_agent, mock_places_agent):
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Dublin",
        "needs_clarification": False,
        "status": "planning",
    }
    # Simulate places provider error
    mock_places_agent.side_effect = lambda state: {
        "places_results": [],
        "errors": ["[PlacesAgent] Geoapify rate limit reached"],
    }

    graph = create_travel_planning_graph(
        intent_agent=mock_intent_agent,
        places_agent=mock_places_agent,
    )

    final_state = await graph.ainvoke({"user_request": "Trip to Dublin"})

    # Graph should complete without crashing
    assert final_state["destination"] == "Dublin"
    assert final_state.get("itinerary_preview") is not None
    assert any("Geoapify rate limit reached" in err for err in final_state.get("errors", []))


@pytest.mark.asyncio
async def test_revision_loop_resolves_budget_overrun(mock_intent_agent, mock_itinerary_agent):
    mock_intent_agent.side_effect = lambda state: {
        "destination": "London",
        "total_budget": 100.0,  # Small budget
        "currency": "USD",
        "needs_clarification": False,
        "status": "planning",
    }

    # First attempt generates expensive activities ($200 total, exceeding $100 budget)
    initial_itin = GeneratedItinerary(
        trip_title="London Tour",
        destination="London",
        total_days=1,
        currency="USD",
        days=[
            GeneratedDay(
                day_number=1,
                theme="Highlights",
                activities=[
                    GeneratedActivity(
                        activity_name="VIP Tour",
                        start_time="10:00",
                        end_time="12:00",
                        duration_minutes=120,
                        estimated_cost=200.0,  # Exceeds $100 budget
                    )
                ],
            )
        ],
    )
    mock_itinerary_agent.side_effect = lambda state: {
        "itinerary_preview": initial_itin.model_dump(),
    }

    graph = create_travel_planning_graph(
        intent_agent=mock_intent_agent,
        itinerary_agent=mock_itinerary_agent,
    )

    final_state = await graph.ainvoke({"user_request": "London on $100 budget."})

    # Revision node should have adjusted flexible activities to fit under budget
    assert final_state["revision_count"] >= 1
    assert final_state["is_approved"] is True
    assert final_state["budget_validation"]["is_valid"] is True


@pytest.mark.asyncio
async def test_revision_loop_resolves_schedule_collision(mock_intent_agent, mock_itinerary_agent):
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Madrid",
        "needs_clarification": False,
        "status": "planning",
    }

    # Initial itinerary has overlapping activities (10:00-12:00 and 11:00-13:00)
    colliding_itin = GeneratedItinerary(
        trip_title="Madrid Tour",
        destination="Madrid",
        total_days=1,
        currency="USD",
        days=[
            GeneratedDay(
                day_number=1,
                theme="Art & City",
                activities=[
                    GeneratedActivity(
                        activity_name="Prado Museum",
                        start_time="10:00",
                        end_time="12:00",
                        duration_minutes=120,
                    ),
                    GeneratedActivity(
                        activity_name="Royal Palace",
                        start_time="11:00",  # Collision!
                        end_time="13:00",
                        duration_minutes=120,
                    ),
                ],
            )
        ],
    )
    mock_itinerary_agent.side_effect = lambda state: {
        "itinerary_preview": colliding_itin.model_dump(),
    }

    graph = create_travel_planning_graph(
        intent_agent=mock_intent_agent,
        itinerary_agent=mock_itinerary_agent,
    )

    final_state = await graph.ainvoke({"user_request": "Madrid day trip."})

    # Schedule collision should have triggered revision node and re-sequenced activities
    assert final_state["revision_count"] >= 1
    assert final_state["schedule_validation"]["is_valid"] is True
    assert final_state["is_approved"] is True


@pytest.mark.asyncio
async def test_maximum_three_revisions_bounded_termination(
    mock_intent_agent,
    mock_flight_agent,
    mock_itinerary_agent,
):
    # Total budget $500, but verified fixed flight is $1000 (impossible to fix by trimming activities)
    mock_intent_agent.side_effect = lambda state: {
        "destination": "Sydney",
        "origin": "LAX",
        "total_budget": 500.0,
        "currency": "USD",
        "needs_clarification": False,
        "status": "planning",
    }

    mock_flight_agent.side_effect = lambda state: {
        "flight_offers": [{"price": Decimal("1000.00"), "currency": "USD", "airline_name": "Qantas"}],
    }

    itin = GeneratedItinerary(
        trip_title="Sydney Highlights",
        destination="Sydney",
        total_days=1,
        currency="USD",
        days=[
            GeneratedDay(
                day_number=1,
                theme="Harbour",
                activities=[
                    GeneratedActivity(
                        activity_name="Harbour Bridge",
                        start_time="10:00",
                        end_time="11:30",
                        duration_minutes=90,
                        estimated_cost=0.0,
                    )
                ],
            )
        ],
    )
    mock_itinerary_agent.side_effect = lambda state: {
        "itinerary_preview": itin.model_dump(),
    }

    graph = create_travel_planning_graph(
        intent_agent=mock_intent_agent,
        flight_agent=mock_flight_agent,
        itinerary_agent=mock_itinerary_agent,
        max_revisions=3,
    )

    final_state = await graph.ainvoke({"user_request": "Trip to Sydney on $500."})

    # Must terminate after exactly 3 revisions
    assert final_state["revision_count"] == 3
    # Plan must remain unapproved and NOT falsely marked valid
    assert final_state["is_approved"] is False
    assert final_state["status"] == "ready_with_warnings"
    assert final_state["budget_validation"]["is_valid"] is False

