"""Unit tests for IntentParserAgent and ParsedTravelIntent schema.

Tests extraction of destination, dates, budget, currency, travelers,
handling of ambiguous or missing travel info, and mock LLM integration.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from app.agents.schemas import ParsedTravelIntent
from app.agents.intent_agent import IntentParserAgent
from app.agents.state import TravelPlanningState


@pytest.fixture
def mock_llm():
    mock = MagicMock()
    structured_mock = MagicMock()
    mock.with_structured_output.return_value = structured_mock
    return mock


@pytest.mark.asyncio
async def test_intent_parsing_valid_full_request(mock_llm):
    expected_intent = ParsedTravelIntent(
        destination="Tokyo, Japan",
        origin="SFO",
        start_date="2026-05-10",
        end_date="2026-05-20",
        duration_days=10,
        total_budget=3500.0,
        currency="USD",
        traveler_count=2,
        interests=["anime", "sushi", "temples"],
        travel_style="balanced",
        needs_clarification=False,
    )

    mock_llm.with_structured_output.return_value.ainvoke = AsyncMock(return_value=expected_intent)

    agent = IntentParserAgent(llm=mock_llm)
    result = await agent.parse("Plan a 10-day trip to Tokyo from SFO for 2 people with $3500 budget from May 10 to May 20, 2026.")

    assert result.destination == "Tokyo, Japan"
    assert result.origin == "SFO"
    assert result.start_date == "2026-05-10"
    assert result.end_date == "2026-05-20"
    assert result.total_budget == 3500.0
    assert result.currency == "USD"
    assert result.traveler_count == 2
    assert "anime" in result.interests
    assert result.needs_clarification is False


@pytest.mark.asyncio
async def test_intent_parsing_missing_destination_prompts_clarification():
    agent = IntentParserAgent()
    # Empty prompt
    result = await agent.parse("")

    assert result.needs_clarification is True
    assert "destination" in result.missing_fields
    assert len(result.clarification_questions) > 0


@pytest.mark.asyncio
async def test_intent_schema_inverted_dates_triggers_clarification():
    # Model validator catches inverted dates
    intent = ParsedTravelIntent(
        destination="Rome, Italy",
        start_date="2026-06-15",
        end_date="2026-06-10",  # Before start date
    )

    assert intent.needs_clarification is True
    assert "end_date" in intent.missing_fields
    assert any("cannot be before start date" in q for q in intent.clarification_questions)


@pytest.mark.asyncio
async def test_intent_parsing_llm_exception_fallback(mock_llm):
    mock_llm.with_structured_output.return_value.ainvoke = AsyncMock(
        side_effect=RuntimeError("OpenAI connection timeout")
    )

    agent = IntentParserAgent(llm=mock_llm)
    result = await agent.parse("Trip to Paris")

    assert result.needs_clarification is True
    assert "destination" in result.missing_fields
    assert any("could not fully parse" in q for q in result.clarification_questions)


@pytest.mark.asyncio
async def test_intent_agent_node_call(mock_llm):
    expected_intent = ParsedTravelIntent(
        destination="London",
        origin="JFK",
        start_date="2026-08-01",
        end_date="2026-08-07",
        total_budget=2000.0,
        currency="USD",
        traveler_count=1,
        interests=["museums", "history"],
        needs_clarification=False,
    )
    mock_llm.with_structured_output.return_value.ainvoke = AsyncMock(return_value=expected_intent)

    agent = IntentParserAgent(llm=mock_llm)
    state: TravelPlanningState = {
        "user_request": "Fly from JFK to London on August 1st for a week, budget $2000.",
    }

    updates = await agent(state)

    assert updates["destination"] == "London"
    assert updates["origin"] == "JFK"
    assert updates["start_date"] == "2026-08-01"
    assert updates["total_budget"] == 2000.0
    assert updates["status"] == "planning"
    assert len(updates["agent_logs"]) == 1
    assert "Successfully parsed destination 'London'" in updates["agent_logs"][0]

