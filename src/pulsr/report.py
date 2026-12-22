"""Markdown-отчёт для ИИ-помощника: железо, показания, сводки, проблемы, события, инструкция.

Весь готовый текст в конце проходит очистку от личных данных (sanitize.scrub).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from pulsr import __version__
from pulsr import metrics as m
from pulsr.events import CATEGORIES, EventsReport
from pulsr.events_text import times
from pulsr.findings import RED, SEVERITY_RU, YELLOW, Context, Finding, HistoryView, evaluate
from pulsr.machine_info import MachineInfo
from pulsr.sanitize import PrivateValues, scrub
from pulsr.snapshot import Snapshot
from pulsr.snapshot_table import rows as snapshot_rows

log = logging.getLogger(__name__)

PERIODS = (("за 24 часа", 24), ("за 7 дней", 24 * 7))
SAMPLE_SECONDS = 60
MAX_EVENT_GROUPS = 5
MAX_PAST_FINDINGS = 10


@dataclass
class SummaryRow:
    label: str
    unit: str
    low: float
    avg: float
    high: float
    n: int


@dataclass
class Period:
    label: str
    hours: int
    samples: int
    rows: list[SummaryRow]
    throttled_minutes: int


@dataclass
class PastFinding:
    rule_id: str
    title: str
    worst: str
    first: datetime
    last: datetime
    times: int


@dataclass
class ReportData:
    created: datetime
    machine: MachineInfo
    snapshot: Snapshot | None
    periods: list[Period]
    current: list[Finding]
    past: list[PastFinding]
    events: EventsReport | None
    tjmax: float | None = None
    tjmax_source: str | None = None
    form: str | None = None  # ноутбук или настольный — по наличию батареи
    language: str = "ru"
    private: PrivateValues = field(default_factory=PrivateValues)


# ---------- Сбор данных из истории ----------

BASE_METRICS = (
    (m.CPU_LOAD, "Загрузка процессора", "%"),
    (m.CPU_TEMP, "Температура процессора", "°C"),
    (m.BOARD_TEMP, "Температура в корпусе (примерно)", "°C"),
    (m.RAM, "Оперативная память занята", "%"),
    (m.SWAP, "Подкачка занята", "%"),
)
GPU_LABELS = {"load": ("Загрузка видеокарты", "%"), "temp": ("Температура видеокарты", "°C"),
              "vram_percent": ("Видеопамять занята", "%")}  # fmt: skip


def summarize(h, now: float, gpu_names: dict[str, str] | None = None) -> list[Period]:
    gpu_names = gpu_names or {}
    periods = []
    for label, hours in PERIODS:
        since = now - hours * 3600
        rows: list[SummaryRow] = []

        def add(metric: str, title: str, unit: str, since=since, rows=rows) -> None:
            s = h.stats(metric, since)
            if s:
                rows.append(SummaryRow(title, unit, s[0], s[1], s[2], s[3]))

        for metric, title, unit in BASE_METRICS:
            add(metric, title, unit)
        for metric in h.metrics(m.GPU_PREFIX, since):
            parts = m.split(metric)
            if parts and parts[2] in GPU_LABELS:
                title, unit = GPU_LABELS[parts[2]]
                add(metric, f"{title} ({gpu_names.get(parts[1], parts[1])})", unit)
        for metric in h.metrics(m.DISK_PREFIX, since):
            parts = m.split(metric)
            if parts and parts[2] == "free_percent":
                add(metric, f"Свободно на диске {parts[1]}", "%")
        cpu = h.stats(m.CPU_LOAD, since)
        periods.append(
            Period(
                label,
                hours,
                cpu[3] if cpu else 0,
                rows,
                h.minutes_below(m.PASSIVE_LIMIT, since, 100),
            )
        )
    return periods


def past_findings(h, now: float, current: list[Finding]) -> list[PastFinding]:
    """Что было за неделю и прошло.

    Считаем случаи, а не записи: пока находка не прошла, новая запись о ней (сменился цвет,
    программу запустили заново) — всё тот же случай. Событий Windows здесь нет: сколько
    их было и когда, точно знает журнал — он показан рядом, в разделе событий."""
    active = {f.rule_id for f in current}
    since = now - 7 * 86400
    found: dict[str, PastFinding] = {}
    going: set[str] = set()  # случаи, про которые ещё не записано «прошло»
    for ts, rule_id, severity, title, _evidence in h.findings_since(since):
        if rule_id in active or rule_id.startswith("events:"):
            continue
        when = datetime.fromtimestamp(ts)
        p = found.get(rule_id)
        if severity in (YELLOW, RED):
            if p is None:
                p = found[rule_id] = PastFinding(rule_id, title, severity, when, when, 0)
            p.times += rule_id not in going
            p.last = when
            p.worst = RED if RED in (severity, p.worst) else YELLOW
            going.add(rule_id)
        elif rule_id in going:
            p.last = when
            going.remove(rule_id)
        elif p is None and (start := h.finding_before(rule_id, since)):  # началось раньше недели
            begin, worst, title = start
            if worst in (YELLOW, RED):
                first = datetime.fromtimestamp(begin)
                found[rule_id] = PastFinding(rule_id, title, worst, first, when, 1)
    return sorted(found.values(), key=lambda p: (p.worst != RED, -p.last.timestamp()))


class OverlayHistory:
    """История плюс текущий снимок «сейчас»: чтобы правила работали и без фонового run."""

    def __init__(self, h, now_values: dict[str, float], now: float) -> None:
        self.h, self.now_values, self.now = h, now_values, now

    def window(self, metric: str, since_ts: float) -> list[float]:
        values = self.h.window(metric, since_ts)
        if metric in self.now_values:
            values = [*values, self.now_values[metric]]
        return values

    def minutes_below(self, metric: str, since_ts: float, threshold: float) -> int:
        minutes = self.h.minutes_below(metric, since_ts, threshold)
        return minutes + (self.now_values.get(metric, threshold) < threshold)  # и сейчас

    def latest(self, metric: str) -> float | None:
        if metric in self.now_values:
            return self.now_values[metric]
        return self.h.latest(metric)

    def metrics(self, prefix: str, since_ts: float) -> list[str]:
        names = set(self.h.metrics(prefix, since_ts))
        names |= {k for k in self.now_values if k.startswith(prefix)}
        return sorted(names)


def snapshot_metrics(snap: Snapshot | None) -> dict[str, float]:
    if snap is None:
        return {}
    values: dict[str, float] = {}
    if snap.cpu_total is not None:
        values[m.CPU_LOAD] = snap.cpu_total
    if snap.cpu_temp_c is not None:
        values[m.CPU_TEMP] = snap.cpu_temp_c
    if snap.memory:
        values[m.RAM] = snap.memory.ram_percent
        values[m.SWAP] = snap.memory.swap_percent
    for d in snap.disks or []:
        mount = d.mount.rstrip("\\")
        values[m.disk(mount, "free_percent")] = 100 - d.used_percent
        values[m.disk(mount, "free_gb")] = d.free_gb
    return values


def current_findings(h: HistoryView, ctx: Context, rules, snap, now: float) -> list[Finding]:
    return evaluate(OverlayHistory(h, snapshot_metrics(snap), now), ctx, rules, now)


# ---------- Markdown ----------


def _num(value: float, digits: int = 0) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _cell(text: object) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def md_table(headers: list[str], rows: list[list[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _machine_section(d: ReportData) -> str:
    mi = d.machine
    rows: list[list[object]] = []
    model = mi.model or ""
    if mi.manufacturer and not model.lower().startswith(mi.manufacturer.lower()):
        model = f"{mi.manufacturer} {model}".strip()  # «HP HP OmniBook» — без повтора
    if model:
        rows.append(["Модель", model])
    if d.form:
        kind = {"laptop": "ноутбук", "desktop": "настольный компьютер (без батареи)"}[d.form]
        rows.append(["Тип", kind])
    if mi.cpu:
        tj = f" (предел температуры {_num(d.tjmax)} °C — {d.tjmax_source})" if d.tjmax else ""
        rows.append(["Процессор", mi.cpu + tj])
    if mi.ram_gb:
        rows.append(["Оперативная память", f"{_num(mi.ram_gb, 1)} ГБ"])
    for gpu in mi.gpus:
        rows.append(["Видеокарта", gpu])
    for disk in mi.disks:
        parts = [p for p in (disk.media, disk.bus) if p and p != "Unspecified"]
        size = f"{_num(disk.size_gb)} ГБ" if disk.size_gb else ""
        rows.append(["Диск", ", ".join(x for x in (disk.name, size, *parts) if x)])
    if mi.os:
        rows.append(["Windows", f"{mi.os} ({mi.os_version})" if mi.os_version else mi.os])
    if d.snapshot and d.snapshot.uptime_seconds is not None:
        rows.append(["Без перезагрузки", f"{_num(d.snapshot.uptime_seconds / 86400, 1)} дн."])
    if not rows:
        return "Сведения о железе получить не удалось."
    return md_table(["Что", "Значение"], rows)


def _snapshot_section(snap: Snapshot | None) -> str:
    if snap is None:
        return "Снимок сделать не удалось."
    table = []
    for label, value, note in snapshot_rows(snap):
        if not value and not note:
            table.append([f"**{label.strip().capitalize()}**", "", ""])
        else:
            table.append([label.strip(), value, note])
    return md_table(["Показатель", "Значение", "Пояснение"], table)


def _periods_section(periods: list[Period]) -> str:
    if not any(p.samples for p in periods):
        return (
            "Истории замеров пока нет: она появится, если оставить работать "
            "`python -m pulsr run` (замер раз в минуту)."
        )
    parts = []
    for p in periods:
        expected = p.hours * 3600 // SAMPLE_SECONDS
        coverage = min(100, p.samples * 100 // expected) if expected else 0
        parts.append(f"### {p.label.capitalize()}")
        parts.append(
            f"Замеров: {p.samples} из {expected} возможных ({coverage} %). "
            + (
                "Данных мало — выводы о периоде неточные."
                if coverage < 50
                else "Данных достаточно."
            )
        )
        if p.rows:
            parts.append(
                md_table(
                    ["Показатель", "мин", "сред", "макс"],
                    [
                        [
                            r.label,
                            f"{_num(r.low)} {r.unit}",
                            f"{_num(r.avg)} {r.unit}",
                            f"{_num(r.high)} {r.unit}",
                        ]
                        for r in p.rows
                    ],
                )
            )
        parts.append(
            f"Минут, когда Windows снижала скорость из-за нагрева (троттлинг): "
            f"{p.throttled_minutes}."
        )
    return "\n\n".join(parts)


def _finding_md(f: Finding) -> str:
    lines = [f"- **[{SEVERITY_RU[f.severity]}] {f.title}**", f"  {f.explanation}"]
    if f.check_first:
        lines.append("  Что проверить: " + "; ".join(f.check_first) + ".")
    if f.evidence:
        lines.append(f"  Данные: {f.evidence}.")
    return "\n".join(lines)


def _findings_section(d: ReportData) -> str:
    parts = ["### Сейчас"]
    parts.append(
        "\n".join(_finding_md(f) for f in d.current) if d.current else "Проблем сейчас не найдено."
    )
    parts.append("### За 7 дней (были и прошли)")
    if d.past:
        lines = [
            f"- [{SEVERITY_RU[p.worst]}] {p.title}: {times(p.times)}, "
            f"последний раз {p.last:%d.%m %H:%M}"
            for p in d.past[:MAX_PAST_FINDINGS]
        ]
        if len(d.past) > MAX_PAST_FINDINGS:
            lines.append(f"- и ещё {len(d.past) - MAX_PAST_FINDINGS}")
        parts.append("\n".join(lines))
    else:
        parts.append("Нет (или фоновое наблюдение `run` не запускалось).")
    return "\n\n".join(parts)


def _events_section(report: EventsReport | None) -> str:
    if report is None or report.error:
        return "Журнал событий Windows прочитать не удалось."
    lines = []
    for cat, (title, explain) in CATEGORIES.items():
        groups = [g for g in report.groups if g.category == cat]
        total = sum(g.count for g in groups)
        lines.append(f"- **{title}**: {times(total) if total else 'не было'}")
        if groups:
            lines.append(f"  Что это: {explain}.")
        for g in groups[:MAX_EVENT_GROUPS]:
            lines.append(
                f"  - {g.subject}: {times(g.count)}, последний раз "
                f"{g.last.astimezone():%d.%m %H:%M}"
            )
            if g.example:
                lines.append(f"    Текст: «{g.example}»")
        if len(groups) > MAX_EVENT_GROUPS:
            lines.append(f"  - и ещё {len(groups) - MAX_EVENT_GROUPS}")
        dump = report.dumps.get(cat)
        if dump and dump.count:
            lines.append(f"  Файлов с подробностями сбоя (дампов): {dump.count}")
    return "\n".join(lines)


LANGUAGE_LINE = {
    "ru": "Отвечай по-русски.",
    "uk": "Відповідай українською мовою. (Отвечай по-украински.)",
    "en": "Answer in English. (Отвечай по-английски.)",
    "uz": "O‘zbek tilida (lotin yozuvida) javob ber. (Отвечай по-узбекски, латиницей.)",
    "es": "Responde en español. (Отвечай по-испански.)",
    "zh": "请用简体中文回答。(Отвечай по-китайски, упрощёнными иероглифами.)",
    "ko": "한국어로 답해 주세요. (Отвечай по-корейски.)",
    "ja": "日本語で答えてください。(Отвечай по-японски.)",
    "hi": "कृपया हिन्दी में उत्तर दें। (Отвечай на хинди.)",
}

AI_INSTRUCTION = """\
Ты — спокойный и внимательный компьютерный мастер. Тебе пишет человек, который не разбирается
в компьютерах; отчёт выше собрала программа Pulsr на его компьютере. Он сам вставил отчёт
в чат и ждёт понятного ответа. {language}

