"""Движок находок: смотрит историю и последние проверки, выдаёт находки с советами.

Только чтение: программа ничего не исправляет сама, а подсказывает, что проверить.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Protocol

from pulsr import metrics as m
from pulsr.events import (
    APP_CRASH,
    BSOD,
    DISK,
    GPU_TDR,
    SHUTDOWN_SUBJECTS,
    UNEXPECTED,
    WHEA,
    EventsReport,
)
from pulsr.i18n import LANGS, plural_form, translate_subject
from pulsr.i18n import load as load_texts
from pulsr.rules_config import RulesConfig
from pulsr.sources.base import DiskHealth

YELLOW = "yellow"
RED = "red"
SEVERITY_RU = {YELLOW: "ЖЁЛТЫЙ", RED: "КРАСНЫЙ"}


@dataclass
class Finding:
    rule_id: str  # уникален для объекта: «disk_free:C:»
    severity: str
    title: str
    explanation: str
    check_first: list[str]
    evidence: str = ""


@dataclass
class Context:
    """То, что известно помимо истории замеров."""

    tjmax: float | None = None
    tjmax_source: str | None = None
    gpu_limits: dict[str, float] = field(default_factory=dict)  # slug -> макс. рабочая, °C
    gpu_names: dict[str, str] = field(default_factory=dict)  # slug -> название
    system_drive: str = "C:"
    form: str | None = None  # "laptop", "desktop" или None — от этого зависят советы
    uptime_days: float | None = None
    disk_health: list[DiskHealth] | None = None
    events: EventsReport | None = None
    lang: str = "ru"  # язык текстов находок: "ru", "uk" или "en"
    # батарея ноутбука: {"design_mwh", "full_mwh", "cycles"}; None — нет батареи или не узнали
    battery: dict | None = None


class HistoryView(Protocol):
    def window(self, metric: str, since_ts: float) -> list[float]: ...
    def minutes_below(self, metric: str, since_ts: float, threshold: float) -> int: ...
    def latest(self, metric: str) -> float | None: ...
    def metrics(self, prefix: str, since_ts: float) -> list[str]: ...


def _n(value: float) -> str:
    return f"{value:.0f}"


# ---------- Тексты находок: из web/i18n/<язык>.json, раздел "rules" ----------


def _rules_texts(lang: str) -> dict:
    return load_texts(lang)["rules"]  # нет перевода — останется русский текст, а не пусто


class _T:
    """Тексты правил на языке ctx.lang: tx("ram", "title"), tx.steps("ram")."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.lang = ctx.lang if ctx.lang in LANGS else "ru"
        self.d = _rules_texts(self.lang)

    def __call__(self, rule: str, part: str = "", **kw) -> str:
        value = self.d[rule][part] if part else self.d[rule]
        return value.format(**kw) if kw else value

    def steps(self, rule: str, **kw) -> list[str]:
        return [s.format(**kw) if kw else s for s in self.d[rule].get("steps", [])]

    def period(self, days: int, cap: bool = True) -> str:
        return self.d["period_cap" if cap else "period"].format(days=self.days(days))

    def days(self, n: int) -> str:
        """«1 день», «3 дні», «7 днів» — с правильным окончанием."""
        forms = load_texts(self.lang)["plural"]["days"]
        return forms[plural_form(self.lang, n)].format(n=n)

    def subject(self, text: str) -> str:
        """Название события Windows на языке находок."""
        return translate_subject(text, self.lang)

    def times(self, n: int) -> str:
        """«1 раз», «3 рази», «5 times» — с правильным окончанием."""
        forms = load_texts(self.lang)["plural"]["times"]
        return forms[plural_form(self.lang, n)].format(n=n)

    def number(self, value: float, digits: int = 1) -> str:
        return f"{value:.{digits}f}".replace(".", self.d["decimal"])


