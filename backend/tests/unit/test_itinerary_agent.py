"""Unit tests for ItineraryAgent.

Tests day-wise itinerary synthesis, POI allocation, schedule slot assignment,
OSRM transit duration estimation, and deterministic fallback generation.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from app.providers.routing.osrm_adapter import OSRMAdapter
from app.schemas.routing import Coordinate, RouteCalculateResponse
from app.agents.schemas import (
    GeneratedItinerary,
    GeneratedDay,
    GeneratedActivity,
)
from app.agents.itinerary_agent import ItineraryAgent
from app.agents.state import TravelPlanningState


@pytest.fixture
def mock_routing_adapter():
    adapter = MagicMock(spec=OSRMAdapter)
    mock_resp = RouteCalculateResponse(
        distance_meters=3500.0,
        distance_km=3.5,
        duration_seconds=900.0,
        duration_minutes=15.0,
        is_traffic_adjusted=False,
    )
    adapter.calculate_route = AsyncMock(return_value=mock_resp)
    return adapter


@pytest.mark.asyncio
async def test_itinerary_agent_deterministic_generation(mock_routing_adapter):
    mock_places = [
        {"name": "Louvre Museum", "category": "entertainment.museum", "latitude": 48.8606, "longitude": 2.3376, "opening_hours": "09:00 - 18:00"},
        {"name": "Cafe de Flore", "category": "catering.restaurant", "latitude": 48.8542, "longitude": 2.3325},
        {"name": "Eiffel Tower", "category": "tourism.attraction", "latitude": 48.8584, "longitude": 2.2945},
        {"name": "Le Bistro", "category": "catering.restaurant", "latitude": 48.8530, "longitude": 2.3300},
    ]

    agent = ItineraryAgent(llm=None, routing_adapter=mock_routing_adapter)

    itinerary = await agent.generate(
        destination="Paris",
        total_days=2,
        places=mock_places,
        start_date="2026-06-01",
        end_date="2026-06-02",
        currency="EUR",
    )

    assert isinstance(itinerary, GeneratedItinerary)
    assert itinerary.destination == "Paris"
    assert itinerary.total_days == 2
    assert itinerary.currency == "EUR"
    assert len(itinerary.days) == 2

    # Check day 1
    day1 = itinerary.days[0]
    assert day1.day_number == 1
    assert day1.date == "2026-06-01"
    assert len(day1.activities) == 4

    # Check non-overlapping chronological ordering
    acts = day1.activities
    for i in range(len(acts) - 1):
        assert acts[i].start_time < acts[i].end_time
        assert acts[i].end_time <= acts[i + 1].start_time

    # Check that real POI names were assigned
    assert acts[0].activity_name == "Louvre Museum"
    assert acts[0].opening_hours == "09:00 - 18:00"


@pytest.mark.asyncio
async def test_itinerary_agent_with_mocked_llm(mock_routing_adapter):
    expected_itin = GeneratedItinerary(
        trip_title="3-Day Highlights of Rome",
        destination="Rome",
        total_days=3,
        currency="USD",
        days=[
            GeneratedDay(
                day_number=1,
                date="2026-07-01",
                theme="Ancient Rome Discovery",
                activities=[
                    GeneratedActivity(
                        activity_name="Colosseum",
                        start_time="09:30",
                        end_time="12:00",
                        duration_minutes=150,
                        estimated_cost=30.0,
                    ),
                    GeneratedActivity(
                        activity_name="Roman Forum",
                        start_time="13:30",
                        end_time="16:00",
                        duration_minutes=150,
                        estimated_cost=20.0,
                    ),
                ],
            )
        ],
    )

    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value.ainvoke = AsyncMock(return_value=expected_itin)

    agent = ItineraryAgent(llm=mock_llm, routing_adapter=mock_routing_adapter)

    itinerary = await agent.generate(
        destination="Rome",
        total_days=3,
        start_date="2026-07-01",
        end_date="2026-07-03",
    )

    assert itinerary.trip_title == "3-Day Highlights of Rome"
    assert itinerary.destination == "Rome"
    assert len(itinerary.days) == 1
    assert itinerary.days[0].activities[0].activity_name == "Colosseum"


@pytest.mark.asyncio
async def test_itinerary_agent_node_execution(mock_routing_adapter):
    agent = ItineraryAgent(llm=None, routing_adapter=mock_routing_adapter)
    state: TravelPlanningState = {
        "destination": "Barcelona",
        "start_date": "2026-09-10",
        "end_date": "2026-09-12",
        "currency": "EUR",
        "places_results": [
            {"name": "Sagrada Familia", "category": "tourism.attraction"},
        ],
    }

    updates = await agent(state)

    assert "itinerary_preview" in updates
    assert updates["itinerary_preview"]["destination"] == "Barcelona"
    assert len(updates["agent_logs"]) == 1
    assert "[ItineraryAgent] Generated" in updates["agent_logs"][0]

