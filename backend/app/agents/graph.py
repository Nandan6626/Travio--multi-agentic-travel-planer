"""Travel Planning Multi-Agent Graph Orchestrator.

Orchestrates the entire multi-agent travel planning lifecycle using LangGraph:
1. Intent Parsing (Natural language parsing & clarification check)
2. Parallel Provider Worker Search (Places, Weather, Flights, Hotels)
3. Itinerary Generation (Synthesis with real provider data & OSRM routing)
4. Deterministic Validation (BudgetEngine & ScheduleEngine)
5. Bounded Revision Loop (Strictly bounded to max 3 attempts)
"""

import inspect
from typing import Any, Dict, List, Optional
from langgraph.graph import StateGraph, START, END

from app.core.logging import logger
from app.engines.budget_engine import BudgetEngine, BudgetItemInput, BudgetItemCategory
from app.engines.schedule_engine import ScheduleEngine
from app.agents.state import TravelPlanningState
from app.agents.intent_agent import IntentParserAgent
from app.agents.places_agent import PlacesAgent
from app.agents.weather_agent import WeatherAgent
from app.agents.flight_agent import FlightAgent
from app.agents.hotel_agent import HotelAgent
from app.agents.itinerary_agent import ItineraryAgent
from app.agents.schemas import GeneratedItinerary, GeneratedDay, GeneratedActivity


