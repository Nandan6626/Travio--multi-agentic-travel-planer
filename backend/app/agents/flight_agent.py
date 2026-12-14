"""FlightAgent - Specialized Flight Search Worker Agent.

Uses DuffelAdapter to search real flight offers with verified prices and schedules.
Preserves exact provider pricing and never hallucinates flight routes or fares.
"""

from datetime import date
from typing import Any, Dict, Optional
from app.core.logging import logger
from app.providers.travel.duffel_adapter import (
    DuffelAdapter,
    DuffelError,
)
from app.schemas.offer import FlightSearchRequest
from app.agents.schemas import FlightAgentOutput
from app.agents.state import TravelPlanningState


class FlightAgent:
    """Specialized worker agent for flight search via Duffel."""

    def __init__(self, adapter: Optional[DuffelAdapter] = None):
        self.adapter = adapter or DuffelAdapter()

    async def run(
        self,
        origin: Optional[str],
        destination: Optional[str],
        departure_date: Optional[str],
        return_date: Optional[str] = None,
        adults: int = 1,
    ) -> FlightAgentOutput:
        """Executes flight search via Duffel Flights API."""
        clean_origin = (origin or "").strip()
        clean_dest = (destination or "").strip()

        if not clean_origin or not clean_dest:
            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message="Both origin and destination are required for flight search.",
            )

        if not departure_date:
            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message="Departure date is required for flight search.",
            )

        try:
            dep_d = date.fromisoformat(departure_date)
            ret_d = date.fromisoformat(return_date) if return_date else None
        except ValueError as e:
            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Invalid date format: {e}",
            )

        try:
            req = FlightSearchRequest(
                origin=clean_origin,
                destination=clean_dest,
                departure_date=dep_d,
                return_date=ret_d,
                adults=max(1, min(adults, 9)),
            )

            resp = await self.adapter.search_flights(req)
            offers_data = [o.model_dump() for o in resp.offers]

            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=offers_data,
                total_found=len(offers_data),
                is_success=True,
            )
        except DuffelError as e:
            logger.error(f"Duffel flight search error: {e}")
            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Flight provider error: {str(e)}",
            )
        except Exception as e:
            logger.error(f"Unexpected error searching flights: {e}", exc_info=True)
            return FlightAgentOutput(
                origin=clean_origin,
                destination=clean_dest,
                offers=[],
                total_found=0,
                is_success=False,
                error_message=f"Flight search failed: {str(e)}",
            )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node execution."""
        origin = state.get("origin")
        dest = state.get("destination")
        start_date = state.get("start_date")
        end_date = state.get("end_date")
        travelers = state.get("traveler_count", 1)

        # If origin not specified by user, we skip flight search cleanly
        if not origin:
            return {
                "flight_offers": [],
                "agent_logs": ["[FlightAgent] Origin airport not specified; skipping flight search."],
            }

        output = await self.run(
            origin=origin,
            destination=dest,
            departure_date=start_date,
            return_date=end_date,
            adults=travelers,
        )

        updates: Dict[str, Any] = {
            "flight_offers": output.offers,
        }

        if output.is_success:
            updates["agent_logs"] = [
                f"[FlightAgent] Found {output.total_found} flight offer(s) from {origin} to {dest}."
            ]
        else:
            updates["errors"] = [f"[FlightAgent] {output.error_message}"]
            updates["agent_logs"] = [
                f"[FlightAgent] Could not retrieve flights: {output.error_message}"
            ]

        return updates

