"""Важные события из журналов Windows за последние дни.

Читаем через Get-WinEvent (PowerShell) одним запросом: только нужные источники и коды.
Категорию определяем по источнику и коду события, а не по тексту — текст зависит от языка Windows.
"""

from __future__ import annotations

import logging
import os
import re
import struct
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pulsr.powershell import PowerShellError, run_json
from pulsr.sanitize import clean

log = logging.getLogger(__name__)

# ---------- Категории ----------

UNEXPECTED = "unexpected_shutdown"
BSOD = "bsod"
WHEA = "whea"
GPU_TDR = "gpu_tdr"
DISK = "disk"
APP_CRASH = "app_crash"

CATEGORIES: dict[str, tuple[str, str]] = {
    UNEXPECTED: (
        "Неожиданные выключения и перезагрузки",
        "компьютер выключился или перезагрузился сам: пропало питание, он завис, "
        "перегрелся или случился синий экран",
    ),
    BSOD: (
        "Синие экраны",
        "Windows аварийно остановилась из-за серьёзной ошибки (обычно драйвер или "
        "оборудование) и перезагрузилась",
    ),
    WHEA: (
        "Аппаратные ошибки",
        "процессор, память или их соединения сообщили об ошибке железа. «Исправленная» — "
        "железо справилось само, но если их много, это ранний признак поломки",
    ),
    GPU_TDR: (
        "Сбои видеокарты",
        "видеокарта перестала отвечать, и Windows перезапустила её драйвер: экран мигнул "
        "или погас на пару секунд",
    ),
    DISK: (
        "Ошибки диска и файловой системы",
        "диск не смог прочитать или записать данные, либо повреждена структура файлов. "
        "Стоит сделать копию важных файлов",
    ),
    APP_CRASH: (
        "Сбои программ",
        "программа неожиданно закрылась или зависла, и Windows её закрыла",
    ),
}

# В этих категориях одно происшествие оставляет несколько записей (например, 41 и 6008
# при одной аварийной перезагрузке). Записи ближе этого интервала считаем одним случаем.
MERGE_CATEGORIES = {UNEXPECTED, BSOD, GPU_TDR}
MERGE_WINDOW = timedelta(minutes=5)

KERNEL_POWER = "Microsoft-Windows-Kernel-Power"
KERNEL_BOOT = "Microsoft-Windows-Kernel-Boot"
USER32 = "User32"
WER_SYSTEM = "Microsoft-Windows-WER-SystemErrorReporting"
WHEA_LOGGER = "Microsoft-Windows-WHEA-Logger"
WER_APP = "Windows Error Reporting"

WHEA_FATAL = {1: "оборудование", 18: "процессор", 20: "процессор (AMD)", 46: "память"}
WHEA_CORRECTED = {17: "шина PCI Express", 19: "процессор", 47: "память"}
DISK_EVENTS = {
    7: "сбойный участок на диске",
    11: "ошибка контроллера диска",
    51: "ошибка чтения или записи данных на диск",
    153: "диск ответил не сразу, операцию пришлось повторить",
}
TDR_CODES = {"141", "117"}  # VIDEO_ENGINE_TIMEOUT_DETECTED, VIDEO_TDR_TIMEOUT_DETECTED
_STORAGE_DRIVER = re.compile(r"(?i)^(stor|iastor|nvme|secnvme|amd_?sata|amdsata)")
_HEX = re.compile(r"0x[0-9a-fA-F]+")
_HARDDISK = re.compile(r"(?i)\\Device\\Harddisk(\d+)")

UNEXPECTED_SUBJECT = "компьютер выключился неправильно"

