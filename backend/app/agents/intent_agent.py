"""IntentParserAgent - Natural Language Travel Intent Parser.

Integrates OpenAI via LangChain with structured Pydantic outputs
to parse user requests into validated travel parameters, detecting missing
or ambiguous fields without fabricating dates or budgets.
"""

from typing import Any, Dict, Optional
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from app.core.config import settings
from app.core.logging import logger
from app.agents.prompts import INTENT_PARSER_SYSTEM_PROMPT
from app.agents.schemas import ParsedTravelIntent
from app.agents.state import TravelPlanningState


class IntentParserAgent:
    """Agent that translates natural-language prompts into structured ParsedTravelIntent."""

    def __init__(
        self,
        llm: Optional[Any] = None,
        model_name: str = "gpt-4o-mini",
        api_key: Optional[str] = None,
    ):
        """
        Args:
            llm: Optional pre-configured LangChain chat model (for testing or custom providers).
            model_name: Model identifier (default: "gpt-4o-mini").
            api_key: OpenAI API key (defaults to settings.OPENAI_API_KEY).
        """
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model_name = model_name
        self._llm = llm

    def _get_llm(self) -> Any:
        if self._llm is not None:
            return self._llm
        return ChatOpenAI(
            model=self.model_name,
            api_key=self.api_key,
            temperature=0.0,
        )

    async def parse(self, user_request: str) -> ParsedTravelIntent:
        """Parses natural-language travel request into structured ParsedTravelIntent.

        Args:
            user_request: The raw prompt string from the user.

        Returns:
            Validated ParsedTravelIntent model.
        """
        clean_request = (user_request or "").strip()
        if not clean_request:
            return ParsedTravelIntent(
                needs_clarification=True,
                missing_fields=["destination", "user_request"],
                clarification_questions=["What destination would you like to explore? Please describe your trip."],
            )

        messages = [
            SystemMessage(content=INTENT_PARSER_SYSTEM_PROMPT),
            HumanMessage(content=clean_request),
        ]

        llm = self._get_llm()
        structured_llm = llm.with_structured_output(ParsedTravelIntent)

        try:
            result = await structured_llm.ainvoke(messages)
            if isinstance(result, ParsedTravelIntent):
                return result
            elif isinstance(result, dict):
                return ParsedTravelIntent.model_validate(result)
            else:
                logger.warning(f"Unexpected output type from LLM: {type(result)}")
                return ParsedTravelIntent(
                    destination=None,
                    needs_clarification=True,
                    missing_fields=["destination"],
                    clarification_questions=["Could you please specify which city or country you would like to visit?"],
                )
        except Exception as e:
            logger.error(f"Error during intent parsing: {e}", exc_info=True)
            # Resilient fallback: preserve the raw request and prompt user
            return ParsedTravelIntent(
                destination=None,
                needs_clarification=True,
                missing_fields=["destination"],
                clarification_questions=[f"We could not fully parse your request. Please specify your destination and dates. (Details: {str(e)})"],
            )

    async def __call__(self, state: TravelPlanningState) -> Dict[str, Any]:
        """LangGraph node function implementation."""
        user_request = state.get("user_request", "")
        intent = await self.parse(user_request)

        updates: Dict[str, Any] = {
            "parsed_intent": intent.model_dump(),
            "destination": intent.destination,
            "origin": intent.origin,
            "start_date": intent.start_date,
            "end_date": intent.end_date,
            "total_budget": intent.total_budget,
            "currency": intent.currency,
            "traveler_count": intent.traveler_count,
            "interests": intent.interests,
            "travel_style": intent.travel_style,
            "needs_clarification": intent.needs_clarification,
            "missing_fields": intent.missing_fields,
            "clarification_questions": intent.clarification_questions,
            "status": "needs_clarification" if intent.needs_clarification else "planning",
        }

        if intent.needs_clarification:
            updates["agent_logs"] = [
                f"[IntentParser] Request needs clarification on: {', '.join(intent.missing_fields)}"
            ]
        else:
            updates["agent_logs"] = [
                f"[IntentParser] Successfully parsed destination '{intent.destination}', dates: {intent.start_date} to {intent.end_date}"
            ]

        return updates

