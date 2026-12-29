import calendar
import io
import logging
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands

from config import Config
from services.composition_service import composition_sync_service
from services.forum_tag_service import forum_tag_service
from services.mission_poll_service import fetch_all_forum_threads
from services.schedule_config_repository import schedule_config_repository
from services.year_review_markdown import build_year_review_markdown
from services.year_review_service import YearReview, year_review_service

logger = logging.getLogger(__name__)

UK_TZ = ZoneInfo("Europe/London")
_MAX_FIELD = 1024
_MAX_COMPOSITION_ROWS = 10


def _bar(value: int, maximum: int, width: int = 12) -> str:
    if maximum <= 0 or value <= 0:
        return ""
    return "█" * max(1, round(width * value / maximum))


def _ranked(rows: list[tuple[str, int]], suffix: str = "") -> str:
    if not rows:
        return "—"
    text = "\n".join(f"**{i}.** {name} — {count}{suffix}" for i, (name, count) in enumerate(rows, 1))
    return text[:_MAX_FIELD]


def _delta(current: int, previous: int) -> str:
    diff = current - previous
    sign = "+" if diff > 0 else ""
    return f"{current} ({sign}{diff})"


def build_year_review_embed(review: YearReview) -> discord.Embed:
    embed = discord.Embed(
        title=f"📊 Year in Review — {review.year}",
        colour=discord.Colour.gold(),
    )
    if review.is_partial_year:
        embed.description = "*Year is still in progress — numbers cover events up to today.*"

    # Missions / trainings
    mission_lines = [
        f"**Played:** {review.missions_played}",
        f"**Cancelled:** {review.missions_cancelled}",
    ]
    if review.missions_unset:
        mission_lines.append(f"**No mission set:** {review.missions_unset}")
    mission_lines.append(f"**Thursday / Sunday:** {review.thursday_missions} / {review.sunday_missions}")
    mission_lines.append(
        f"**Different missions:** {review.unique_missions} "
        f"({review.new_missions} first-time, {review.replayed_plays} replays)"
    )
    embed.add_field(name="🎯 Missions", value="\n".join(mission_lines), inline=True)
    embed.add_field(
        name="🎓 Trainings",
        value=f"**Played:** {review.trainings_played}\n**Cancelled:** {review.trainings_cancelled}",
        inline=True,
    )

    # Monthly chart
    peak = max(review.monthly_missions) if review.monthly_missions else 0
    chart = "\n".join(
        f"{calendar.month_abbr[i + 1]} {_bar(n, peak):<12} {n}"
        for i, n in enumerate(review.monthly_missions)
    )
    embed.add_field(name="📅 Missions per month", value=f"```\n{chart}\n```", inline=False)

    # Compositions
    if review.compositions:
        total = sum(n for _, n in review.compositions)
        rows = review.compositions[:_MAX_COMPOSITION_ROWS]
        lines = [f"**{name}** — {n} ({n / total:.0%})" for name, n in rows]
        rest = review.compositions[_MAX_COMPOSITION_ROWS:]
        if rest:
            lines.append(f"Other — {sum(n for _, n in rest)}")
        comp_text = "\n".join(lines)
    else:
        comp_text = "No composition data stored yet."
    if review.missions_without_composition:
        comp_text += (
            f"\n*{review.missions_with_composition} of {review.missions_played} missions "
            f"have composition data.*"
        )
    embed.add_field(name="🧩 Compositions", value=comp_text[:_MAX_FIELD], inline=False)

    # Top lists
    embed.add_field(name="🔁 Most replayed missions", value=_ranked(review.top_missions, "×"), inline=True)
    embed.add_field(name="🎓 Most frequent training topics", value=_ranked(review.top_trainings, " sessions"), inline=True)
    embed.add_field(name="\u200b", value="\u200b", inline=False)
    embed.add_field(name="✍️ Top mission makers", value=_ranked(review.top_mission_creators), inline=True)
    embed.add_field(name="🧑‍🏫 Top trainers", value=_ranked(review.top_trainers), inline=True)

    # Polls
    poll_lines = [
        f"**Held:** {review.polls_total}",
        f"**Completed:** {review.polls_completed}",
        f"**Cancelled/failed:** {review.polls_failed}",
    ]
    if review.poll_frameworks:
        poll_lines.append(
            "**Frameworks:** " + ", ".join(f"{name} ({n})" for name, n in review.poll_frameworks)
        )
    embed.add_field(name="🗳️ Mission polls", value="\n".join(poll_lines)[:_MAX_FIELD], inline=False)

    # LOA
    if review.loa_count:
        loa_lines = [
            f"**Leaves filed:** {review.loa_count} by {review.loa_members} members",
            f"**Average length:** {review.loa_avg_days:.1f} days",
        ]
        if review.loa_busiest_month:
            loa_lines.append(f"**Busiest month:** {calendar.month_name[review.loa_busiest_month]}")
        embed.add_field(name="🏖️ Leave of absence", value="\n".join(loa_lines), inline=False)

    # Comparison
    if review.previous:
        prev = review.previous
        embed.add_field(
            name=f"📈 vs {prev.year}",
            value=(
                f"**Missions played:** {_delta(review.missions_played, prev.missions_played)}\n"
                f"**Missions cancelled:** {_delta(review.missions_cancelled, prev.missions_cancelled)}\n"
                f"**Trainings played:** {_delta(review.trainings_played, prev.trainings_played)}"
            ),
            inline=False,
        )

    return embed