# Почему компьютер выключился сам — по данным события 41 (Kernel-Power), которое Windows
# пишет при следующем включении. Строки — ключи для перевода (event_subjects в i18n).
SHUTDOWN_SUBJECTS = {
    "bluescreen": "выключился из-за синего экрана",
    "hardware": "выключился, после включения найдены ошибки железа",
    "power_button": "завис, и его выключили кнопкой питания",
    "sleep": "сбой при переходе в сон или выходе из него",
    "power_loss": "питание пропало внезапно",
    "overheat": "выключился из-за перегрева",
}
ORDERED = "ordered"  # не сбой: компьютер выключали по команде, а Windows записала это как сбой
OVERHEAT_EVENTS = (86, 88)  # Kernel-Power: выключение и гибернация из-за критического нагрева

# Служебные записи: сами по себе не проблема, но по ним видно, что было перед «сбоем».
# Читаем их за больший срок: выключить компьютер могли задолго до следующего включения.
HELPER_EXTRA_DAYS = 30
POWER_DOWN = 6  # состояние питания «выключение» (4 — сон, 5 — гибернация)
# 6008 знает, когда компьютер ещё работал. Если это заметно позже команды «выключить»,
# выключение отменили. Запас — на установку обновлений при выключении.
SHUTDOWN_TAKES = timedelta(minutes=30)
TDR_SUBJECT = "видеокарта перестала отвечать, драйвер перезапущен"


# ---------- Чтение ----------


def build_query(days: int) -> str:
    def within(days: int) -> str:
        return f"TimeCreated[timediff(@SystemTime) &lt;= {days * 86_400_000}]"

    time = within(days)

    def ids(*numbers: int) -> str:
        return "(" + " or ".join(f"EventID={n}" for n in numbers) + ")"

    def prov(name: str, cond: str) -> str:
        return f"(Provider[@Name='{name}'] and {cond})"

    system = " or ".join(
        [
            prov(KERNEL_POWER, ids(41, *OVERHEAT_EVENTS)),
            prov("EventLog", "EventID=6008"),
            prov(WER_SYSTEM, "EventID=1001"),
            prov(WHEA_LOGGER, ids(*WHEA_FATAL, *WHEA_CORRECTED)),
            prov("Display", "EventID=4101"),
            prov("disk", ids(*DISK_EVENTS)),
            "EventID=129",  # источник зависит от драйвера контроллера, фильтруем в Python
            prov("Ntfs", "EventID=55"),
            # 98 пишется при каждом подключении тома; проблема — только ошибка/предупреждение
            prov("Microsoft-Windows-Ntfs", "EventID=98 and (Level=1 or Level=2 or Level=3)"),
        ]
    )
    app_sys = " or ".join(
        [
            prov("Application Error", "EventID=1000"),
            prov("Application Hang", "EventID=1002"),
            prov(WER_APP, "EventID=1001"),
        ]
    )
    helpers = " or ".join(
        [
            prov(USER32, "EventID=1074"),  # «Завершение работы» или «Перезагрузка»
            prov(KERNEL_POWER, ids(42, 107, 109)),  # засыпает, проснулся, выключается
            prov(KERNEL_BOOT, "EventID=27"),  # включился
        ]
    )
    not_live_kernel = "EventData[Data[@Name='EventName']!='LiveKernelEvent']"
    return (
        "<QueryList><Query Id='0'>"
        f"<Select Path='System'>*[System[{time} and ({system})]]</Select>"
        f"<Select Path='System'>*[System[{within(days + HELPER_EXTRA_DAYS)} and ({helpers})]]"
        "</Select>"
        f"<Select Path='Application'>*[System[{time} and ({app_sys})]]</Select>"
        # Из отчётов WER нужны только LiveKernelEvent (сбои видеокарты), остальное — шум.
        f"<Suppress Path='Application'>*[System[Provider[@Name='{WER_APP}']] "
        f"and {not_live_kernel}]</Suppress>"
        "</Query></QueryList>"
    )


