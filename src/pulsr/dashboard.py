"""Данные для экрана: статус, карточки, графики, находки, события.

Только чтение истории и состояния, которые пишет фоновое наблюдение (Runner).
Используется и окном приложения, и веб-панелью; веб-сервер здесь не нужен.
"""

from __future__ import annotations

import logging

import psutil

from pulsr import metrics as m
from pulsr.findings import RED, YELLOW, Finding, title_for
from pulsr.history import History
from pulsr.rules_config import RulesConfig

log = logging.getLogger(__name__)

STALE_AFTER = 5 * 60  # последний замер старше — «нет свежих данных»
PERIODS = {"24h": (24 * 3600, 300), "7d": (7 * 24 * 3600, 3600)}  # окно, шаг точки


def _level(findings: list[dict], prefixes: tuple[str, ...]) -> str:
    """Худший цвет среди находок, чей rule_id начинается с одного из префиксов."""
    found = {f["severity"] for f in findings if f["rule_id"].startswith(prefixes)}
    return RED if RED in found else YELLOW if YELLOW in found else "ok"


def build_status(h: History, rules: RulesConfig, now: float, lang: str = "ru") -> dict:
    tick = h.latest_tick()
    state = h.get_state("findings")
    ctx = (h.get_state("context") or (0, {}))[1]
    findings: list[dict] = state[1] if state else []
    if tick is None:
        return {"status": "empty", "lang": lang, "cards": [], "updated": None}

    ts, values = tick
    age = now - ts
    levels = {f["severity"] for f in findings}
    if age > STALE_AFTER:
        status = "stale"
    else:
        status = RED if RED in levels else YELLOW if YELLOW in levels else "ok"

    cards: list[dict] = []
    board_ok = m.BOARD_TEMP in values and not board_temp_is_fake(h, now)
    temp_kind = "cpu" if m.CPU_TEMP in values else "board" if board_ok else None
    cards.append(
        {
            "id": "cpu",
            "level": _level(findings, ("cpu_temp", "throttling")),
            "load": values.get(m.CPU_LOAD),
            "temp": values.get(m.CPU_TEMP)
            if temp_kind == "cpu"
            else (values.get(m.BOARD_TEMP) if temp_kind == "board" else None),
            "temp_kind": temp_kind,
            "throttled": values.get(m.PASSIVE_LIMIT, 100) < 100,
        }
    )
    if m.RAM in values:
        cards.append(
            {
                "id": "ram",
                "level": _level(findings, ("ram",)),
                "percent": values[m.RAM],
                "swap": values.get(m.SWAP),
                "yellow": rules.get("ram", "yellow_percent"),
            }
        )
    system = ctx.get("system_drive", "C:")
    for name in sorted({k for k in values if k.startswith(m.DISK_PREFIX)}):
        parts = m.split(name)
        if not parts or parts[2] != "free_percent":
            continue
        mount = parts[1]
        cards.append(
            {
                "id": "disk",
                "mount": mount,
                "system": mount.lower() == system.lower(),
                "level": _level(findings, (f"disk_free:{mount}",)),
                "free_percent": values[name],
                "free_gb": values.get(m.disk(mount, "free_gb")),
                "yellow": rules.get("disk_free", "yellow_percent"),
            }
        )
    health = h.get_state("disk_health")
    if health and health[1]:
        cards.append(
            {
                "id": "disk_health",
                "level": _level(findings, ("disk_health", "disk_wear", "disk_temp", "disk_errors")),
                "disks": [
                    {"name": d["name"], "health": d["health"], "wear": d["wear_percent"]}
                    for d in health[1]
                ],
            }
        )
    gpu_names = ctx.get("gpu_names", {})
    slugs = {m.split(k)[1] for k in values if k.startswith(m.GPU_PREFIX) and m.split(k)}
    for slug in sorted(slugs):
        d_state = values.get(m.gpu(slug, "d_state"))
        cards.append(
            {
                "id": "gpu",
                "name": gpu_names.get(slug, slug),
                "level": _level(findings, (f"gpu_temp:{slug}",)),
                "load": values.get(m.gpu(slug, "load")),
                "temp": values.get(m.gpu(slug, "temp")),
                "asleep": d_state is not None and d_state >= 3,
            }
        )
    try:
        uptime_days = (now - psutil.boot_time()) / 86400
    except (psutil.Error, OSError):
        uptime_days = None
    cards.append(
        {
            "id": "uptime",
            "level": _level(findings, ("uptime",)),
            "days": uptime_days,
            "yellow": rules.get("uptime", "yellow_days"),
        }  # fmt: skip
    )
    return {
        "status": status,
        "lang": lang,
        "updated": ts,
        "age": age,
        "counts": {
            RED: sum(f["severity"] == RED for f in findings),
            YELLOW: sum(f["severity"] == YELLOW for f in findings),
        },  # fmt: skip
        "cards": cards,
    }


FAKE_TEMP_MIN_SAMPLES = 30


def board_temp_is_fake(h: History, now: float) -> bool:
    """У многих настольных плат «датчик» Windows — заглушка: всегда одно и то же число
    (часто 27,8 °C). Если за сутки значение ни разу не изменилось, ему нельзя верить."""
    temps = h.window(m.BOARD_TEMP, now - 86400)
    return len(temps) >= FAKE_TEMP_MIN_SAMPLES and max(temps) - min(temps) < 0.5


