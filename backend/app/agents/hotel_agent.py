"""HotelAgent - Specialized Accommodation Search Worker Agent.

Uses DuffelAdapter to search real hotel and accommodation offers.
Preserves exact provider rates and availability without price fabrication.
"""

from datetime import date
from typing import Any, Dict, Optional
from app.core.logging import logger
from app.providers.travel.duffel_adapter import (
    DuffelAdapter,
    DuffelError,
)
from app.providers.places.geoapify_adapter import GeoapifyAdapter
from app.schemas.offer import HotelSearchRequest
from app.agents.schemas import HotelAgentOutput
from app.agents.state import TravelPlanningState


class HotelAgent:
    """Specialized worker agent for accommodation search via Duffel."""

    def __init__(
        self,
        adapter: Optional[DuffelAdapter] = None,
        places_adapter: Optional[GeoapifyAdapter] = None,
        search_radius_km: int = 15,
    ):
        self.adapter = adapter or DuffelAdapter()
        self.places_adapter = places_adapter or GeoapifyAdapter()
        self.search_radius_km = search_radius_km

    async def run(
        self,
        destination: Optional[str],
        latitude: Optional[float],
        longitude: Optional[float],
        check_in_date: Optional[str],
        check_out_date: Optional[str],
        guests: int = 1,
        rooms: int = 1,
    ) -> HotelAgentOutput:
        """Executes hotel search via Duffel Stays API."""
        clean_dest = (destination or "").strip()
        lat, lon = latitude, longitude

        # Geocode if coordinates are missing
        if (lat is None or lon is None) and clean_dest:
            try:
                dest_res = await self.places_adapter.search_destination(clean_dest, limit=1)
                if dest_res:
                    lat = dest_res[0].latitude
                    lon = dest_res[0].longitude
            except Exception as e:
                logger.warning(f"Could not resolve coords for hotel search: {e}")

        if lat is None or lon is None:
            return HotelAgentOutput(
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message="Destination coordinates are required for hotel search.",
            )

        if not check_in_date or not check_out_date:
            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=[],
                total_found=0,
                is_success=False,
                error_message="Both check-in and check-out dates are required for hotel search.",
            )

        try:
            cin_d = date.fromisoformat(check_in_date)
            cout_d = date.fromisoformat(check_out_date)
        except ValueError as e:
            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Invalid date format: {e}",
            )

        if cout_d <= cin_d:
            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=[],
                total_found=0,
                is_success=False,
                error_message="Check-out date must be later than check-in date.",
            )

        try:
            req = HotelSearchRequest(
                latitude=lat,
                longitude=lon,
                radius_km=self.search_radius_km,
                check_in_date=cin_d,
                check_out_date=cout_d,
                guests=max(1, min(guests, 18)),
                rooms=max(1, min(rooms, 9)),
            )

            resp = await self.adapter.search_hotels(req)
            offers_data = [o.model_dump() for o in resp.offers]

            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=offers_data,
                total_found=len(offers_data),
                is_success=True,
            )
        except DuffelError as e:
            logger.error(f"Duffel hotel search error: {e}")
            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Hotel provider error: {str(e)}",
            )
        except Exception as e:
            logger.error(f"Unexpected error searching hotels: {e}", exc_info=True)
            return HotelAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Hotel search failed: {str(e)}",
            )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node execution."""
        dest = state.get("destination")
        coords = state.get("destination_coordinates") or {}
        lat = coords.get("latitude")
        lon = coords.get("longitude")
        start_date = state.get("start_date")
        end_date = state.get("end_date")
        guests = state.get("traveler_count", 1)

        output = await self.run(
            destination=dest,
            latitude=lat,
            longitude=lon,
            check_in_date=start_date,
            check_out_date=end_date,
            guests=guests,
        )

        updates: Dict[str, Any] = {
            "hotel_offers": output.offers,
        }

        if output.is_success:
            updates["agent_logs"] = [
                f"[HotelAgent] Found {output.total_found} accommodation offer(s) near '{dest}'."
            ]
        else:
            updates["errors"] = [f"[HotelAgent] {output.error_message}"]
            updates["agent_logs"] = [
                f"[HotelAgent] Could not retrieve hotels: {output.error_message}"
            ]

        return updates