EVENTS_SCRIPT = r"""
$xml = @'
{query}
'@
try { $ev = @(Get-WinEvent -FilterXml $xml -MaxEvents 5000 -ErrorAction Stop) }
catch {
  if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { $ev = @() } else { throw }
}
$out = foreach ($e in $ev) {
  # У служебных записей важно только время. В 1074 к тому же имя человека и компьютера.
  $helper = $e.ProviderName -eq 'User32' -or
    ($e.Id -in 27, 42, 107, 109 -and $e.ProviderName -like 'Microsoft-Windows-Kernel-*')
  $data = [ordered]@{}; $i = 0
  if (-not $helper -or $e.Id -eq 42) {
    try {
      $x = ([xml]$e.ToXml()).Event.EventData
      foreach ($d in $x.Data) {
        if ($d -is [string]) { $data["$i"] = $d }
        elseif ($d.Name) { $data[$d.Name] = "$($d.'#text')" }
        else { $data["$i"] = "$($d.'#text')" }
        $i++
      }
      if ($e.Id -eq 6008) { $data['Binary'] = "$($x.Binary)" }
    } catch {}
  }
  $msg = $null; if (-not $helper) { try { $msg = $e.Message } catch {} }
  [pscustomobject]@{
    Log = $e.LogName; Provider = $e.ProviderName; Id = $e.Id; Level = [int]$e.Level
    Time = $e.TimeCreated.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    Message = $msg; Data = $data
  }
}
ConvertTo-Json -InputObject @($out) -Depth 4 -Compress
"""


@dataclass
class RawEvent:
    log: str
    provider: str
    event_id: int
    level: int
    time: datetime
    message: str
    data: dict[str, str] = field(default_factory=dict)
    died: datetime | None = None  # для выключений: когда компьютер ещё работал (из 6008)


def _last_alive(data: dict[str, str]) -> datetime | None:
    """Когда компьютер ещё работал — из двоичных данных 6008: там подряд местное время
    и UTC (SYSTEMTIME). В тексте события время тоже есть, но записано на языке Windows."""
    try:
        raw = bytes.fromhex(data.get("Binary", ""))
        year, month, _weekday, day, *clock, _ms = struct.unpack("<8H", raw[16:32])
        return datetime(year, month, day, *clock, tzinfo=UTC)
    except (ValueError, struct.error):
        return None