class TravelPlanningGraph:
    """Manages creation, execution, and node bindings for the LangGraph workflow."""

    def __init__(
        self,
        intent_agent: Optional[IntentParserAgent] = None,
        places_agent: Optional[PlacesAgent] = None,
        weather_agent: Optional[WeatherAgent] = None,
        flight_agent: Optional[FlightAgent] = None,
        hotel_agent: Optional[HotelAgent] = None,
        itinerary_agent: Optional[ItineraryAgent] = None,
        budget_engine: Optional[BudgetEngine] = None,
        schedule_engine: Optional[ScheduleEngine] = None,
        max_revisions: int = 3,
    ):
        self.intent_agent = intent_agent or IntentParserAgent()
        self.places_agent = places_agent or PlacesAgent()
        self.weather_agent = weather_agent or WeatherAgent()
        self.flight_agent = flight_agent or FlightAgent()
        self.hotel_agent = hotel_agent or HotelAgent()
        self.itinerary_agent = itinerary_agent or ItineraryAgent()
        self.budget_engine = budget_engine or BudgetEngine()
        self.schedule_engine = schedule_engine or ScheduleEngine()
        self.max_revisions = max_revisions

    # -------------------------------------------------------------------------
    # Node Callbacks
    # -------------------------------------------------------------------------

    async def _execute_agent(self, agent: Any, state: TravelPlanningState) -> Dict[str, Any]:
        res = agent(state)
        if inspect.isawaitable(res):
            return await res
        return res

    async def intent_parser_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Node 1: Parses natural language prompt into structured parameters."""
        logger.info("[Graph] Running intent_parser_node")
        return await self._execute_agent(self.intent_agent, state)

    async def places_agent_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Worker Node: Discovers places & geocodes destination."""
        logger.info("[Graph] Running places_agent_node")
        return await self._execute_agent(self.places_agent, state)

    async def weather_agent_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Worker Node: Fetches live observations and forecast."""
        logger.info("[Graph] Running weather_agent_node")
        return await self._execute_agent(self.weather_agent, state)

    async def flight_agent_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Worker Node: Searches verified flight offers if origin is provided."""
        logger.info("[Graph] Running flight_agent_node")
        return await self._execute_agent(self.flight_agent, state)

    async def hotel_agent_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Worker Node: Searches verified accommodation offers."""
        logger.info("[Graph] Running hotel_agent_node")
        return await self._execute_agent(self.hotel_agent, state)

    async def itinerary_agent_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Node 3: Synthesizes day-wise itinerary preview."""
        logger.info("[Graph] Running itinerary_agent_node")
        return await self._execute_agent(self.itinerary_agent, state)

    async def validator_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Node 4: Deterministic validation via BudgetEngine and ScheduleEngine."""
        logger.info("[Graph] Running validator_node")
        itinerary_data = state.get("itinerary_preview") or {}
        days = itinerary_data.get("days", [])
        total_budget = state.get("total_budget")
        currency = state.get("currency", "USD")

        # 1. BudgetEngine validation
        # Gather verified items (flights and hotels)
        items: List[BudgetItemInput] = []
        for flight in state.get("flight_offers", []):
            price = flight.get("price", 0.0)
            curr = flight.get("currency", currency)
            airline = flight.get("airline_name", "Flight")
            items.append(
                BudgetItemInput(
                    name=f"Flight: {airline}",
                    category=BudgetItemCategory.FLIGHT.value,
                    amount=price,
                    currency=curr,
                    is_verified=True,
                )
            )

        for hotel in state.get("hotel_offers", []):
            price = hotel.get("price", 0.0)
            curr = hotel.get("currency", currency)
            hotel_name = hotel.get("accommodation_name", "Hotel")
            items.append(
                BudgetItemInput(
                    name=f"Hotel: {hotel_name}",
                    category=BudgetItemCategory.HOTEL.value,
                    amount=price,
                    currency=curr,
                    is_verified=True,
                )
            )

        for day in days:
            day_num = day.get("day_number", 1)
            for act in day.get("activities", []):
                items.append(
                    BudgetItemInput(
                        name=act.get("activity_name", "Activity"),
                        category=act.get("category", "activity"),
                        amount=act.get("estimated_cost", 0.0),
                        currency=act.get("currency", currency),
                        is_verified=False,
                        day_number=day_num,
                    )
                )

        target_budget = total_budget if total_budget is not None else 0.0
        budget_res = self.budget_engine.validate(
            total_budget=target_budget,
            currency=currency,
            items=items,
        )

        # If user did not declare an explicit total_budget limit, budget is considered valid
        is_budget_valid = True if total_budget is None else budget_res.is_valid

        # 2. ScheduleEngine validation
        schedule_res = self.schedule_engine.validate_itinerary(days)
        is_schedule_valid = schedule_res.is_valid

        is_overall_approved = is_budget_valid and is_schedule_valid
        curr_rev = state.get("revision_count", 0)

        status = "ready"
        if not is_overall_approved:
            if curr_rev < state.get("max_revisions", self.max_revisions):
                status = "revision"
            else:
                status = "ready_with_warnings"

        all_violations = []
        if total_budget is not None and not is_budget_valid:
            all_violations.extend(budget_res.violations)
        if not is_schedule_valid:
            all_violations.extend(schedule_res.violations)

        updates: Dict[str, Any] = {
            "budget_validation": budget_res.model_dump(),
            "schedule_validation": schedule_res.model_dump(),
            "is_approved": is_overall_approved,
            "status": status,
        }

        if is_overall_approved:
            updates["agent_logs"] = [
                "[Validator] Plan approved: deterministic budget and schedule validations passed."
            ]
        else:
            updates["agent_logs"] = [
                f"[Validator] Validation failed (iteration {curr_rev}/{self.max_revisions}): "
                f"{len(all_violations)} violation(s)."
            ]
            if all_violations:
                updates["errors"] = all_violations

        return updates

    async def revision_node(self, state: TravelPlanningState) -> Dict[str, Any]:
        """Node 5: Bounded revision step resolving validation violations."""
        curr_rev = state.get("revision_count", 0)
        new_rev = curr_rev + 1
        logger.info(f"[Graph] Running revision_node (iteration {new_rev}/{self.max_revisions})")

        # Compile revision notes from violations
        notes: List[str] = []
        b_val = state.get("budget_validation") or {}
        s_val = state.get("schedule_validation") or {}

        if state.get("total_budget") is not None and not b_val.get("is_valid", True):
            notes.extend(b_val.get("violations", []))
            notes.extend(b_val.get("suggestions", []))

        if not s_val.get("is_valid", True):
            notes.extend(s_val.get("violations", []))
            notes.extend(s_val.get("suggestions", []))

        # Adjust the itinerary
        itinerary_data = state.get("itinerary_preview") or {}
        days_data = itinerary_data.get("days", [])

        # 1. Fix schedule overlaps deterministically if present
        for day in days_data:
            acts = day.get("activities", [])
            # Re-sequence times sequentially to eliminate overlaps
            current_hour = 9
            current_minute = 0
            for act in acts:
                dur = act.get("duration_minutes", 90)
                start_str = f"{current_hour:02d}:{current_minute:02d}"
                end_total_mins = current_hour * 60 + current_minute + dur
                end_h = (end_total_mins // 60) % 24
                end_m = end_total_mins % 60
                end_str = f"{end_h:02d}:{end_m:02d}"

                act["start_time"] = start_str
                act["end_time"] = end_str

                # Add 30 min transit buffer for next activity
                next_start_mins = end_total_mins + 30
                current_hour = (next_start_mins // 60) % 24
                current_minute = next_start_mins % 60

        # 2. Fix budget overrun if needed by trimming flexible activity costs
        target_budget = state.get("total_budget")
        if target_budget is not None and not b_val.get("is_valid", True):
            overrun = float(b_val.get("variance", 0.0))
            if overrun < 0:  # deficit
                deficit = abs(overrun)
                # Count total flexible activities
                all_acts = [act for d in days_data for act in d.get("activities", [])]
                if all_acts:
                    cut_per_act = deficit / len(all_acts)
                    for act in all_acts:
                        act["estimated_cost"] = max(0.0, float(act.get("estimated_cost", 0.0)) - cut_per_act)

        # Recalculate total estimated activities cost
        new_total_cost = sum(
            float(act.get("estimated_cost", 0.0)) for d in days_data for act in d.get("activities", [])
        )
        itinerary_data["days"] = days_data
        itinerary_data["total_estimated_activities_cost"] = new_total_cost

        return {
            "revision_count": new_rev,
            "revision_notes": notes,
            "itinerary_preview": itinerary_data,
            "agent_logs": [
                f"[RevisionNode] Executed revision {new_rev}/{self.max_revisions} addressing {len(notes)} feedback item(s)."
            ],
        }

    # -------------------------------------------------------------------------
    # Routing Conditions
    # -------------------------------------------------------------------------

    def coordinator_route(self, state: TravelPlanningState) -> Any:
        """Determines whether to ask for clarification or fan out to parallel worker agents."""
        if state.get("needs_clarification", False):
            logger.info("[Graph] Clarification needed; stopping early at END")
            return END
        return ["places_agent", "weather_agent", "flight_agent", "hotel_agent"]

    def validation_route(self, state: TravelPlanningState) -> str:
        """Determines whether to terminate, or cycle through revision loop."""
        is_approved = state.get("is_approved", False)
        rev_count = state.get("revision_count", 0)
        max_revs = state.get("max_revisions", self.max_revisions)

        if is_approved or rev_count >= max_revs:
            logger.info(f"[Graph] Validation complete (approved={is_approved}, rev={rev_count}/{max_revs}); routing to END")
            return END

        logger.info(f"[Graph] Plan needs revision (rev={rev_count}/{max_revs}); routing to revision_node")
        return "revision_node"

    # -------------------------------------------------------------------------
    # Graph Construction
    # -------------------------------------------------------------------------

    def build(self) -> Any:
        """Constructs and compiles the stateful multi-agent LangGraph workflow."""
        builder = StateGraph(TravelPlanningState)

        # Register nodes
        builder.add_node("intent_parser", self.intent_parser_node)
        builder.add_node("places_agent", self.places_agent_node)
        builder.add_node("weather_agent", self.weather_agent_node)
        builder.add_node("flight_agent", self.flight_agent_node)
        builder.add_node("hotel_agent", self.hotel_agent_node)
        builder.add_node("itinerary_agent", self.itinerary_agent_node)
        builder.add_node("validator", self.validator_node)
        builder.add_node("revision_node", self.revision_node)

        # Entry edge
        builder.add_edge(START, "intent_parser")

        # Clarification branch or parallel worker fan-out
        builder.add_conditional_edges(
            "intent_parser",
            self.coordinator_route,
            ["places_agent", "weather_agent", "flight_agent", "hotel_agent", END],
        )

        # Worker fan-in to Itinerary Agent
        builder.add_edge("places_agent", "itinerary_agent")
        builder.add_edge("weather_agent", "itinerary_agent")
        builder.add_edge("flight_agent", "itinerary_agent")
        builder.add_edge("hotel_agent", "itinerary_agent")

        # Itinerary Agent to Validator
        builder.add_edge("itinerary_agent", "validator")

        # Validator to Revision Node or END (Bounded revision loop)
        builder.add_conditional_edges(
            "validator",
            self.validation_route,
            ["revision_node", END],
        )

        # Revision Node routes back to Validator
        builder.add_edge("revision_node", "validator")

        return builder.compile()


def create_travel_planning_graph(
    intent_agent: Optional[IntentParserAgent] = None,
    places_agent: Optional[PlacesAgent] = None,
    weather_agent: Optional[WeatherAgent] = None,
    flight_agent: Optional[FlightAgent] = None,
    hotel_agent: Optional[HotelAgent] = None,
    itinerary_agent: Optional[ItineraryAgent] = None,
    budget_engine: Optional[BudgetEngine] = None,
    schedule_engine: Optional[ScheduleEngine] = None,
    max_revisions: int = 3,
) -> Any:
    """Factory creating a compiled LangGraph workflow instance."""
    graph_manager = TravelPlanningGraph(
        intent_agent=intent_agent,
        places_agent=places_agent,
        weather_agent=weather_agent,
        flight_agent=flight_agent,
        hotel_agent=hotel_agent,
        itinerary_agent=itinerary_agent,
        budget_engine=budget_engine,
        schedule_engine=schedule_engine,
        max_revisions=max_revisions,
    )
    return graph_manager.build()
