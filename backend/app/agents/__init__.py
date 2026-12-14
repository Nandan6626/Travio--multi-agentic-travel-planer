"""Travio AI - Multi-Agent Architecture Package.

Provides state definitions, Pydantic schemas, modular prompts,
specialized worker agents, and LangGraph workflow orchestration:
- IntentParserAgent (natural-language understanding with OpenAI)
- PlacesAgent (Geoapify geocoding and attractions)
- WeatherAgent (Open-Meteo current conditions and forecasts)
- FlightAgent (Duffel flight search)
- HotelAgent (Duffel hotel and stays search)
- ItineraryAgent (Day-wise synthesis with OSRM and POIs)
- TravelPlanningGraph (Stateful multi-agent LangGraph workflow)
"""

from app.agents.state import TravelPlanningState, CoordinatesDict
from app.agents.schemas import (
    ParsedTravelIntent,
    PlacesAgentOutput,
    WeatherAgentOutput,
    FlightAgentOutput,
    HotelAgentOutput,
    GeneratedActivity,
    GeneratedDay,
    GeneratedItinerary,
)
from app.agents.prompts import (
    INTENT_PARSER_SYSTEM_PROMPT,
    ITINERARY_GENERATOR_SYSTEM_PROMPT,
    REVISION_AGENT_SYSTEM_PROMPT,
)
from app.agents.intent_agent import IntentParserAgent
from app.agents.places_agent import PlacesAgent
from app.agents.weather_agent import WeatherAgent
from app.agents.flight_agent import FlightAgent
from app.agents.hotel_agent import HotelAgent
from app.agents.itinerary_agent import ItineraryAgent
from app.agents.graph import TravelPlanningGraph, create_travel_planning_graph

__all__ = [
    "TravelPlanningState",
    "CoordinatesDict",
    "ParsedTravelIntent",
    "PlacesAgentOutput",
    "WeatherAgentOutput",
    "FlightAgentOutput",
    "HotelAgentOutput",
    "GeneratedActivity",
    "GeneratedDay",
    "GeneratedItinerary",
    "INTENT_PARSER_SYSTEM_PROMPT",
    "ITINERARY_GENERATOR_SYSTEM_PROMPT",
    "REVISION_AGENT_SYSTEM_PROMPT",
    "IntentParserAgent",
    "PlacesAgent",
    "WeatherAgent",
    "FlightAgent",
    "HotelAgent",
    "ItineraryAgent",
    "TravelPlanningGraph",
    "create_travel_planning_graph",
]