class YearReviewDownloadView(discord.ui.View):
    """Button that sends the full report as a .md file."""

    def __init__(self, review: YearReview):
        super().__init__(timeout=3600)
        self.review = review

    @discord.ui.button(label="Download full report (.md)", emoji="📄", style=discord.ButtonStyle.secondary)
    async def download(self, interaction: discord.Interaction, button: discord.ui.Button):
        markdown = build_year_review_markdown(self.review)
        file = discord.File(
            io.BytesIO(markdown.encode("utf-8")),
            filename=f"year_review_{self.review.year}.md",
        )
        await interaction.response.send_message(file=file, ephemeral=True)


class YearReviewCommand(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @staticmethod
    async def _is_admin_or_editor(interaction: discord.Interaction) -> bool:
        guild = interaction.guild
        if not guild:
            return False
        member = interaction.user
        if not isinstance(member, discord.Member):
            member = await guild.fetch_member(interaction.user.id)
        is_admin = any(getattr(r.permissions, "administrator", False) for r in member.roles)
        has_editor = any(r.name.strip().lower() == "editor" for r in member.roles)
        return is_admin or has_editor

    @app_commands.guilds(Config.GUILD_ID)
    @app_commands.command(
        name="yearreview",
        description="Show the year-in-review overview (missions, cancels, compositions, ...)",
    )
    @app_commands.describe(
        year="Year to summarise (default: current year)",
        public="Post publicly in this channel instead of only to you (default: no)",
    )
    async def yearreview_command(
        self,
        interaction: discord.Interaction,
        year: Optional[app_commands.Range[int, 2015, 2100]] = None,
        public: bool = False,
    ):
        if not interaction.guild:
            await interaction.response.send_message(
                "❌ This command can only be used in a server.", ephemeral=True
            )
            return
        if not await self._is_admin_or_editor(interaction):
            await interaction.response.send_message(
                "❌ You must be an admin or have the @Editor role to use this command.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=not public)
        target_year = year or datetime.now(UK_TZ).year
        try:
            review = await year_review_service.build(interaction.guild.id, target_year)
            await interaction.followup.send(
                embed=build_year_review_embed(review),
                view=YearReviewDownloadView(review),
                ephemeral=not public,
            )
        except Exception as e:
            logger.error(f"/yearreview failed: {e}", exc_info=True)
            await interaction.followup.send(f"❌ Could not build the year review: {e}", ephemeral=True)

    @app_commands.guilds(Config.GUILD_ID)
    @app_commands.command(
        name="yearreviewsync",
        description="Fill in mission compositions for a year from the briefing forum",
    )
    @app_commands.describe(
        year="Year to sync (default: current year)",
        overwrite="Re-read events that already have a composition (default: no)",
    )
    async def yearreviewsync_command(
        self,
        interaction: discord.Interaction,
        year: Optional[app_commands.Range[int, 2015, 2100]] = None,
        overwrite: bool = False,
    ):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message(
                "❌ This command can only be used in a server.", ephemeral=True
            )
            return
        if not await self._is_admin_or_editor(interaction):
            await interaction.response.send_message(
                "❌ You must be an admin or have the @Editor role to use this command.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        config = await schedule_config_repository.get_config(guild.id)
        briefing_channel_id = config.get("briefing_channel_id") if config else None
        if not briefing_channel_id:
            await interaction.followup.send(
                "❌ No briefing forum channel configured. Use `/configure` first.", ephemeral=True
            )
            return

        target_year = year or datetime.now(UK_TZ).year
        try:
            await forum_tag_service.ensure_cache(guild, briefing_channel_id)
            threads = await fetch_all_forum_threads(guild, briefing_channel_id)
            if not threads:
                await interaction.followup.send(
                    "❌ No briefing threads found in the forum channel.", ephemeral=True
                )
                return

            result = await composition_sync_service.sync_year(
                guild.id,
                threads,
                target_year,
                overwrite=overwrite,
                preferred_labels=forum_tag_service.composition_tags,
            )
        except Exception as e:
            logger.error(f"/yearreviewsync failed: {e}", exc_info=True)
            await interaction.followup.send(f"❌ Composition sync failed: {e}", ephemeral=True)
            return

        lines = [
            f"✅ **Composition sync {result.year}**",
            f"Missions checked: {result.checked}",
            f"Updated: {result.updated}",
            f"Already set (skipped): {result.already_set}",
            f"No matching briefing thread: {len(result.no_thread)}",
            f"Briefing found but no composition: {len(result.no_composition)}",
        ]
        if result.raw_mappings:
            lines.append("\n**Text → stored composition**")
            for raw, stored in list(result.raw_mappings.items())[:10]:
                lines.append(f"• `{raw[:40]}` → {stored}")
        if result.no_thread:
            lines.append("\n**No thread (first 8)**")
            lines.extend(f"• {item[:80]}" for item in result.no_thread[:8])
        if result.no_composition:
            lines.append("\n**No composition (first 8)**")
            lines.extend(f"• {item[:80]}" for item in result.no_composition[:8])

        await interaction.followup.send("\n".join(lines)[:1990], ephemeral=True)


async def setup(bot):
    await bot.add_cog(YearReviewCommand(bot))
    logger.info("YearReviewCommand cog loaded")
