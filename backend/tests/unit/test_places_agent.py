"""Unit tests for PlacesAgent.

Tests geocoding, points of interest retrieval, category mapping,
error resilience, and state node integration with mocked GeoapifyAdapter.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from app.providers.places.geoapify_adapter import (
    GeoapifyAdapter,
    GeoapifyRateLimitError,
    GeoapifyServiceUnavailableError,
)
from app.schemas.place import DestinationSearchResult, PlaceSearchResult
from app.agents.places_agent import PlacesAgent
from app.agents.state import TravelPlanningState


@pytest.fixture
def mock_places_adapter():
    adapter = MagicMock(spec=GeoapifyAdapter)
    return adapter


@pytest.mark.asyncio
async def test_places_agent_successful_geocoding_and_search(mock_places_adapter):
    mock_dest = DestinationSearchResult(
        name="Paris",
        formatted_address="Paris, Ile-de-France, France",
        country="France",
        country_code="FR",
        latitude=48.8566,
        longitude=2.3522,
        place_id="geo_123",
    )
    mock_places_adapter.search_destination = AsyncMock(return_value=[mock_dest])

    mock_poi = PlaceSearchResult(
        provider_id="poi_456",
        name="Louvre Museum",
        address="Rue de Rivoli, Paris",
        latitude=48.8606,
        longitude=2.3376,
        categories=["entertainment.museum", "tourism.sights"],
        rating=4.8,
        opening_hours={"formatted": "09:00 - 18:00"},
    )
    mock_places_adapter.search_places = AsyncMock(return_value=[mock_poi])

    agent = PlacesAgent(adapter=mock_places_adapter)
    output = await agent.run(destination="Paris", interests=["museums", "history"])

    assert output.is_success is True
    assert output.destination == "Paris"
    assert output.latitude == 48.8566
    assert output.longitude == 2.3522
    assert len(output.places) == 1
    assert output.places[0]["name"] == "Louvre Museum"
    assert output.places[0]["rating"] == 4.8


@pytest.mark.asyncio
async def test_places_agent_uses_existing_coordinates_skips_geocoding(mock_places_adapter):
    mock_poi = PlaceSearchResult(
        provider_id="poi_789",
        name="Tokyo Tower",
        address="Minato City, Tokyo",
        latitude=35.6586,
        longitude=139.7454,
        categories=["tourism.attraction"],
    )
    mock_places_adapter.search_places = AsyncMock(return_value=[mock_poi])
    mock_places_adapter.search_destination = AsyncMock()

    agent = PlacesAgent(adapter=mock_places_adapter)
    output = await agent.run(
        destination="Tokyo",
        latitude=35.6586,
        longitude=139.7454,
        interests=["sightseeing"],
    )

    assert output.is_success is True
    assert len(output.places) == 1
    # search_destination should NOT have been called because coords were already provided
    mock_places_adapter.search_destination.assert_not_called()
    mock_places_adapter.search_places.assert_called_once()


@pytest.mark.asyncio
async def test_places_agent_destination_not_found(mock_places_adapter):
    mock_places_adapter.search_destination = AsyncMock(return_value=[])

    agent = PlacesAgent(adapter=mock_places_adapter)
    output = await agent.run(destination="NonExistentCityXYZ123")

    assert output.is_success is False
    assert len(output.places) == 0
    assert "could not be resolved" in output.error_message


@pytest.mark.asyncio
async def test_places_agent_provider_rate_limit(mock_places_adapter):
    mock_places_adapter.search_destination = AsyncMock(
        side_effect=GeoapifyRateLimitError("Rate limit reached", retry_after=60)
    )

    agent = PlacesAgent(adapter=mock_places_adapter)
    output = await agent.run(destination="Berlin")

    assert output.is_success is False
    assert "Geocoding service failure" in output.error_message


@pytest.mark.asyncio
async def test_places_agent_node_execution(mock_places_adapter):
    mock_dest = DestinationSearchResult(
        name="Rome",
        formatted_address="Rome, Italy",
        latitude=41.9028,
        longitude=12.4964,
        place_id="rome_1",
    )
    mock_places_adapter.search_destination = AsyncMock(return_value=[mock_dest])
    mock_places_adapter.search_places = AsyncMock(return_value=[])

    agent = PlacesAgent(adapter=mock_places_adapter)
    state: TravelPlanningState = {
        "destination": "Rome",
        "interests": ["food"],
    }

    updates = await agent(state)

    assert "places_results" in updates
    assert updates["destination_coordinates"]["latitude"] == 41.9028
    assert len(updates["agent_logs"]) == 1
    assert "[PlacesAgent] Found 0 places in 'Rome'" in updates["agent_logs"][0]