def build_series(h: History, rules: RulesConfig, period: str, now: float) -> dict:
    window, bucket = PERIODS[period]
    since = now - window
    ctx = (h.get_state("context") or (0, {}))[1]

    def line(metric: str, name: str = "") -> dict | None:
        points = h.series(metric, since, bucket)
        return {"name": name, "points": points} if points else None

    charts = []

    def chart(cid: str, unit: str, lines: list, zones: dict | None = None, **extra) -> None:
        lines = [x for x in lines if x]
        if lines:
            charts.append({"id": cid, "unit": unit, "lines": lines, "zones": zones, **extra})

    chart("cpu_load", "%", [line(m.CPU_LOAD)], {"max": 100})
    tjmax = ctx.get("tjmax")
    if h.metrics(m.CPU_TEMP, since):
        zones = None
        if tjmax:
            zones = {"yellow": tjmax - rules.get("cpu_temp", "idle_yellow_margin"),
                     "red": tjmax - rules.get("cpu_temp", "idle_red_margin"),
                     "limit": tjmax}  # fmt: skip
        chart("cpu_temp", "°C", [line(m.CPU_TEMP)], zones)
    elif not board_temp_is_fake(h, now):
        chart("board_temp", "°C", [line(m.BOARD_TEMP)])
    chart(
        "ram",
        "%",
        [line(m.RAM)],
        {
            "yellow": rules.get("ram", "yellow_percent"),
            "red": rules.get("ram", "red_percent"),
            "max": 100,
        },  # fmt: skip
    )
    disks = [
        line(name, m.split(name)[1])
        for name in h.metrics(m.DISK_PREFIX, since)
        if m.split(name) and m.split(name)[2] == "free_percent"
    ]
    chart(
        "disk_free",
        "%",
        disks,
        {
            "yellow": rules.get("disk_free", "yellow_percent"),
            "red": rules.get("disk_free", "red_percent"),
            "low_is_bad": True,
            "max": 100,
        },  # fmt: skip
    )
    gpu_names = ctx.get("gpu_names", {})
    gpus = [
        line(name, gpu_names.get(m.split(name)[1], m.split(name)[1]))
        for name in h.metrics(m.GPU_PREFIX, since)
        if m.split(name) and m.split(name)[2] == "load"
    ]
    chart("gpu_load", "%", gpus, {"max": 100})
    chart("battery", "%", [line(m.BATTERY)], {"max": 100})
    return {"period": period, "from": int(since), "to": int(now), "bucket": bucket,
            "charts": charts}  # fmt: skip


def local_findings(h: History, rules: RulesConfig, now: float, lang: str) -> list[dict]:
    """Посчитать находки здесь же, на нужном языке, из истории и сохранённого состояния.
    Нужно, когда фоновое наблюдение записало их на другом языке (человек сменил язык)."""
    from dataclasses import asdict

    from pulsr.events_text import from_json_dict
    from pulsr.findings import Context, evaluate
    from pulsr.sources.base import DiskHealth

    ctx_state = (h.get_state("context") or (0, {}))[1]
    health = (h.get_state("disk_health") or (0, None))[1]
    ev = (h.get_state("events") or (0, None))[1]
    events = from_json_dict(ev) if ev else None
    try:
        uptime = (now - psutil.boot_time()) / 86400
    except (psutil.Error, OSError):
        uptime = None
    ctx = Context(
        tjmax=ctx_state.get("tjmax"),
        tjmax_source=ctx_state.get("tjmax_source"),
        gpu_limits=ctx_state.get("gpu_limits", {}),
        gpu_names=ctx_state.get("gpu_names", {}),
        system_drive=ctx_state.get("system_drive", "C:"),
        form=ctx_state.get("form"),
        uptime_days=uptime,
        disk_health=[DiskHealth(**d) for d in health] if health else None,
        events=events,
        lang=lang,
        battery=ctx_state.get("battery"),
    )
    return [asdict(f) for f in evaluate(h, ctx, rules, now)]


def build_findings(
    h: History, now: float, rules: RulesConfig | None = None, lang: str | None = None
) -> dict:
    from pulsr.report import past_findings

    state = h.get_state("findings")
    current = state[1] if state else []
    ctx_lang = ((h.get_state("context") or (0, {}))[1]).get("lang", "ru")
    if state and rules is not None and lang and lang != ctx_lang:
        try:
            current = local_findings(h, rules, now, lang)
        except Exception:
            log.exception("Находки на другом языке не пересчитаны")
    as_findings = [Finding(**f) for f in current]
    past = [
        {
            "title": (title_for(p.rule_id, lang) if lang else None) or p.title,
            "severity": p.worst,
            "times": p.times,
            "last": p.last.timestamp(),
        }
        for p in past_findings(h, now, as_findings)
    ]
    return {"updated": state[0] if state else None, "current": current, "past": past}


def build_events(h: History) -> dict:
    from pulsr.events import CATEGORIES

    state = h.get_state("events")
    if not state:
        return {"updated": None, "categories": []}
    data = state[1]
    categories = []
    for cat in CATEGORIES:
        groups = [g for g in data.get("groups", []) if g["category"] == cat]
        categories.append(
            {
                "id": cat,
                "total": sum(g["count"] for g in groups),
                "groups": [
                    {k: g[k] for k in ("subject", "count", "last", "example")} for g in groups
                ],
            }
        )
    return {"updated": state[0], "error": data.get("error"), "categories": categories}
