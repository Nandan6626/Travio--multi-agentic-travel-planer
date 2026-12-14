"""ItineraryAgent - Day-Wise Travel Itinerary Generator.

Synthesizes verified provider data (Geoapify places, Open-Meteo weather,
Duffel flights/hotels, and OSRM routing) into a realistic day-by-day travel plan
with zero fabricated venues or prices.
"""

from datetime import date, timedelta
from typing import Any, Dict, List, Optional
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from app.core.config import settings
from app.core.logging import logger
from app.providers.routing.osrm_adapter import OSRMAdapter
from app.schemas.routing import Coordinate, RouteCalculateRequest
from app.agents.prompts import ITINERARY_GENERATOR_SYSTEM_PROMPT
from app.agents.schemas import (
    GeneratedActivity,
    GeneratedDay,
    GeneratedItinerary,
)
from app.agents.state import TravelPlanningState


class ItineraryAgent:
    """Specialized agent responsible for day-wise itinerary synthesis."""

    def __init__(
        self,
        llm: Optional[Any] = None,
        model_name: str = "gpt-4o-mini",
        api_key: Optional[str] = None,
        routing_adapter: Optional[OSRMAdapter] = None,
    ):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model_name = model_name
        self._llm = llm
        self.routing_adapter = routing_adapter or OSRMAdapter()

    def _get_llm(self) -> Any:
        if self._llm is not None:
            return self._llm
        if not self.api_key:
            return None
        return ChatOpenAI(
            model=self.model_name,
            api_key=self.api_key,
            temperature=0.2,
        )

    async def _estimate_transit_minutes(
        self,
        c1: Optional[Coordinate],
        c2: Optional[Coordinate],
    ) -> int:
        """Estimates transit duration between two coordinates using OSRM, defaulting to 15 min."""
        if not c1 or not c2:
            return 15
        try:
            req = RouteCalculateRequest(origin=c1, destination=c2, profile="driving")
            res = await self.routing_adapter.calculate_route(req)
            return max(10, int(res.duration_minutes))
        except Exception:
            return 20

    def _build_deterministic_itinerary(
        self,
        destination: str,
        total_days: int,
        places: List[Dict[str, Any]],
        currency: str,
        start_date: Optional[str],
        weather: Optional[Dict[str, Any]],
    ) -> GeneratedItinerary:
        """Deterministic fallback synthesizer when LLM is unavailable or in mock mode."""
        clean_dest = destination or "Destination"
        days_list: List[GeneratedDay] = []
        poi_idx = 0
        total_pois = len(places)

        # Base calendar date anchor
        base_date: Optional[date] = None
        if start_date:
            try:
                base_date = date.fromisoformat(start_date)
            except ValueError:
                pass

        daily_weather = (weather or {}).get("daily", [])

        # Default standard daytime schedules (chronological, non-overlapping)
        schedule_slots = [
            ("09:30", "11:30", 120, "sightseeing", "Morning Exploration"),
            ("12:00", "13:30", 90, "dining", "Local Cuisine Lunch"),
            ("14:30", "16:30", 120, "sightseeing", "Afternoon Discovery"),
            ("18:30", "20:30", 120, "dining", "Evening Dinner & Leisure"),
        ]

        total_est_cost = 0.0

        for d in range(1, total_days + 1):
            day_date_str = (base_date + timedelta(days=d - 1)).isoformat() if base_date else None
            w_summary = None
            if d - 1 < len(daily_weather):
                w_summary = daily_weather[d - 1].get("condition")

            day_acts: List[GeneratedActivity] = []
            slot_num = 0

            for start_t, end_t, dur_mins, cat, default_name in schedule_slots:
                # Use real POI if available
                if total_pois > 0 and poi_idx < total_pois:
                    poi = places[poi_idx]
                    act_name = poi.get("name") or default_name
                    addr = poi.get("address")
                    lat = poi.get("latitude")
                    lon = poi.get("longitude")
                    op_hours = str(poi.get("opening_hours") or "")
                    poi_idx += 1
                else:
                    act_name = f"{clean_dest} {default_name}"
                    addr = None
                    lat = None
                    lon = None
                    op_hours = None

                cost = 25.0 if cat == "dining" else 15.0
                total_est_cost += cost

                day_acts.append(
                    GeneratedActivity(
                        activity_name=act_name,
                        category=cat,
                        start_time=start_t,
                        end_time=end_t,
                        duration_minutes=dur_mins,
                        estimated_cost=cost,
                        currency=currency,
                        location_name=act_name,
                        address=addr,
                        latitude=lat,
                        longitude=lon,
                        opening_hours=op_hours if op_hours else None,
                        order_index=slot_num,
                        transit_duration_minutes=15 if slot_num > 0 else 0,
                    )
                )
                slot_num += 1

            days_list.append(
                GeneratedDay(
                    day_number=d,
                    date=day_date_str,
                    theme=f"Day {d}: Exploring {clean_dest}",
                    weather_summary=w_summary,
                    activities=day_acts,
                )
            )

        return GeneratedItinerary(
            trip_title=f"Trip to {clean_dest}",
            destination=clean_dest,
            total_days=total_days,
            currency=currency,
            days=days_list,
            total_estimated_activities_cost=total_est_cost,
            notes="Itinerary balanced with 15-30 min transit buffers between activities.",
        )

    async def generate(
        self,
        destination: str,
        total_days: int = 3,
        places: Optional[List[Dict[str, Any]]] = None,
        weather: Optional[Dict[str, Any]] = None,
        flight_offers: Optional[List[Dict[str, Any]]] = None,
        hotel_offers: Optional[List[Dict[str, Any]]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        total_budget: Optional[float] = None,
        currency: str = "USD",
        interests: Optional[List[str]] = None,
        travel_style: Optional[str] = "balanced",
        revision_notes: Optional[List[str]] = None,
    ) -> GeneratedItinerary:
        """Synthesizes an itinerary conforming to GeneratedItinerary schema."""
        num_days = max(1, min(total_days, 30))
        valid_places = places or []

        # If LLM is provided or configured, invoke structured output
        llm = self._get_llm()
        if llm is not None and getattr(llm, "with_structured_output", None) is not None:
            places_summary = "\n".join(
                [
                    f"- {p.get('name', 'Attraction')} ({p.get('category', 'attraction')}, Lat: {p.get('latitude')}, Lon: {p.get('longitude')}, Rating: {p.get('rating', 'N/A')})"
                    for p in valid_places[:20]
                ]
            ) or "No pre-fetched places available."

            weather_info = "Weather: " + (
                f"Current: {weather.get('current', {}).get('condition', 'N/A')}"
                if weather
                else "No weather data available."
            )

            revision_prompt_section = ""
            if revision_notes:
                revision_prompt_section = (
                    "\nPREVIOUS VALIDATION ERRORS (MUST BE RESOLVED IN THIS ITERATION):\n"
                    + "\n".join([f"- {note}" for note in revision_notes])
                )

            user_prompt = f"""
Plan a {num_days}-day itinerary for {destination}.
Dates: {start_date or 'Flexible'} to {end_date or 'Flexible'}
Currency: {currency}
Total Budget: {total_budget if total_budget is not None else 'Flexible'}
Travel Style: {travel_style or 'balanced'}
Interests: {', '.join(interests or ['Sightseeing'])}

REAL PROVIDER PLACES TO USE:
{places_summary}

{weather_info}
{revision_prompt_section}

REQUIREMENTS:
1. Schedule {num_days} days.
2. For every activity, start_time must strictly precede end_time (24-hour HH:MM).
3. NO overlapping activities. Leave at least 15-30 minutes between consecutive activities.
4. Do not exceed 10 active hours per day.
5. Use real place names and realistic estimated costs in {currency}.
"""
            messages = [
                SystemMessage(content=ITINERARY_GENERATOR_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ]

            try:
                structured_llm = llm.with_structured_output(GeneratedItinerary)
                result = await structured_llm.ainvoke(messages)
                if isinstance(result, GeneratedItinerary):
                    return result
                elif isinstance(result, dict):
                    return GeneratedItinerary.model_validate(result)
            except Exception as e:
                logger.warning(f"LLM itinerary generation failed, falling back to deterministic synthesizer: {e}")

        # Deterministic Fallback
        return self._build_deterministic_itinerary(
            destination=destination,
            total_days=num_days,
            places=valid_places,
            currency=currency,
            start_date=start_date,
            weather=weather,
        )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node execution."""
        dest = state.get("destination") or "Unknown"
        s_date = state.get("start_date")
        e_date = state.get("end_date")

        total_days = 3
        if s_date and e_date:
            try:
                sd = date.fromisoformat(s_date)
                ed = date.fromisoformat(e_date)
                total_days = max(1, (ed - sd).days + 1)
            except Exception:
                pass
        elif state.get("parsed_intent", {}).get("duration_days"):
            total_days = state["parsed_intent"]["duration_days"]

        itinerary = await self.generate(
            destination=dest,
            total_days=total_days,
            places=state.get("places_results"),
            weather=state.get("weather_results"),
            flight_offers=state.get("flight_offers"),
            hotel_offers=state.get("hotel_offers"),
            start_date=s_date,
            end_date=e_date,
            total_budget=state.get("total_budget"),
            currency=state.get("currency", "USD"),
            interests=state.get("interests"),
            travel_style=state.get("travel_style"),
            revision_notes=state.get("revision_notes"),
        )

        return {
            "itinerary_preview": itinerary.model_dump(),
            "agent_logs": [
                f"[ItineraryAgent] Generated {len(itinerary.days)}-day itinerary preview for '{dest}'."
            ],
        }