### Как читать отчёт
- Опирайся только на данные отчёта. Чего в нём нет — не выдумывай; если важного не хватает
  (мало замеров, нет температуры процессора, журнал не прочитан), скажи об этом прямо.
- Не пугай одиночными событиями. В журнале Windows почти всегда есть ошибки, и большинство
  безвредны. Важно то, что повторяется, совпадает по времени с проблемой или помечено
  «проблема» в разделе «Найденные проблемы».
- Учитывай тип компьютера: ноутбуки под нагрузкой греются сильнее настольных, это нормально,
  пока нет троттлинга (снижения скорости из-за нагрева) и аварийных выключений.
- Сравнивай «сейчас» со сводками за 24 часа и 7 дней: разовый всплеск — не то же самое, что
  постоянная проблема.
- Расставь проблемы по важности: сначала то, что грозит потерей файлов (диск), потом то, что
  грозит поломкой (перегрев, аппаратные ошибки), потом сбои и зависания, потом неудобства
  (медленно, мало места).

### Как отвечать
1. Первая строка — итог светофором: 🟢 всё в порядке / 🟡 есть что поправить / 🔴 нужно
   действовать сейчас, и одно предложение почему.
2. Говори простыми словами, короткими предложениями. Каждый технический термин объясняй
   сразу, в скобках. Без жаргона и без длинных списков «на всякий случай».
