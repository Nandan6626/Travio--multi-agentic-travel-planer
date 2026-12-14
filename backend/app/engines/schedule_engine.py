"""ScheduleEngine - Deterministic Travel Schedule Validation Engine.

Pure Python, deterministic validation for itinerary schedules.
Validates activity time windows, detects overlapping events, checks transit buffers,
guards against traveler fatigue, and produces actionable feedback for the LangGraph revision loop.
"""

import datetime as dt
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from pydantic import BaseModel, Field, field_validator


def parse_time(val: Any) -> dt.time:
    """Parses dt.time or string 'HH:MM' / 'HH:MM:SS' into dt.time."""
    if isinstance(val, dt.time):
        return val
    if isinstance(val, dt.datetime):
        return val.time()
    if isinstance(val, str):
        parts = val.strip().split(":")
        if len(parts) >= 2:
            hour = int(parts[0])
            minute = int(parts[1])
            second = int(parts[2]) if len(parts) > 2 else 0
            return dt.time(hour=hour, minute=minute, second=second)
    raise ValueError(f"Unable to parse time from: {val!r}")


def time_to_minutes(t: dt.time) -> int:
    """Converts a dt.time to minutes since midnight."""
    return t.hour * 60 + t.minute


def minutes_to_str(m: int) -> str:
    """Converts minutes since midnight to HH:MM format."""
    hours = (m // 60) % 24
    mins = m % 60
    return f"{hours:02d}:{mins:02d}"


class ScheduledActivityInput(BaseModel):
    activity_name: str = Field(..., min_length=1, max_length=255, description="Name or title of activity")
    start_time: dt.time = Field(..., description="Activity start time")
    end_time: dt.time = Field(..., description="Activity end time")
    duration_minutes: Optional[int] = Field(None, ge=0, description="Declared duration in minutes")
    order_index: Optional[int] = Field(None, ge=0, description="Optional sequence ordering")
    location_name: Optional[str] = Field(None, description="Venue or location name")
    category: Optional[str] = Field("sightseeing", description="Activity category")
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def coerce_time(cls, v: Any) -> dt.time:
        return parse_time(v)


class DayScheduleInput(BaseModel):
    day_number: int = Field(..., ge=1, description="Day number (1, 2, ...)")
    date: Optional[dt.date] = Field(None, description="Optional calendar date")
    title: Optional[str] = Field(None, description="Day title or summary")
    activities: List[ScheduledActivityInput] = Field(default_factory=list)


class DayScheduleSummary(BaseModel):
    day_number: int
    activity_count: int
    first_activity_start: Optional[str] = None
    last_activity_end: Optional[str] = None
    total_active_minutes: int = 0
    violations: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class ScheduleValidationResult(BaseModel):
    is_valid: bool
    total_activities: int
    days_validated: int
    violations: List[str]
    warnings: List[str]
    suggestions: List[str]
    day_summaries: List[DayScheduleSummary]


class ScheduleEngine:
    """Deterministic schedule and timeline validation engine."""

    def __init__(
        self,
        min_transit_buffer_minutes: int = 15,
        max_daily_active_hours: float = 12.0,
        earliest_allowed_time: dt.time = dt.time(6, 0),
        latest_allowed_time: dt.time = dt.time(23, 59),
        duration_tolerance_minutes: int = 10,
    ):
        """
        Args:
            min_transit_buffer_minutes: Minimum minutes recommended between consecutive activities.
            max_daily_active_hours: Maximum total active hours per day before fatigue warning.
            earliest_allowed_time: Earliest sensible activity start time (default 06:00).
            latest_allowed_time: Latest sensible activity end time (default 23:59).
            duration_tolerance_minutes: Allowed mismatch between (end - start) and declared duration.
        """
        self.min_transit_buffer_minutes = min_transit_buffer_minutes
        self.max_daily_active_hours = max_daily_active_hours
        self.earliest_allowed_time = earliest_allowed_time
        self.latest_allowed_time = latest_allowed_time
        self.duration_tolerance_minutes = duration_tolerance_minutes

    def validate_day(self, day: DayScheduleInput) -> DayScheduleSummary:
        """Validates schedule constraints for a single day.

        Checks:
        1. Start time must precede end time.
        2. No overlapping time windows between activities.
        3. Sufficient transit buffer between consecutive activities.
        4. Day boundary constraints (sensible waking hours).
        5. Total daily active load (fatigue check).
        6. Duration consistency.
        """
        day_violations: List[str] = []
        day_warnings: List[str] = []
        acts = day.activities
        day_num = day.day_number

        if not acts:
            return DayScheduleSummary(
                day_number=day_num,
                activity_count=0,
                total_active_minutes=0,
                violations=[],
                warnings=[],
            )

        # 1. Individual activity checks
        total_active_mins = 0
        earliest_min = time_to_minutes(self.earliest_allowed_time)
        latest_min = time_to_minutes(self.latest_allowed_time)

        for act in acts:
            s_min = time_to_minutes(act.start_time)
            e_min = time_to_minutes(act.end_time)

            # Sequence check: end > start
            if e_min <= s_min:
                day_violations.append(
                    f"Day {day_num}: Activity '{act.activity_name}' has invalid time sequence "
                    f"(end_time {act.end_time.strftime('%H:%M')} <= start_time {act.start_time.strftime('%H:%M')})."
                )
                continue

            duration = e_min - s_min
            total_active_mins += duration

            # Duration consistency check
            if act.duration_minutes is not None:
                diff = abs(duration - act.duration_minutes)
                if diff > self.duration_tolerance_minutes:
                    day_warnings.append(
                        f"Day {day_num}: Activity '{act.activity_name}' declared duration "
                        f"({act.duration_minutes} min) differs from time window "
                        f"({act.start_time.strftime('%H:%M')} to {act.end_time.strftime('%H:%M')}, {duration} min)."
                    )

            # Sensible waking hours
            if s_min < earliest_min:
                day_warnings.append(
                    f"Day {day_num}: Activity '{act.activity_name}' starts unusually early at {act.start_time.strftime('%H:%M')}."
                )
            if e_min > latest_min:
                day_warnings.append(
                    f"Day {day_num}: Activity '{act.activity_name}' ends unusually late at {act.end_time.strftime('%H:%M')}."
                )

        # 2. Collision / Overlap detection (compare all pairs)
        n = len(acts)
        for i in range(n):
            for j in range(i + 1, n):
                a1 = acts[i]
                a2 = acts[j]
                s1, e1 = time_to_minutes(a1.start_time), time_to_minutes(a1.end_time)
                s2, e2 = time_to_minutes(a2.start_time), time_to_minutes(a2.end_time)

                # Skip invalid activities
                if e1 <= s1 or e2 <= s2:
                    continue

                overlap_start = max(s1, s2)
                overlap_end = min(e1, e2)

                if overlap_start < overlap_end:
                    overlap_duration = overlap_end - overlap_start
                    day_violations.append(
                        f"Day {day_num} schedule collision: '{a1.activity_name}' "
                        f"({a1.start_time.strftime('%H:%M')}-{a1.end_time.strftime('%H:%M')}) "
                        f"overlaps with '{a2.activity_name}' "
                        f"({a2.start_time.strftime('%H:%M')}-{a2.end_time.strftime('%H:%M')}) "
                        f"by {overlap_duration} minutes."
                    )

        # 3. Transit buffer check (on chronological order)
        valid_acts = [a for a in acts if time_to_minutes(a.end_time) > time_to_minutes(a.start_time)]
        sorted_acts = sorted(valid_acts, key=lambda a: (time_to_minutes(a.start_time), time_to_minutes(a.end_time)))

        for i in range(len(sorted_acts) - 1):
            curr_act = sorted_acts[i]
            next_act = sorted_acts[i + 1]
            curr_end = time_to_minutes(curr_end_time := curr_act.end_time)
            next_start = time_to_minutes(next_start_time := next_act.start_time)

            if next_start >= curr_end:
                buffer_gap = next_start - curr_end
                if buffer_gap < self.min_transit_buffer_minutes:
                    # Check if locations are different or unknown
                    loc1 = (curr_act.location_name or "").strip().lower()
                    loc2 = (next_act.location_name or "").strip().lower()
                    if not loc1 or not loc2 or loc1 != loc2:
                        day_warnings.append(
                            f"Day {day_num}: Short transit buffer ({buffer_gap} min) between "
                            f"'{curr_act.activity_name}' (ends {curr_end_time.strftime('%H:%M')}) "
                            f"and '{next_act.activity_name}' (starts {next_start_time.strftime('%H:%M')}). "
                            f"Recommended buffer is at least {self.min_transit_buffer_minutes} min."
                        )

        # 4. Total daily active load / fatigue check
        max_active_mins = int(self.max_daily_active_hours * 60)
        if total_active_mins > max_active_mins:
            total_hrs = total_active_mins / 60.0
            day_warnings.append(
                f"Day {day_num}: High daily activity load ({total_hrs:.1f} hours). "
                f"Recommended limit is {self.max_daily_active_hours:.1f} hours to avoid traveler exhaustion."
            )

        first_start = sorted_acts[0].start_time.strftime("%H:%M") if sorted_acts else None
        last_end = sorted_acts[-1].end_time.strftime("%H:%M") if sorted_acts else None

        return DayScheduleSummary(
            day_number=day_num,
            activity_count=len(acts),
            first_activity_start=first_start,
            last_activity_end=last_end,
            total_active_minutes=total_active_mins,
            violations=day_violations,
            warnings=day_warnings,
        )

    def validate_itinerary(
        self,
        days: Sequence[Union[DayScheduleInput, Dict[str, Any], Any]],
    ) -> ScheduleValidationResult:
        """Validates all days in an itinerary.

        Args:
            days: Sequence of DayScheduleInput, dicts, or Pydantic itinerary models.

        Returns:
            ScheduleValidationResult with comprehensive diagnostics and actionable suggestions.
        """
        all_violations: List[str] = []
        all_warnings: List[str] = []
        suggestions: List[str] = []
        day_summaries: List[DayScheduleSummary] = []
        total_acts = 0

        parsed_days: List[DayScheduleInput] = []

        for idx, d in enumerate(days, start=1):
            if isinstance(d, DayScheduleInput):
                parsed_days.append(d)
            elif isinstance(d, dict):
                day_num = d.get("day_number", idx)
                date_val = d.get("date")
                title_val = d.get("title")
                raw_acts = d.get("items", d.get("activities", []))
                acts: List[ScheduledActivityInput] = []
                for act in raw_acts:
                    if isinstance(act, ScheduledActivityInput):
                        acts.append(act)
                    elif isinstance(act, dict):
                        acts.append(
                            ScheduledActivityInput(
                                activity_name=act.get("activity_name", act.get("name", "Activity")),
                                start_time=act["start_time"],
                                end_time=act["end_time"],
                                duration_minutes=act.get("duration_minutes"),
                                order_index=act.get("order_index"),
                                location_name=act.get("location_name"),
                                category=act.get("category", "sightseeing"),
                            )
                        )
                parsed_days.append(
                    DayScheduleInput(day_number=day_num, date=date_val, title=title_val, activities=acts)
                )
            else:
                # Pydantic or ORM model
                day_num = getattr(d, "day_number", idx)
                date_val = getattr(d, "date", None)
                title_val = getattr(d, "title", None)
                raw_acts = getattr(d, "items", getattr(d, "activities", []))
                acts = []
                for act in raw_acts:
                    if isinstance(act, ScheduledActivityInput):
                        acts.append(act)
                    else:
                        acts.append(
                            ScheduledActivityInput(
                                activity_name=getattr(act, "activity_name", getattr(act, "name", "Activity")),
                                start_time=getattr(act, "start_time"),
                                end_time=getattr(act, "end_time"),
                                duration_minutes=getattr(act, "duration_minutes", None),
                                order_index=getattr(act, "order_index", None),
                                location_name=getattr(act, "location_name", None),
                                category=getattr(act, "category", "sightseeing"),
                            )
                        )
                parsed_days.append(
                    DayScheduleInput(day_number=day_num, date=date_val, title=title_val, activities=acts)
                )

        for day in parsed_days:
            summary = self.validate_day(day)
            day_summaries.append(summary)
            total_acts += summary.activity_count
            all_violations.extend(summary.violations)
            all_warnings.extend(summary.warnings)

        # Actionable suggestions for the revision agent
        if all_violations:
            suggestions.append(
                f"Schedule contains {len(all_violations)} critical time collision(s) or sequence error(s). "
                "Adjust overlapping activity start and end times to eliminate overlap."
            )

        short_transit_count = sum(1 for w in all_warnings if "transit buffer" in w.lower())
        if short_transit_count > 0:
            suggestions.append(
                f"Found {short_transit_count} tight transit connection(s). "
                f"Consider adding at least {self.min_transit_buffer_minutes} minutes between consecutive activities."
            )

        fatigue_count = sum(1 for w in all_warnings if "fatigue" in w.lower() or "active load" in w.lower())
        if fatigue_count > 0:
            suggestions.append(
                f"{fatigue_count} day(s) exceed {self.max_daily_active_hours:.0f} hours of scheduled activities. "
                "Consider spreading activities across other days or shortening event durations."
            )

        is_valid = len(all_violations) == 0

        return ScheduleValidationResult(
            is_valid=is_valid,
            total_activities=total_acts,
            days_validated=len(parsed_days),
            violations=all_violations,
            warnings=all_warnings,
            suggestions=suggestions,
            day_summaries=day_summaries,
        )

