"""PlacesAgent - Specialized Places & Geocoding Worker Agent.

Uses GeoapifyAdapter to resolve destination coordinates and discover
points of interest, restaurants, and attractions based on user interests.
Never fabricates places or addresses.
"""

from typing import Any, Dict, List, Optional
import httpx
from app.core.logging import logger
from app.providers.places.geoapify_adapter import (
    GeoapifyAdapter,
    GeoapifyError,
)
from app.agents.schemas import PlacesAgentOutput
from app.agents.state import TravelPlanningState


class PlacesAgent:
    """Specialized worker agent for geocoding and points of interest retrieval."""

    def __init__(
        self,
        adapter: Optional[GeoapifyAdapter] = None,
        default_categories: str = "tourism.attraction,catering.restaurant,leisure.park",
        search_radius_meters: int = 10000,
        result_limit: int = 25,
    ):
        self.adapter = adapter or GeoapifyAdapter()
        self.default_categories = default_categories
        self.search_radius_meters = search_radius_meters
        self.result_limit = result_limit

    def _determine_categories(self, interests: Optional[List[str]]) -> str:
        """Maps user interests to Geoapify categories."""
        if not interests:
            return self.default_categories

        cat_set = set()
        for interest in interests:
            i_lower = interest.lower()
            if any(k in i_lower for k in ["museum", "culture", "art", "history"]):
                cat_set.add("entertainment.museum")
                cat_set.add("tourism.sights")
            elif any(k in i_lower for k in ["food", "dining", "restaurant", "cafe", "culinary"]):
                cat_set.add("catering.restaurant")
                cat_set.add("catering.cafe")
            elif any(k in i_lower for k in ["nature", "park", "outdoor", "hiking"]):
                cat_set.add("leisure.park")
                cat_set.add("natural")
            elif any(k in i_lower for k in ["shopping", "market"]):
                cat_set.add("commercial.shopping_mall")
                cat_set.add("commercial.marketplace")
            else:
                cat_set.add("tourism.attraction")

        cat_set.add("tourism.attraction")
        return ",".join(sorted(cat_set))

    async def run(
        self,
        destination: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        interests: Optional[List[str]] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> PlacesAgentOutput:
        """Executes destination geocoding and POI search."""
        clean_dest = (destination or "").strip()
        if not clean_dest:
            return PlacesAgentOutput(
                destination="",
                is_success=False,
                error_message="Destination name is required for places search.",
            )

        # 1. Geocode destination if coordinates not provided
        lat, lon = latitude, longitude
        if lat is None or lon is None:
            try:
                dest_results = await self.adapter.search_destination(
                    query=clean_dest, limit=1, client=client
                )
                if not dest_results:
                    return PlacesAgentOutput(
                        destination=clean_dest,
                        is_success=False,
                        error_message=f"Destination '{clean_dest}' could not be resolved to coordinates.",
                    )
                lat = dest_results[0].latitude
                lon = dest_results[0].longitude
            except GeoapifyError as e:
                logger.error(f"Geoapify error geocoding destination '{clean_dest}': {e}")
                return PlacesAgentOutput(
                    destination=clean_dest,
                    is_success=False,
                    error_message=f"Geocoding service failure: {str(e)}",
                )
            except Exception as e:
                logger.error(f"Unexpected error geocoding destination '{clean_dest}': {e}", exc_info=True)
                return PlacesAgentOutput(
                    destination=clean_dest,
                    is_success=False,
                    error_message=f"Failed to geocode destination: {str(e)}",
                )

        # 2. Search places around coordinates
        categories = self._determine_categories(interests)
        try:
            places = await self.adapter.search_places(
                lat=lat,
                lon=lon,
                categories=categories,
                radius_meters=self.search_radius_meters,
                limit=self.result_limit,
                client=client,
            )

            places_dicts = [p.model_dump() for p in places]
            return PlacesAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                places=places_dicts,
                categories_searched=categories.split(","),
                is_success=True,
            )
        except GeoapifyError as e:
            logger.error(f"Geoapify error searching places in '{clean_dest}': {e}")
            return PlacesAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                places=[],
                categories_searched=categories.split(","),
                is_success=False,
                error_message=f"Places provider error: {str(e)}",
            )
        except Exception as e:
            logger.error(f"Unexpected error searching places in '{clean_dest}': {e}", exc_info=True)
            return PlacesAgentOutput(
                destination=clean_dest,
                latitude=lat,
                longitude=lon,
                places=[],
                categories_searched=categories.split(","),
                is_success=False,
                error_message=f"Places search failed: {str(e)}",
            )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node execution."""
        dest = state.get("destination") or ""
        coords = state.get("destination_coordinates") or {}
        lat = coords.get("latitude")
        lon = coords.get("longitude")
        interests = state.get("interests", [])

        output = await self.run(
            destination=dest,
            latitude=lat,
            longitude=lon,
            interests=interests,
        )

        updates: Dict[str, Any] = {
            "places_results": output.places,
        }

        if output.latitude is not None and output.longitude is not None:
            updates["destination_coordinates"] = {
                "latitude": output.latitude,
                "longitude": output.longitude,
            }

        if output.is_success:
            updates["agent_logs"] = [
                f"[PlacesAgent] Found {len(output.places)} places in '{dest}' across {len(output.categories_searched)} categories."
            ]
        else:
            updates["errors"] = [f"[PlacesAgent] {output.error_message}"]
            updates["agent_logs"] = [
                f"[PlacesAgent] Failed to fetch places: {output.error_message}"
            ]

        return updates

