"""Unit tests for WeatherAgent.

Tests forecast retrieval, horizon limits, destination geocoding fallback,
and error handling with mocked OpenMeteoAdapter.
"""

from datetime import date, timedelta
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.providers.weather.openmeteo_adapter import (
    OpenMeteoAdapter,
    WeatherServiceUnavailableError,
)
from app.providers.places.geoapify_adapter import GeoapifyAdapter
from app.schemas.place import DestinationSearchResult
from app.schemas.weather import (
    WeatherForecastResponse,
    CurrentWeather,
    DailyWeather,
)
from app.agents.weather_agent import WeatherAgent
from app.agents.state import TravelPlanningState


@pytest.fixture
def mock_weather_adapter():
    return MagicMock(spec=OpenMeteoAdapter)


@pytest.fixture
def mock_places_adapter():
    return MagicMock(spec=GeoapifyAdapter)


@pytest.mark.asyncio
async def test_weather_agent_successful_forecast(mock_weather_adapter):
    mock_forecast = WeatherForecastResponse(
        latitude=35.0116,
        longitude=135.7681,
        timezone="Asia/Tokyo",
        current=CurrentWeather(
            temperature_celsius=18.5,
            condition="Mainly clear",
            weather_code=1,
            humidity_percent=55,
            wind_speed_kmh=12.0,
            timestamp="2026-05-10T12:00:00",
        ),
        daily=[
            DailyWeather(
                date="2026-05-10",
                condition="Clear sky",
                weather_code=0,
                temp_max_celsius=22.0,
                temp_min_celsius=12.0,
                precipitation_probability_percent=10,
            )
        ],
    )
    mock_weather_adapter.get_forecast = AsyncMock(return_value=mock_forecast)

    agent = WeatherAgent(adapter=mock_weather_adapter)
    output = await agent.run(
        destination="Kyoto",
        latitude=35.0116,
        longitude=135.7681,
    )

    assert output.is_success is True
    assert output.forecast is not None
    assert output.forecast["current"]["temperature_celsius"] == 18.5
    assert len(output.forecast["daily"]) == 1


@pytest.mark.asyncio
async def test_weather_agent_far_future_dates_notes_horizon_limit(mock_weather_adapter):
    agent = WeatherAgent(adapter=mock_weather_adapter)

    # Dates 60 days in the future
    future_start = (date.today() + timedelta(days=60)).isoformat()
    future_end = (date.today() + timedelta(days=67)).isoformat()

    output = await agent.run(
        destination="Paris",
        latitude=48.8566,
        longitude=2.3522,
        start_date=future_start,
        end_date=future_end,
    )

    assert output.is_success is True
    assert output.forecast is None
    assert "beyond the 14-day live forecast horizon" in output.error_message
    mock_weather_adapter.get_forecast.assert_not_called()


@pytest.mark.asyncio
async def test_weather_agent_geocodes_destination_when_coords_missing(mock_weather_adapter, mock_places_adapter):
    mock_dest = DestinationSearchResult(
        name="London",
        formatted_address="London, UK",
        latitude=51.5074,
        longitude=-0.1278,
    )
    mock_places_adapter.search_destination = AsyncMock(return_value=[mock_dest])

    mock_forecast = WeatherForecastResponse(
        destination="London",
        latitude=51.5074,
        longitude=-0.1278,
        timezone="Europe/London",
        daily=[],
    )
    mock_weather_adapter.get_forecast = AsyncMock(return_value=mock_forecast)

    agent = WeatherAgent(adapter=mock_weather_adapter, places_adapter=mock_places_adapter)
    output = await agent.run(destination="London")

    assert output.is_success is True
    assert output.latitude == 51.5074
    assert output.longitude == -0.1278
    mock_places_adapter.search_destination.assert_called_once()
    mock_weather_adapter.get_forecast.assert_called_once()


@pytest.mark.asyncio
async def test_weather_agent_provider_failure(mock_weather_adapter):
    mock_weather_adapter.get_forecast = AsyncMock(
        side_effect=WeatherServiceUnavailableError("Open-Meteo connection timed out")
    )

    agent = WeatherAgent(adapter=mock_weather_adapter)
    output = await agent.run(destination="Sydney", latitude=-33.8688, longitude=151.2093)

    assert output.is_success is False
    assert output.forecast is None
    assert "Weather service failure" in output.error_message


@pytest.mark.asyncio
async def test_weather_agent_node_execution(mock_weather_adapter):
    mock_forecast = WeatherForecastResponse(
        latitude=37.9838,
        longitude=23.7275,
        timezone="Europe/Athens",
        daily=[],
    )
    mock_weather_adapter.get_forecast = AsyncMock(return_value=mock_forecast)

    agent = WeatherAgent(adapter=mock_weather_adapter)
    state: TravelPlanningState = {
        "destination": "Athens",
        "destination_coordinates": {"latitude": 37.9838, "longitude": 23.7275},
    }

    updates = await agent(state)

    assert "weather_results" in updates
    assert updates["weather_results"]["latitude"] == 37.9838
    assert len(updates["agent_logs"]) == 1
    assert "[WeatherAgent] Retrieved forecast for 'Athens'" in updates["agent_logs"][0]
