"""WeatherAgent - Specialized Weather Forecast Worker Agent.

Uses OpenMeteoAdapter to fetch live weather observations and 7-14 day forecasts.
Respects provider forecast horizon limits and never fabricates weather conditions.
"""

from datetime import date
from typing import Any, Dict, Optional
import httpx
from app.core.logging import logger
from app.providers.weather.openmeteo_adapter import (
    OpenMeteoAdapter,
    WeatherError,
)
from app.providers.places.geoapify_adapter import GeoapifyAdapter
from app.agents.schemas import WeatherAgentOutput
from app.agents.state import TravelPlanningState


class WeatherAgent:
    """Specialized worker agent for weather forecasts."""

    def __init__(
        self,
        adapter: Optional[OpenMeteoAdapter] = None,
        places_adapter: Optional[GeoapifyAdapter] = None,
    ):
        self.adapter = adapter or OpenMeteoAdapter()
        self.places_adapter = places_adapter or GeoapifyAdapter()

    def _calculate_forecast_days(self, start_date: Optional[str], end_date: Optional[str]) -> int:
        """Determines days to request from Open-Meteo (1-14 days)."""
        if not start_date:
            return 7
        try:
            s = date.fromisoformat(start_date)
            today = date.today()
            # If start_date is in past, default to 7
            if s < today:
                return 7

            days_ahead = (s - today).days
            if days_ahead > 14:
                # Outside Open-Meteo 14-day horizon
                return -1

            if end_date:
                e = date.fromisoformat(end_date)
                duration = max(1, (e - s).days + 1)
                total_span = min(14, max(1, days_ahead + duration))
                return total_span
            return min(14, max(1, days_ahead + 3))
        except Exception:
            return 7

    async def run(
        self,
        destination: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> WeatherAgentOutput:
        """Retrieves destination weather forecast."""
        clean_dest = (destination or "").strip()
        lat, lon = latitude, longitude

        # If coords missing, try geocoding
        if (lat is None or lon is None) and clean_dest:
            try:
                dest_res = await self.places_adapter.search_destination(clean_dest, limit=1, client=client)
                if dest_res:
                    lat = dest_res[0].latitude
                    lon = dest_res[0].longitude
            except Exception as e:
                logger.warning(f"Could not resolve coords for weather: {e}")

        if lat is None or lon is None:
            return WeatherAgentOutput(
                destination=clean_dest,
                latitude=0.0,
                longitude=0.0,
                is_success=False,
                error_message="Destination coordinates are required to retrieve weather forecast.",
            )

        days_needed = self._calculate_forecast_days(start_date, end_date)
        if days_needed == -1:
            # Dates exceed 14 days
            return WeatherAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                forecast=None,
                is_success=True,
                error_message=(
                    f"Trip start date ({start_date}) is beyond the 14-day live forecast horizon. "
                    "Live weather forecast will be available closer to the departure date."
                ),
            )

        try:
            forecast_resp = await self.adapter.get_forecast(
                latitude=lat,
                longitude=lon,
                days=days_needed,
                client=client,
            )

            return WeatherAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                forecast=forecast_resp.model_dump(),
                is_success=True,
            )
        except WeatherError as e:
            logger.error(f"Weather provider error for '{clean_dest}': {e}")
            return WeatherAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                forecast=None,
                is_success=False,
                error_message=f"Weather service failure: {str(e)}",
            )
        except Exception as e:
            logger.error(f"Unexpected error retrieving weather for '{clean_dest}': {e}", exc_info=True)
            return WeatherAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                forecast=None,
                is_success=False,
                error_message=f"Failed to retrieve weather: {str(e)}",
            )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node execution."""
        dest = state.get("destination") or ""
        coords = state.get("destination_coordinates") or {}
        lat = coords.get("latitude")
        lon = coords.get("longitude")
        start_date = state.get("start_date")
        end_date = state.get("end_date")

        output = await self.run(
            destination=dest,
            latitude=lat,
            longitude=lon,
            start_date=start_date,
            end_date=end_date,
        )

        updates: Dict[str, Any] = {
            "weather_results": output.forecast,
        }

        if output.is_success:
            if output.forecast:
                updates["agent_logs"] = [
                    f"[WeatherAgent] Retrieved forecast for '{dest}' ({len(output.forecast.get('daily', []))} days)."
                ]
            else:
                updates["agent_logs"] = [
                    f"[WeatherAgent] Forecast note: {output.error_message}"
                ]
        else:
            updates["errors"] = [f"[WeatherAgent] {output.error_message}"]
            updates["agent_logs"] = [
                f"[WeatherAgent] Unable to fetch weather: {output.error_message}"
            ]

        return updates
