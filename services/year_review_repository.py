from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from .database_connection import db_connection

UK_TZ = ZoneInfo("Europe/London")


class YearReviewRepository:
    """Queries used by the year-in-review feature.

    Reads from existing tables and owns the ``events.composition`` /
    ``events.briefing_thread_id`` columns.  Nothing here changes the
    behaviour of ``EventRepository``.
    """

    async def get_compositions(self, guild_id: int) -> dict[int, str]:
        """Return {event_id: composition} for events that have one stored."""
        query = """
        SELECT id, composition
        FROM events
        WHERE guild_id = $1
          AND composition IS NOT NULL
          AND btrim(composition) <> '';
        """
        rows = await db_connection.execute_query(query, guild_id)
        return {int(row["id"]): row["composition"] for row in rows}

    async def set_composition(
        self,
        event_id: int,
        composition: str,
        briefing_thread_id: Optional[int] = None,
    ) -> bool:
        query = """
        UPDATE events
        SET composition = $2, briefing_thread_id = $3
        WHERE id = $1;
        """
        result = await db_connection.execute_command(
            query, event_id, composition[:100], briefing_thread_id
        )
        return result == "UPDATE 1"

    async def get_completed_poll_winners(self, guild_id: int) -> dict[int, int]:
        """Return {target_event_id: winning_thread_id} for completed polls."""
        query = """
        SELECT target_event_id, winning_thread_id
        FROM mission_polls
        WHERE guild_id = $1
          AND status = 'completed'
          AND winning_thread_id IS NOT NULL
        ORDER BY created_at;
        """
        rows = await db_connection.execute_query(query, guild_id)
        return {int(row["target_event_id"]): int(row["winning_thread_id"]) for row in rows}

    async def get_polls_in_year(self, guild_id: int, year: int) -> list[dict]:
        start = datetime(year, 1, 1, tzinfo=UK_TZ).astimezone(timezone.utc)
        end = datetime(year + 1, 1, 1, tzinfo=UK_TZ).astimezone(timezone.utc)
        query = """
        SELECT status, framework_filter, composition_filter
        FROM mission_polls
        WHERE guild_id = $1
          AND created_at >= $2
          AND created_at < $3;
        """
        rows = await db_connection.execute_query(query, guild_id, start, end)
        return [dict(row) for row in rows]

    async def get_loas_in_year(self, guild_id: int, year: int) -> list[dict]:
        query = """
        SELECT user_id, start_date, end_date
        FROM leave_of_absence
        WHERE guild_id = $1
          AND start_date >= $2
          AND start_date <= $3;
        """
        rows = await db_connection.execute_query(
            query, guild_id, date(year, 1, 1), date(year, 12, 31)
        )
        return [dict(row) for row in rows]


year_review_repository = YearReviewRepository()
