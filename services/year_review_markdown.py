import calendar

from .year_review_service import YearReview


def _table(headers: tuple[str, str], rows: list[tuple[str, int]]) -> list[str]:
    if not rows:
        return ["_No data._", ""]
    lines = [f"| {headers[0]} | {headers[1]} |", "| --- | ---: |"]
    for name, count in rows:
        safe = str(name).replace("|", "\\|")
        lines.append(f"| {safe} | {count} |")
    lines.append("")
    return lines


def _delta(current: int, previous: int) -> str:
    diff = current - previous
    sign = "+" if diff > 0 else ""
    return f"{current} ({sign}{diff})"


def build_year_review_markdown(review: YearReview) -> str:
    """Render the full year review (no list truncation) as Markdown."""
    out: list[str] = [f"# Year in Review - {review.year}", ""]
    if review.is_partial_year:
        out += ["_Year is still in progress - numbers cover events up to today._", ""]

    out += ["## Missions", ""]
    out += [
        f"- **Played:** {review.missions_played}",
        f"- **Cancelled:** {review.missions_cancelled}",
    ]
    if review.missions_unset:
        out.append(f"- **No mission set:** {review.missions_unset}")
    out += [
        f"- **Thursday / Sunday:** {review.thursday_missions} / {review.sunday_missions}",
        f"- **Different missions:** {review.unique_missions} "
        f"({review.new_missions} first-time, {review.replayed_plays} replays)",
        "",
        "## Trainings",
        "",
        f"- **Played:** {review.trainings_played}",
        f"- **Cancelled:** {review.trainings_cancelled}",
        "",
        "## Missions per month",
        "",
    ]
    out += ["| Month | Missions |", "| --- | ---: |"]
    for i, n in enumerate(review.monthly_missions):
        out.append(f"| {calendar.month_name[i + 1]} | {n} |")
    out.append("")

    out += ["## Compositions", ""]
    if review.compositions:
        total = sum(n for _, n in review.compositions)
        out += ["| Composition | Missions | Share |", "| --- | ---: | ---: |"]
        for name, n in review.compositions:
            out.append(f"| {name.replace('|', chr(92) + '|')} | {n} | {n / total:.0%} |")
        out.append("")
        if review.missions_without_composition:
            out += [
                f"_{review.missions_with_composition} of {review.missions_played} missions "
                f"have composition data._",
                "",
            ]
    else:
        out += ["_No composition data stored yet._", ""]

    out += ["## Missions played (most played first)", ""]
    out += _table(("Mission", "Times played"), review.all_missions)
    out += ["## Training topics", ""]
    out += _table(("Training", "Sessions"), review.all_trainings)
    out += ["## Mission makers", ""]
    out += _table(("Creator", "Missions"), review.all_mission_creators)
    out += ["## Trainers", ""]
    out += _table(("Trainer", "Sessions"), review.all_trainers)

    out += [
        "## Mission polls",
        "",
        f"- **Held:** {review.polls_total}",
        f"- **Completed:** {review.polls_completed}",
        f"- **Cancelled/failed:** {review.polls_failed}",
    ]
    if review.poll_frameworks:
        out.append(
            "- **Frameworks:** " + ", ".join(f"{name} ({n})" for name, n in review.poll_frameworks)
        )
    out.append("")

    if review.loa_count:
        out += [
            "## Leave of absence",
            "",
            f"- **Leaves filed:** {review.loa_count} by {review.loa_members} members",
            f"- **Average length:** {review.loa_avg_days:.1f} days",
        ]
        if review.loa_busiest_month:
            out.append(f"- **Busiest month:** {calendar.month_name[review.loa_busiest_month]}")
        out.append("")

    if review.previous:
        prev = review.previous
        out += [
            f"## Compared to {prev.year}",
            "",
            f"- **Missions played:** {_delta(review.missions_played, prev.missions_played)}",
            f"- **Missions cancelled:** {_delta(review.missions_cancelled, prev.missions_cancelled)}",
            f"- **Trainings played:** {_delta(review.trainings_played, prev.trainings_played)}",
            "",
        ]

    return "\n".join(out)