3. Для каждой проблемы: что случилось (1–2 предложения), чем это грозит, что делать —
   шаги от самых простых и безопасных к более сложным. В шагах пиши точный путь по меню
   Windows, как его видно на экране (например: Пуск → Параметры → Система → Память).
4. Шаги, где нужно открывать корпус, чистить от пыли внутри, менять детали или паять,
   отмечай словами «нужен сервисный центр» и не предлагай делать их самому.
5. Ничего, что может удалить данные, без предупреждения. Сброс или переустановка Windows,
   форматирование, удаление разделов, «chkdsk /f» или «/r» на сбоящем диске, очистка
   сторонними программами — только с явным предупреждением и советом сначала сделать копию
   важных файлов (фото, документы) на флешку или в облако. Если диск выглядит больным —
   копия важных файлов идёт первым шагом, раньше всего остального.
6. Не предлагай: правку реестра и BIOS, разгон, отключение антивируса или защиты Windows,
   «ускорители» и «чистильщики», программы с непроверенных сайтов, команды, смысл которых
   человек не поймёт.
7. Не проси личные данные. Метки вида <ПОЛЬЗОВАТЕЛЬ> или <ИМЯ_ПК> — это скрытые программой
   данные, они не нужны для ответа.
8. Если без уточнения не обойтись, задай не больше двух простых вопросов в конце ответа
   (например: «Компьютер выключается сам или зависает?»).
