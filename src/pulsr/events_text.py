"""Печать событий простым текстом на русском."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from pulsr.events import BSOD, CATEGORIES, GPU_TDR, EventGroup, EventsReport


def times(n: int) -> str:
    """1 раз, 2 раза, 5 раз, 11 раз, 22 раза."""
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} раза"
    return f"{n} раз"


def _local(dt: datetime) -> str:
    return dt.astimezone().strftime("%d.%m %H:%M")


def render(report: EventsReport) -> str:
    lines = [
        f"События Windows за {report.days} дн. (с {report.since.astimezone():%d.%m.%Y})",
    ]
    if report.error:
        lines += ["", f"Не получилось: {report.error}."]
        return "\n".join(lines)

    for cat, (title, explain) in CATEGORIES.items():
        groups = [g for g in report.groups if g.category == cat]
        total = sum(g.count for g in groups)
        lines.append("")
        lines.append(f"{title.upper()}: " + (times(total) if total else "не было"))
        if groups:
            lines.append(f"  Что это: {explain}.")
        for g in groups:
            when = f"последний раз {_local(g.last)}"
            if g.count > 1 and _local(g.first) != _local(g.last):
                when = f"с {_local(g.first)} по {_local(g.last)}"
            lines.append(f"  - {g.subject}: {times(g.count)}, {when}")
            if g.example:
                lines.append(f"    «{g.example}»")
        dump = report.dumps.get(cat)
        # Про дампы говорим, только если они есть или если сбои были, а дампы не посмотреть.
        if dump and cat in (BSOD, GPU_TDR):
            if dump.count:
                lines.append(f"  Файлов с подробностями сбоя (дампов): {dump.count}")
            if dump.note and groups:
                lines.append(f"  Файлы с подробностями сбоя: {dump.note}")
    return "\n".join(lines)


def to_json_dict(report: EventsReport) -> dict:
    data = asdict(report)
    data["since"] = report.since.isoformat()
    for g in data["groups"]:
        g["first"] = g["first"].isoformat()
        g["last"] = g["last"].isoformat()
    return data


def from_json_dict(data: dict) -> EventsReport:
    """Отчёт, сохранённый через to_json_dict (без сведений о дампах)."""
    groups = [
        EventGroup(
            g["category"],
            g["subject"],
            g["count"],
            datetime.fromisoformat(g["first"]),
            datetime.fromisoformat(g["last"]),
            g.get("sources", []),
            g.get("example", ""),
        )
        for g in data.get("groups", [])
    ]
    since = datetime.fromisoformat(data["since"])
    return EventsReport(data.get("days", 7), since, groups, {}, data.get("error"))
