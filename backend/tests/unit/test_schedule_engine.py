"""Unit tests for ScheduleEngine.

Validates deterministic schedule checks: time ordering, collision/overlap detection,
transit buffer verification, traveler fatigue prevention, and multi-day itinerary aggregation.
"""

import datetime as dt
import pytest
from app.engines.schedule_engine import (
    ScheduleEngine,
    ScheduledActivityInput,
    DayScheduleInput,
    parse_time,
)


@pytest.fixture
def schedule_engine():
    return ScheduleEngine(min_transit_buffer_minutes=15, max_daily_active_hours=10.0)


def test_parse_time_utility():
    assert parse_time("08:30") == dt.time(8, 30)
    assert parse_time("17:45:30") == dt.time(17, 45, 30)
    assert parse_time(dt.time(10, 0)) == dt.time(10, 0)
    assert parse_time(dt.datetime(2025, 1, 1, 14, 20)) == dt.time(14, 20)

    with pytest.raises(ValueError):
        parse_time("invalid-time")


def test_valid_day_schedule(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Morning Museum Visit",
                start_time="09:00",
                end_time="11:30",
                duration_minutes=150,
                location_name="Louvre Museum",
            ),
            ScheduledActivityInput(
                activity_name="Lunch Break",
                start_time="12:00",
                end_time="13:30",
                duration_minutes=90,
                location_name="Cafe de Flore",
            ),
            ScheduledActivityInput(
                activity_name="Eiffel Tower Tour",
                start_time="14:30",
                end_time="17:00",
                duration_minutes=150,
                location_name="Eiffel Tower",
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert summary.activity_count == 3
    assert len(summary.violations) == 0
    assert len(summary.warnings) == 0
    assert summary.total_active_minutes == 390
    assert summary.first_activity_start == "09:00"
    assert summary.last_activity_end == "17:00"


def test_invalid_time_sequence_violation(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Backwards Activity",
                start_time="14:00",
                end_time="13:00",  # Ends before it starts
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.violations) == 1
    assert "invalid time sequence" in summary.violations[0]


def test_overlap_collision_detection(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Boat Cruise",
                start_time="10:00",
                end_time="12:00",
                location_name="Seine River",
            ),
            ScheduledActivityInput(
                activity_name="Cathedral Tour",
                start_time="11:30",  # Overlaps with boat cruise by 30 mins
                end_time="13:00",
                location_name="Notre Dame",
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.violations) == 1
    assert "schedule collision" in summary.violations[0]
    assert "overlaps with 'Cathedral Tour'" in summary.violations[0]
    assert "by 30 minutes" in summary.violations[0]


def test_short_transit_buffer_warning(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Museum Visit",
                start_time="10:00",
                end_time="11:30",
                location_name="Museum A",
            ),
            ScheduledActivityInput(
                activity_name="City Walk",
                start_time="11:35",  # Only 5 min buffer (below 15 min)
                end_time="13:00",
                location_name="Park B",
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.violations) == 0
    assert len(summary.warnings) == 1
    assert "Short transit buffer (5 min)" in summary.warnings[0]


def test_declared_duration_mismatch_warning(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Walking Tour",
                start_time="10:00",
                end_time="12:00",  # 120 minutes window
                duration_minutes=60,  # Declared only 60 minutes
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.violations) == 0
    assert len(summary.warnings) == 1
    assert "declared duration (60 min) differs from time window" in summary.warnings[0]


def test_unusual_waking_hours_warning(schedule_engine):
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Ultra Early Sunrise Hike",
                start_time="04:30",  # Earlier than 06:00
                end_time="07:00",
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.warnings) >= 1
    assert "starts unusually early at 04:30" in summary.warnings[0]


def test_high_daily_load_fatigue_warning(schedule_engine):
    # max_daily_active_hours = 10.0 (600 minutes)
    day = DayScheduleInput(
        day_number=1,
        activities=[
            ScheduledActivityInput(
                activity_name="Exhausting Hike Part 1",
                start_time="07:00",
                end_time="13:00",  # 360 min
            ),
            ScheduledActivityInput(
                activity_name="Exhausting Hike Part 2",
                start_time="14:00",
                end_time="21:00",  # 420 min -> total 780 min (13 hrs)
            ),
        ],
    )

    summary = schedule_engine.validate_day(day)

    assert len(summary.violations) == 0
    assert any("High daily activity load (13.0 hours)" in w for w in summary.warnings)


def test_validate_itinerary_multi_day(schedule_engine):
    days = [
        {
            "day_number": 1,
            "items": [
                {"activity_name": "Check-in", "start_time": "14:00", "end_time": "15:00"},
                {"activity_name": "Welcome Walk", "start_time": "16:00", "end_time": "18:00"},
            ],
        },
        {
            "day_number": 2,
            "items": [
                {"activity_name": "Tour A", "start_time": "10:00", "end_time": "12:00"},
                {"activity_name": "Tour B", "start_time": "11:00", "end_time": "13:00"},  # Overlap on day 2
            ],
        },
    ]

    result = schedule_engine.validate_itinerary(days)

    assert result.is_valid is False
    assert result.days_validated == 2
    assert result.total_activities == 4
    assert len(result.violations) == 1
    assert "Day 2 schedule collision" in result.violations[0]
    assert len(result.suggestions) > 0