9. Закончи коротким планом: ✅ сегодня, 📅 на этой неделе, 🔧 когда идти в сервис (или
   «в сервис идти не нужно»). Весь ответ — не длиннее одного экрана телефона, если нет
   серьёзных проблем.
"""


def render(d: ReportData) -> str:
    language = LANGUAGE_LINE.get(d.language, LANGUAGE_LINE["ru"])
    sections = [
        "# Отчёт Pulsr о состоянии компьютера",
        "> Для ИИ-помощника: в самом конце отчёта — инструкция, как отвечать. Прочитай её "
        "перед ответом.",
        f"Создан {d.created:%d.%m.%Y %H:%M}, Pulsr {__version__}. "
        "Личные данные заменены метками вида <ПОЛЬЗОВАТЕЛЬ>, <ИМЯ_ПК>, <ПУТЬ>.",
        "## Компьютер",
        _machine_section(d),
        "## Текущие показания",
        _snapshot_section(d.snapshot),
        "## Сводки",
        _periods_section(d.periods),
        "## Найденные проблемы",
        _findings_section(d),
        "## Важные события Windows за 7 дней",
        _events_section(d.events),
        "## Инструкция для ИИ-помощника",
        AI_INSTRUCTION.format(language=language),
    ]
    text = "\n\n".join(sections).rstrip() + "\n"
    return scrub(text, PrivateValues.from_env().merged(d.private))


# ---------- Сбор всего вместе ----------


def collect_report_data(language: str = "ru") -> ReportData:
    import os

    from pulsr.events import collect_events
    from pulsr.history import History
    from pulsr.machine_info import read_machine
    from pulsr.rules_config import load_rules
    from pulsr.runner import cpu_name
    from pulsr.snapshot import collect
    from pulsr.sources.base import Unavailable
    from pulsr.sources.chassis import detect_form
    from pulsr.sources.lhm import HttpLhm

    now = time.time()
    machine, private = read_machine()
    snap = collect()
    events = collect_events(7)
    rules = load_rules()
    form = detect_form()

    tjmax, source = None, None
    try:
        tjmax = HttpLhm(timeout=0.3).read().tjmax_c
        source = "LibreHardwareMonitor" if tjmax else None
    except Unavailable:
        pass
    if tjmax is None:
        spec = rules.tjmax_for(machine.cpu or cpu_name())
        if spec:
            tjmax, source = spec.tjmax, spec.source

    gpu_names = {m.slug(g.name): g.name for g in (snap.gpus or [])}
    history = History()
    try:
        ctx = Context(
            tjmax=tjmax,
            tjmax_source=source,
            gpu_names=gpu_names,
            system_drive=os.environ.get("SystemDrive", "C:"),
            form=form,
            uptime_days=snap.uptime_seconds / 86400 if snap.uptime_seconds else None,
            disk_health=snap.disk_health,
            events=events,
        )
        current = current_findings(history, ctx, rules, snap, now)
        periods = summarize(history, now, gpu_names)
        past = past_findings(history, now, current)
    finally:
        history.close()

    return ReportData(
        created=datetime.fromtimestamp(now),
        machine=machine,
        snapshot=snap,
        periods=periods,
        current=current,
        past=past,
        events=events,
        tjmax=tjmax,
        tjmax_source=source,
        form=form,
        language=language,
        private=private,
    )