def parse_raw(items: object) -> list[RawEvent]:
    events = []
    for item in items if isinstance(items, list) else []:
        try:
            data = item.get("Data") or {}
            ev = RawEvent(
                log=str(item.get("Log") or ""),
                provider=str(item.get("Provider") or ""),
                event_id=int(item["Id"]),
                level=int(item.get("Level") or 0),
                time=datetime.strptime(item["Time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC),
                message=str(item.get("Message") or ""),
                data={str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {},
            )
            if _is_6008(ev):
                ev.died = _last_alive(ev.data)
            events.append(ev)
        except (KeyError, TypeError, ValueError):
            log.warning("Пропущено событие в непонятном формате: %r", str(item)[:200])
    return events


def read_events(days: int) -> list[RawEvent]:
    script = EVENTS_SCRIPT.replace("{query}", build_query(days))
    return parse_raw(run_json(script, timeout=120))


# ---------- Классификация ----------


@dataclass(frozen=True)
class Finding:
    category: str
    subject: str


def bugcheck_subject(code: int) -> str:
    return f"синий экран, код ошибки 0x{code:X}"


def _first_hex(ev: RawEvent) -> int | None:
    for text in [*ev.data.values(), ev.message]:
        m = _HEX.search(text or "")
        if m:
            return int(m.group(0), 16)
    return None


def _disk_suffix(ev: RawEvent) -> str:
    for text in [ev.message, *ev.data.values()]:
        m = _HARDDISK.search(text or "")
        if m:
            return f" (диск {m.group(1)})"
    return ""


def _num(data: dict[str, str], key: str) -> int:
    """Число из поля события: «0», «16», «0x0» → int; пусто или мусор → 0."""
    text = (data.get(key) or "").strip().lower()
    try:
        return int(text, 16) if text.startswith("0x") else int(text or 0)
    except ValueError:
        return 0


def _flag(data: dict[str, str], key: str) -> bool:
    """Логическое поле события: «true»/«false» (или 1/0)."""
    return (data.get(key) or "").strip().lower() in ("true", "1")


def _proven_failure(data: dict[str, str]) -> str | None:
    """Сбой, который Windows видела своими глазами: его не спутать с обычным выключением."""
    # Порядок важен: поля не исключают друг друга. Ошибки железа при включении объясняют
    # выключение лучше, чем нажатие кнопки, которой человек «лечил» зависание.
    if _num(data, "BugcheckCode"):
        return "bluescreen"
    if _num(data, "WHEABootErrorCount"):
        return "hardware"
    if _flag(data, "LongPowerButtonPressDetected"):
        return "power_button"
    return None


def shutdown_cause(data: dict[str, str]) -> str:
    """Почему компьютер выключился сам: ключ из SHUTDOWN_SUBJECTS или ORDERED — не сам.

    data — поля события 41 (Kernel-Power), все значения строками, например
    {"BugcheckCode": "0", "SleepInProgress": "6", "PowerButtonTimestamp": "0",
     "LongPowerButtonPressDetected": "false", "WHEABootErrorCount": "0"}.
    Поля бывают пустыми (старые Windows пишут не все) — _num и _flag это учитывают.
    """
    if proven := _proven_failure(data):
        return proven
    # SleepInProgress — в какое состояние питания компьютер в этот момент переходил
    state = _num(data, "SleepInProgress")
    if state == POWER_DOWN:
        return ORDERED  # выключался по команде; при «Быстром запуске» такое бывает и без сбоя
    if _num(data, "PowerButtonTimestamp"):
        return "power_button"
    if state or _flag(data, "ConnectedStandbyInProgress"):
        return "sleep"
    return "power_loss"  # Windows не успела записать ничего — питание пропало мгновенно


def classify(ev: RawEvent) -> list[Finding]:
    p, i = ev.provider, ev.event_id
    if p == KERNEL_POWER and i == 41:
        cause = shutdown_cause(ev.data)
        if cause == ORDERED:
            return []
        found = [Finding(UNEXPECTED, SHUTDOWN_SUBJECTS.get(cause, UNEXPECTED_SUBJECT))]
        code = _num(ev.data, "BugcheckCode")  # в событии 41 код записан в десятичном виде
        if code:
            found.append(Finding(BSOD, bugcheck_subject(code)))
        return found
    if _is_overheat(ev):
        return [Finding(UNEXPECTED, SHUTDOWN_SUBJECTS["overheat"])]
    if _is_6008(ev):
        return [Finding(UNEXPECTED, UNEXPECTED_SUBJECT)]
    if p == WER_SYSTEM and i == 1001:
        code = _first_hex(ev)
        return [Finding(BSOD, bugcheck_subject(code) if code else "синий экран")]
    if p == WHEA_LOGGER and i in WHEA_FATAL:
        return [Finding(WHEA, f"неустранимая ошибка: {WHEA_FATAL[i]}")]
    if p == WHEA_LOGGER and i in WHEA_CORRECTED:
        return [Finding(WHEA, f"исправленная ошибка: {WHEA_CORRECTED[i]}")]
    if p == "Display" and i == 4101:
        return [Finding(GPU_TDR, TDR_SUBJECT)]
    if p == WER_APP and i == 1001:
        if (
            ev.data.get("EventName") == "LiveKernelEvent"
            and ev.data.get("P1", "").lower() in TDR_CODES
        ):
            return [Finding(GPU_TDR, TDR_SUBJECT)]
        return []
    if p == "disk" and i in DISK_EVENTS:
        return [Finding(DISK, DISK_EVENTS[i] + _disk_suffix(ev))]
    if i == 129 and _STORAGE_DRIVER.match(p):
        return [Finding(DISK, "контроллер диска сброшен из-за зависания")]
    if p == "Ntfs" and i == 55:
        return [Finding(DISK, "повреждена файловая система")]
    if p == "Microsoft-Windows-Ntfs" and i == 98 and ev.level in (1, 2, 3):
        return [Finding(DISK, "том нужно проверить на ошибки (chkdsk)")]
    if p == "Application Error" and i == 1000:
        app = clean(ev.data.get("AppName") or ev.data.get("0") or "программа", max_len=60)
        return [Finding(APP_CRASH, f"{app} — закрылась с ошибкой")]
    if p == "Application Hang" and i == 1002:
        app = clean(ev.data.get("AppName") or ev.data.get("0") or "программа", max_len=60)
        return [Finding(APP_CRASH, f"{app} — зависла и была закрыта")]
    return []


# ---------- Группировка ----------


@dataclass
class EventGroup:
    category: str
    subject: str
    count: int
    first: datetime
    last: datetime
    sources: list[str]
    example: str


def _is_41(ev: RawEvent) -> bool:
    return ev.provider == KERNEL_POWER and ev.event_id == 41


def _is_6008(ev: RawEvent) -> bool:
    return ev.provider == "EventLog" and ev.event_id == 6008


def _is_crash(ev: RawEvent) -> bool:
    return _is_41(ev) or _is_6008(ev)


def _is_overheat(ev: RawEvent) -> bool:
    return ev.provider == KERNEL_POWER and ev.event_id in OVERHEAT_EVENTS


def _is_command(ev: RawEvent) -> bool:
    """Компьютеру велели выключиться или перезагрузиться (человек, обновление, программа)."""
    if ev.provider == USER32:
        return ev.event_id == 1074
    if ev.provider != KERNEL_POWER:
        return False
    # При «Быстром запуске» выключение — это засыпание с целью «выключить».
    going_down = ev.event_id == 42 and _num(ev.data, "TargetState") == POWER_DOWN
    return going_down or ev.event_id == 109


def merge_6008(events: list[RawEvent]) -> list[RawEvent]:
    """Одно выключение оставляет 41 (с причиной) и 6008 (без причины, зато со временем, когда
    компьютер ещё работал). Складываем их в одну запись: иначе одно выключение посчиталось бы
    дважды под разными названиями."""
    crashes = [ev for ev in events if _is_41(ev)]
    died: dict[int, datetime | None] = {}  # id записи 41 -> время из её 6008
    kept = []
    for ev in events:
        if _is_6008(ev):
            near = [c for c in crashes if abs(ev.time - c.time) <= MERGE_WINDOW]
            if near:
                died[id(min(near, key=lambda c: abs(ev.time - c.time)))] = ev.died
                continue
        kept.append(ev)
    return [replace(ev, died=died[id(ev)]) if id(ev) in died else ev for ev in kept]


def was_explained(crash: RawEvent, events: list[RawEvent]) -> bool:
    """Перед записью о «сбое» (41 или 6008) компьютер выключили по команде — или он выключился
    от перегрева, о чём есть своя запись. Тогда это не новое происшествие.

    Windows пишет о «сбое» при следующем включении. Значит, между выключением и записью должно
    быть ровно одно включение. Больше — компьютер успел поработать, и сбой настоящий."""
    if _is_41(crash) and _proven_failure(crash.data):
        return False
    downs = [e.time for e in events if e.time < crash.time and (_is_command(e) or _is_overheat(e))]
    if not downs:
        return False
    down = max(downs)
    if crash.died and crash.died > down + SHUTDOWN_TAKES:
        return False  # выключение отменили: компьютер ещё долго работал
    after = [e for e in events if down < e.time <= crash.time]
    starts = sum(e.provider == KERNEL_BOOT and e.event_id == 27 for e in after)
    power = [e for e in after if e.provider == KERNEL_POWER]
    woke = any(e.event_id == 107 for e in power)
    # 42 сразу после команды — это само выключение, а позже — человек отправил спать
    slept = any(e.event_id == 42 and e.time > down + MERGE_WINDOW for e in power)
    return starts == 1 and not woke and not slept


def _when(ev: RawEvent, category: str) -> datetime:
    """Когда это случилось. О выключении Windows пишет при следующем включении — иногда через
    сутки, а человеку важно, когда компьютер погас. Неправдоподобному времени (сбились часы
    компьютера) не верим."""
    if category == UNEXPECTED and ev.died:
        if timedelta(0) <= ev.time - ev.died <= timedelta(days=HELPER_EXTRA_DAYS):
            return ev.died
    return ev.time


def group_events(events: list[RawEvent]) -> list[EventGroup]:
    events = merge_6008(events)
    kept = [ev for ev in events if not (_is_crash(ev) and was_explained(ev, events))]
    groups: dict[Finding, EventGroup] = {}
    recorded: dict[Finding, datetime] = {}  # когда сделана последняя запись группы
    for ev in sorted(kept, key=lambda e: e.time):
        for f in classify(ev):
            when = _when(ev, f.category)
            g = groups.get(f)
            source = f"{ev.provider} {ev.event_id}"
            if g is None:
                groups[f] = EventGroup(f.category, f.subject, 1, when, when, [source], "")
                g = groups[f]
            else:
                pause = ev.time - recorded[f]
                if not (f.category in MERGE_CATEGORIES and pause <= MERGE_WINDOW):
                    g.count += 1
                g.last = max(g.last, when)
                if source not in g.sources:
                    g.sources.append(source)
            recorded[f] = ev.time
            if ev.message:
                g.example = clean(ev.message)
    order = list(CATEGORIES)
    return sorted(groups.values(), key=lambda g: (order.index(g.category), -g.count, g.subject))


# ---------- Файлы дампов ----------


@dataclass
class DumpInfo:
    count: int | None
    note: str | None = None


def count_dumps(paths: list[Path], since: datetime) -> DumpInfo:
    """Сколько файлов .dmp изменено после since. Папки без доступа — пометка, не ошибка."""
    count = 0
    denied = False
    ts = since.timestamp()
    for path in paths:
        try:
            if path.is_file():
                count += path.stat().st_mtime >= ts
                continue
            # os.walk не молчит про закрытые папки, в отличие от Path.rglob.
            for root, _dirs, files in os.walk(path, onerror=_raise):
                for name in files:
                    if name.lower().endswith(".dmp"):
                        count += (Path(root) / name).stat().st_mtime >= ts
        except PermissionError:
            denied = True
        except OSError:
            continue
    if denied and count == 0:
        return DumpInfo(None, "папка с файлами сбоев доступна только с правами администратора")
    return DumpInfo(count, "часть папок доступна только администратору" if denied else None)


def _raise(error: OSError) -> None:
    if not isinstance(error, FileNotFoundError):
        raise error


def dump_locations() -> dict[str, list[Path]]:
    windir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    return {
        BSOD: [windir / "Minidump", windir / "MEMORY.DMP"],
        GPU_TDR: [windir / "LiveKernelReports"],
    }


# ---------- Итог ----------


@dataclass
class EventsReport:
    days: int
    since: datetime
    groups: list[EventGroup]
    dumps: dict[str, DumpInfo]
    error: str | None = None


def collect_events(days: int = 7) -> EventsReport:
    since = datetime.now(UTC) - timedelta(days=days)
    dumps = {cat: count_dumps(paths, since) for cat, paths in dump_locations().items()}
    try:
        events = read_events(days)
    except PowerShellError as e:
        log.error("Не удалось прочитать журнал: %s", e)
        return EventsReport(days, since, [], dumps, "не удалось прочитать журнал событий Windows")
    log.info("Прочитано событий: %d", len(events))
    return EventsReport(days, since, group_events(events), dumps)
