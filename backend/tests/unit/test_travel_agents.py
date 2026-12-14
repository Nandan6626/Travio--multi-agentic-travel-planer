"""Unit tests for FlightAgent, HotelAgent, and Phase 2 Agent Schemas.

Validates Duffel flight and accommodation integration, exact price preservation,
error handling, and Pydantic schema constraints.
"""

from datetime import datetime, timezone
from decimal import Decimal
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.providers.travel.duffel_adapter import (
    DuffelAdapter,
    DuffelRateLimitError,
    DuffelServiceUnavailableError,
)
from app.providers.places.geoapify_adapter import GeoapifyAdapter
from app.schemas.offer import (
    FlightOfferItem,
    FlightSearchResponse,
    FlightSearchRequest,
    HotelOfferItem,
    HotelSearchResponse,
    HotelSearchRequest,
)
from app.agents.flight_agent import FlightAgent
from app.agents.hotel_agent import HotelAgent
from app.agents.schemas import (
    FlightAgentOutput,
    HotelAgentOutput,
    PlacesAgentOutput,
    WeatherAgentOutput,
)
from app.agents.state import TravelPlanningState


# --- FlightAgent Tests ---

@pytest.fixture
def mock_duffel_adapter():
    return MagicMock(spec=DuffelAdapter)


@pytest.mark.asyncio
async def test_flight_agent_successful_search_and_price_preservation(mock_duffel_adapter):
    mock_flight = FlightOfferItem(
        id="off_111",
        provider="DUFFEL",
        provider_offer_id="duffel_fl_1",
        airline_name="Air France",
        price=Decimal("645.50"),
        currency="USD",
        departure_time=datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc),
        arrival_time=datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc),
        duration="8h 0m",
        duration_minutes=480,
    )
    mock_resp = FlightSearchResponse(
        provider="DUFFEL",
        total_offers=1,
        query=FlightSearchRequest(
            origin="JFK",
            destination="CDG",
            departure_date=datetime(2026, 6, 1).date(),
        ),
        offers=[mock_flight],
    )
    mock_duffel_adapter.search_flights = AsyncMock(return_value=mock_resp)

    agent = FlightAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        origin="JFK",
        destination="CDG",
        departure_date="2026-06-01",
        return_date="2026-06-10",
        adults=1,
    )

    assert output.is_success is True
    assert output.total_found == 1
    assert len(output.offers) == 1
    assert Decimal(str(output.offers[0]["price"])) == Decimal("645.50")
    assert output.offers[0]["currency"] == "USD"
    assert output.offers[0]["airline_name"] == "Air France"


@pytest.mark.asyncio
async def test_flight_agent_missing_origin_skips_in_state_node(mock_duffel_adapter):
    agent = FlightAgent(adapter=mock_duffel_adapter)
    state: TravelPlanningState = {
        "destination": "Paris",
        "origin": None,  # No origin provided
        "start_date": "2026-06-01",
    }

    updates = await agent(state)

    assert updates["flight_offers"] == []
    assert any("skipping flight search" in log for log in updates["agent_logs"])
    mock_duffel_adapter.search_flights.assert_not_called()


@pytest.mark.asyncio
async def test_flight_agent_missing_departure_date_returns_error(mock_duffel_adapter):
    agent = FlightAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        origin="LHR",
        destination="MAD",
        departure_date=None,
    )

    assert output.is_success is False
    assert "Departure date is required" in output.error_message


@pytest.mark.asyncio
async def test_flight_agent_provider_rate_limit(mock_duffel_adapter):
    mock_duffel_adapter.search_flights = AsyncMock(
        side_effect=DuffelRateLimitError("Rate limit exceeded", retry_after=30)
    )

    agent = FlightAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        origin="JFK",
        destination="NRT",
        departure_date="2026-07-01",
    )

    assert output.is_success is False
    assert "Flight provider error" in output.error_message


# --- HotelAgent Tests ---

@pytest.mark.asyncio
async def test_hotel_agent_successful_search_and_price_preservation(mock_duffel_adapter):
    mock_hotel = HotelOfferItem(
        id="hot_222",
        provider="DUFFEL",
        provider_offer_id="duffel_ht_1",
        accommodation_name="Boutique Hotel Marais",
        price=Decimal("890.00"),
        currency="EUR",
        check_in_date=datetime(2026, 6, 1).date(),
        check_out_date=datetime(2026, 6, 6).date(),
        rating=4.5,
    )
    mock_resp = HotelSearchResponse(
        provider="DUFFEL",
        total_offers=1,
        query=HotelSearchRequest(
            latitude=48.8566,
            longitude=2.3522,
            check_in_date=datetime(2026, 6, 1).date(),
            check_out_date=datetime(2026, 6, 6).date(),
        ),
        offers=[mock_hotel],
    )
    mock_duffel_adapter.search_hotels = AsyncMock(return_value=mock_resp)

    agent = HotelAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        destination="Paris",
        latitude=48.8566,
        longitude=2.3522,
        check_in_date="2026-06-01",
        check_out_date="2026-06-06",
        guests=2,
    )

    assert output.is_success is True
    assert output.total_found == 1
    assert Decimal(str(output.offers[0]["price"])) == Decimal("890.00")
    assert output.offers[0]["currency"] == "EUR"
    assert output.offers[0]["accommodation_name"] == "Boutique Hotel Marais"


@pytest.mark.asyncio
async def test_hotel_agent_missing_dates_error(mock_duffel_adapter):
    agent = HotelAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        destination="Barcelona",
        latitude=41.3851,
        longitude=2.1734,
        check_in_date=None,
        check_out_date=None,
    )

    assert output.is_success is False
    assert "Both check-in and check-out dates are required" in output.error_message


@pytest.mark.asyncio
async def test_hotel_agent_checkout_before_checkin_rejected(mock_duffel_adapter):
    agent = HotelAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        destination="Rome",
        latitude=41.9028,
        longitude=12.4964,
        check_in_date="2026-06-10",
        check_out_date="2026-06-05",  # Invalid
    )

    assert output.is_success is False
    assert "Check-out date must be later than check-in date" in output.error_message


@pytest.mark.asyncio
async def test_hotel_agent_provider_service_unavailable(mock_duffel_adapter):
    mock_duffel_adapter.search_hotels = AsyncMock(
        side_effect=DuffelServiceUnavailableError("Duffel service unavailable")
    )

    agent = HotelAgent(adapter=mock_duffel_adapter)
    output = await agent.run(
        destination="Vienna",
        latitude=48.2082,
        longitude=16.3738,
        check_in_date="2026-09-01",
        check_out_date="2026-09-05",
    )

    assert output.is_success is False
    assert "Hotel provider error" in output.error_message


# --- Agent Schema Validation Tests ---

def test_pydantic_agent_schemas():
    p_out = PlacesAgentOutput(destination="Madrid", is_success=True)
    assert p_out.destination == "Madrid"
    assert p_out.places == []

    w_out = WeatherAgentOutput(destination="Oslo", latitude=59.9139, longitude=10.7522, is_success=True)
    assert w_out.destination == "Oslo"
    assert w_out.latitude == 59.9139

    f_out = FlightAgentOutput(origin="JFK", destination="HND", total_found=0, is_success=True)
    assert f_out.origin == "JFK"

    h_out = HotelAgentOutput(destination="Berlin", total_found=0, is_success=True)
    assert h_out.destination == "Berlin"