def evaluate(h: HistoryView, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    found: list[Finding] = []
    for rule in (
        _cpu_temp,
        _throttling,
        _gpu_temp,
        _ram,
        _disk_free,
        _disk_health,
        _uptime,
        _battery,
        _events,
    ):
        found.extend(rule(h, ctx, cfg, now))
    return sorted(found, key=lambda f: (f.severity != RED, f.rule_id))


# Заголовок находки по её rule_id — для журнала «было и прошло» на текущем языке.
_TITLE_KEYS = {
    "cpu_temp_idle": ("cpu_temp_idle", None),
    "cpu_temp_load": ("cpu_temp_load", None),
    "throttling": ("throttling", None),
    "gpu_temp": ("gpu_temp", None),
    "ram": ("ram", None),
    "battery_worn": ("battery_worn", None),
    "disk_free": ("disk_free", "mount"),
    "disk_health": ("disk_health", "name"),
    "disk_wear": ("disk_wear", "name"),
    "disk_temp": ("disk_temp", "name"),
    "disk_errors": ("disk_errors", "name"),
    "uptime": ("uptime", None),
    "events:bsod": ("bsod", None),
    "events:unexpected": ("unexpected", None),
    "events:whea": ("whea", None),
    "events:gpu": ("gpu_tdr", None),
    "events:disk": ("disk_events", None),
    "events:app": ("app_crash", "app"),
}


def title_for(rule_id: str, lang: str) -> str | None:
    """«disk_free:C:» → «Мало места на диске C:» на нужном языке; None — правило неизвестно."""
    texts = _rules_texts(lang if lang in LANGS else "ru")
    for prefix, (key, param) in _TITLE_KEYS.items():
        if rule_id == prefix or rule_id.startswith(prefix + ":"):
            value = rule_id[len(prefix) + 1 :]
            title = texts[key]["title"]
            return title.format(**{param: value}) if param else title
    return None


# ---------- Советы по охлаждению и питанию ----------


def _form_key(ctx: Context) -> str:
    return ctx.form if ctx.form in ("laptop", "desktop") else "any"


def cooling_checks(ctx: Context) -> list[str]:
    """Советы по охлаждению: для ноутбука и системного блока они разные."""
    return list(_T(ctx).d["cooling"][_form_key(ctx)])


def power_checks(ctx: Context) -> list[str]:
    return list(_T(ctx).d["power"][_form_key(ctx)])


def _device(ctx: Context) -> str:
    d = _T(ctx).d["device"]
    return d["laptop"] if ctx.form == "laptop" else d["other"]


_RU = _rules_texts("ru")
LAPTOP_COOLING = _RU["cooling"]["laptop"]
DESKTOP_COOLING = _RU["cooling"]["desktop"]
ANY_COOLING = _RU["cooling"]["any"]


# ---------- Температура процессора ----------


def _cpu_temp(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    if ctx.tjmax is None:
        return []  # предел неизвестен — не гадаем, остаётся правило о троттлинге
    tx = _T(ctx)
    since = now - cfg.get("cpu_temp", "window_minutes") * 60
    temps = h.window(m.CPU_TEMP, since)
    loads = h.window(m.CPU_LOAD, now - cfg.get("idle", "window_minutes") * 60)
    if len(temps) < cfg.get("cpu_temp", "min_samples") or not loads:
        return []
    tj = ctx.tjmax
    idle = mean(loads) < cfg.get("idle", "cpu_load_below")
    evidence = tx(
        "cpu_temp_idle",
        "evidence",
        win=_n(cfg.get("cpu_temp", "window_minutes")),
        lo=_n(min(temps)),
        hi=_n(max(temps)),
        load=_n(mean(loads)),
        tj=_n(tj),
        source=ctx.tjmax_source or tx("spec"),
    )
    if idle:
        avg = mean(temps)
        severity = None
        if avg >= tj - cfg.get("cpu_temp", "idle_red_margin"):
            severity = RED
        elif avg >= tj - cfg.get("cpu_temp", "idle_yellow_margin"):
            severity = YELLOW
        if severity:
            return [
                Finding(
                    "cpu_temp_idle",
                    severity,
                    tx("cpu_temp_idle", "title"),
                    tx("cpu_temp_idle", "text", avg=_n(avg), load=_n(mean(loads)), tj=_n(tj)),
                    [*tx.steps("cpu_temp_idle"), *cooling_checks(ctx)],
                    evidence,
                )
            ]
        return []
    if min(temps) >= tj - cfg.get("cpu_temp", "load_yellow_margin"):
        return [
            Finding(
                "cpu_temp_load",
                YELLOW,
                tx("cpu_temp_load", "title"),
                tx("cpu_temp_load", "text", lo=_n(min(temps)), hi=_n(max(temps)), tj=_n(tj)),
                cooling_checks(ctx),
                evidence,
            )
        ]
    return []


def _throttling(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    window = cfg.get("throttling", "window_minutes")
    values = h.window(m.PASSIVE_LIMIT, now - window * 60)
    limited = [v for v in values if v < 100]
    # Минуты, а не замеры: после перезапуска или пробуждения замеры могут идти чаще.
    minutes = h.minutes_below(m.PASSIVE_LIMIT, now - window * 60, 100)
    if not limited:
        return []
    severity = RED if minutes >= cfg.get("throttling", "red_minutes") else None
    if severity is None and minutes >= cfg.get("throttling", "yellow_minutes"):
        severity = YELLOW
    if severity is None:
        return []
    tx = _T(ctx)
    low = _n(min(limited))
    return [
        Finding(
            "throttling",
            severity,
            tx("throttling", "title"),
            tx("throttling", "text", win=_n(window), times=tx.times(minutes), low=low),
            cooling_checks(ctx),
            tx("throttling", "evidence", low=low, n=len(limited), total=len(values)),
        )
    ]


# ---------- Видеокарта ----------


def _gpu_temp(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    found = []
    tx = _T(ctx)
    since = now - cfg.get("gpu_temp", "window_minutes") * 60
    for gpu_slug, limit in ctx.gpu_limits.items():
        temps = h.window(m.gpu(gpu_slug, "temp"), since)
        if len(temps) < cfg.get("gpu_temp", "min_samples"):
            continue
        low = min(temps)
        severity = None
        if low >= limit - cfg.get("gpu_temp", "red_margin"):
            severity = RED
        elif low >= limit - cfg.get("gpu_temp", "yellow_margin"):
            severity = YELLOW
        if severity is None:
            continue
        name = ctx.gpu_names.get(gpu_slug, tx("gpu"))
        nums = {"lo": _n(low), "hi": _n(max(temps)), "limit": _n(limit)}
        found.append(
            Finding(
                f"gpu_temp:{gpu_slug}",
                severity,
                tx("gpu_temp", "title"),
                tx("gpu_temp", "text", name=name, **nums),
                [*tx.steps("gpu_temp", device=_device(ctx)), *cooling_checks(ctx)],
                tx("gpu_temp", "evidence", **nums),
            )
        )
    return found


# ---------- Память и диски ----------


def _ram(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    window = cfg.get("ram", "window_minutes")
    values = h.window(m.RAM, now - window * 60)
    if len(values) < cfg.get("ram", "min_samples"):
        return []
    avg = mean(values)
    severity = RED if avg >= cfg.get("ram", "red_percent") else None
    if severity is None and avg >= cfg.get("ram", "yellow_percent"):
        severity = YELLOW
    if severity is None:
        return []
    tx = _T(ctx)
    return [
        Finding(
            "ram",
            severity,
            tx("ram", "title"),
            tx("ram", "text", win=_n(window), avg=_n(avg)),
            tx.steps("ram"),
            tx("ram", "evidence", win=_n(window), avg=_n(avg)),
        )
    ]


def _disk_free(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    found = []
    tx = _T(ctx)
    for metric in h.metrics(m.DISK_PREFIX, now - 3600):
        parts = m.split(metric)
        if not parts or parts[2] != "free_percent":
            continue
        mount = parts[1]
        percent = h.latest(metric)
        free_gb = h.latest(m.disk(mount, "free_gb"))
        if percent is None:
            continue
        is_system = mount.upper() == ctx.system_drive.upper()
        gb = free_gb if is_system else None

        def below(p_key: str, gb_key: str, percent=percent, gb=gb) -> bool:
            return percent < cfg.get("disk_free", p_key) or (
                gb is not None and gb < cfg.get("disk_free", gb_key)
            )

        severity = RED if below("red_percent", "red_gb") else None
        if severity is None and below("yellow_percent", "yellow_gb"):
            severity = YELLOW
        if severity is None:
            continue
        free_text = tx.number(free_gb) + " " + tx("gb") if free_gb is not None else ""
        found.append(
            Finding(
                f"disk_free:{mount}",
                severity,
                tx("disk_free", "title", mount=mount),
                tx("disk_free", "text", mount=mount, free=free_text, pct=_n(percent))
                + tx("disk_free", "system" if is_system else "other"),
                tx.steps("disk_free"),
                tx("disk_free", "evidence", pct=_n(percent))
                + (f", {free_text}" if free_text else ""),
            )
        )
    return found


HEALTH_SEVERITY = {"Warning": YELLOW, "Unhealthy": RED}
BACKUP = _RU["backup"]


def _disk_health(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    found = []
    tx = _T(ctx)
    backup = tx("backup")
    for d in ctx.disk_health or []:
        severity = HEALTH_SEVERITY.get(d.health or "")
        if severity:
            found.append(
                Finding(
                    f"disk_health:{d.name}",
                    severity,
                    tx("disk_health", "title", name=d.name),
                    tx("disk_health", "text"),
                    [backup, *tx.steps("disk_health")],
                    tx("disk_health", "evidence", health=d.health),
                )
            )
        if d.wear_percent is not None:
            severity = RED if d.wear_percent >= cfg.get("disk_health", "wear_red") else None
            if severity is None and d.wear_percent >= cfg.get("disk_health", "wear_yellow"):
                severity = YELLOW
            if severity:
                wear = _n(d.wear_percent)
                found.append(
                    Finding(
                        f"disk_wear:{d.name}",
                        severity,
                        tx("disk_wear", "title", name=d.name),
                        tx("disk_wear", "text", wear=wear),
                        [backup, *tx.steps("disk_wear")],
                        tx("disk_wear", "evidence", wear=wear),
                    )
                )
        if d.temperature_c and d.temperature_max_c:
            margin = cfg.get("disk_health", "temp_yellow_margin")
            if d.temperature_c >= d.temperature_max_c - margin:
                nums = {"temp": _n(d.temperature_c), "limit": _n(d.temperature_max_c)}
                found.append(
                    Finding(
                        f"disk_temp:{d.name}",
                        RED if d.temperature_c >= d.temperature_max_c else YELLOW,
                        tx("disk_temp", "title", name=d.name),
                        tx("disk_temp", "text", **nums),
                        cooling_checks(ctx),
                        tx("disk_temp", "evidence", **nums),
                    )
                )
        if d.read_errors:
            found.append(
                Finding(
                    f"disk_errors:{d.name}",
                    YELLOW,
                    tx("disk_errors", "title", name=d.name),
                    tx("disk_errors", "text", n=d.read_errors),
                    [backup, *tx.steps("disk_errors")],
                    tx("disk_errors", "evidence", n=d.read_errors),
                )
            )
    return found


def _uptime(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    days = ctx.uptime_days
    if days is None or days < cfg.get("uptime", "yellow_days"):
        return []
    tx = _T(ctx)
    return [
        Finding(
            "uptime",
            YELLOW,
            tx("uptime", "title"),
            tx("uptime", "text", days=tx.days(int(days))),
            tx.steps("uptime"),
            tx("uptime", "evidence", days=tx.days(int(days))),
        )
    ]


def _battery(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    b = ctx.battery or {}
    design, full = b.get("design_mwh"), b.get("full_mwh")
    if not design or not full:
        return []
    health = min(100.0, full / design * 100)
    if health >= cfg.get("battery", "health_yellow"):
        return []
    tx = _T(ctx)
    cycles = b.get("cycles")
    evidence = dict(full=full, design=design, cycles="—" if cycles is None else cycles)
    return [
        Finding(
            "battery_worn",
            YELLOW,
            tx("battery_worn", "title"),
            tx("battery_worn", "text", health=_n(health)),
            tx.steps("battery_worn"),
            tx("battery_worn", "evidence", **evidence),
        )
    ]


# ---------- События ----------


_CAUSE_BY_SUBJECT = {subject: cause for cause, subject in SHUTDOWN_SUBJECTS.items()}


def _shutdown_details(groups: list, ctx: Context, tx: _T) -> tuple[str, list[str]]:
    """Причины неожиданных выключений простыми словами и шаги под главную из них.
    Главная — самая частая; причина «неизвестна» (была только запись 6008) — последняя."""
    counts: dict[str, int] = {}
    for g in groups:
        cause = _CAUSE_BY_SUBJECT.get(g.subject, "unknown")
        counts[cause] = counts.get(cause, 0) + g.count
    known = sorted((c for c in counts if c != "unknown"), key=lambda c: -counts[c])
    u = tx.d["unexpected"]
    text = ""
    if known:
        items = [f"{tx.subject(SHUTDOWN_SUBJECTS[c])} — {tx.times(counts[c])}" for c in known]
        text = " " + u["causes"].format(list="; ".join(items)) + " " + u["why"][known[0]]
    main = known[0] if known else "unknown"
    if main == "power_loss":
        steps = power_checks(ctx)
        if ctx.form != "laptop":
            steps.append(u["cause_steps"]["power_loss_desktop"])
        steps += cooling_checks(ctx)[:1]
    elif main == "overheat":
        steps = cooling_checks(ctx)
    elif isinstance(u["cause_steps"].get(main), list):
        steps = list(u["cause_steps"][main])
    else:
        steps = [*power_checks(ctx), *cooling_checks(ctx)[:1]]
    return text, steps


def _events(h, ctx: Context, cfg: RulesConfig, now: float) -> list[Finding]:
    report = ctx.events
    if report is None or report.error:
        return []
    tx = _T(ctx)
    by_cat: dict[str, list] = {}
    for g in report.groups:
        by_cat.setdefault(g.category, []).append(g)

    def total(cat: str) -> int:
        return sum(g.count for g in by_cat.get(cat, []))

    found = []
    period = tx.period(report.days)
    if n := total(BSOD):
        codes = ", ".join(tx.subject(g.subject) for g in by_cat[BSOD])
        found.append(
            Finding(
                "events:bsod",
                RED,
                tx("bsod", "title"),
                tx("bsod", "text", period=period, times=tx.times(n)),
                tx.steps("bsod"),
                codes,
            )
        )
    # Выключения из-за синего экрана не считаем второй раз: о них уже сказала находка выше.
    blue = SHUTDOWN_SUBJECTS["bluescreen"]
    shutdowns = [g for g in by_cat.get(UNEXPECTED, []) if g.subject != blue]
    if n := sum(g.count for g in shutdowns):
        text, steps = _shutdown_details(shutdowns, ctx, tx)
        found.append(
            Finding(
                "events:unexpected",
                RED if n >= cfg.get("events", "unexpected_red") else YELLOW,
                tx("unexpected", "title"),
                tx("unexpected", "text", period=period, times=tx.times(n)) + text,
                steps,
                tx("unexpected", "evidence", n=n),
            )
        )
    whea = by_cat.get(WHEA, [])
    fatal = sum(g.count for g in whea if g.subject.startswith("неустранимая"))
    corrected = sum(g.count for g in whea if g.subject.startswith("исправленная"))
    per_day = corrected / max(report.days, 1)
    if fatal or per_day >= cfg.get("events", "whea_corrected_yellow_per_day"):
        found.append(
            Finding(
                "events:whea",
                RED if fatal else YELLOW,
                tx("whea", "title"),
                tx("whea", "text") + tx("whea", "fatal" if fatal else "corrected"),
                tx.steps("whea"),
                tx("whea", "evidence", fatal=fatal, corrected=corrected),
            )
        )
    if n := total(GPU_TDR):
        maker = tx("gpu_tdr", "maker_laptop" if ctx.form == "laptop" else "maker_other")
        found.append(
            Finding(
                "events:gpu",
                RED if n >= cfg.get("events", "tdr_red") else YELLOW,
                tx("gpu_tdr", "title"),
                tx("gpu_tdr", "text", period=period, times=tx.times(n)),
                [*tx.steps("gpu_tdr", maker=maker), *cooling_checks(ctx)[:1]],
                tx("gpu_tdr", "evidence", n=n),
            )
        )
    disk_groups = by_cat.get(DISK, [])
    if disk_groups:
        serious = any("файловая система" in g.subject or "chkdsk" in g.subject for g in disk_groups)
        found.append(
            Finding(
                "events:disk",
                RED if serious else YELLOW,
                tx("disk_events", "title"),
                tx("disk_events", "text") + tx("disk_events", "serious" if serious else "plain"),
                [tx("backup"), *tx.steps("disk_events")],
                "; ".join(f"{tx.subject(g.subject)}: {g.count}" for g in disk_groups),
            )
        )
    for g in by_cat.get(APP_CRASH, []):
        if g.count >= cfg.get("events", "app_crash_yellow"):
            app = g.subject.split(" — ")[0]
            found.append(
                Finding(
                    f"events:app:{app}",
                    YELLOW,
                    tx("app_crash", "title", app=app),
                    tx("app_crash", "text", period=period, times=tx.times(g.count)),
                    tx.steps("app_crash"),
                    f"{tx.subject(g.subject)}: {g.count}",
                )
            )
    return found
