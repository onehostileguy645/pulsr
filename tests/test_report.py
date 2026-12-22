"""Отчёт для ИИ: разделы, сводки из истории и главное — отсутствие личных данных."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

import pytest

from pulsr import metrics as m
from pulsr.ai import AiUnavailable, DisabledAi, get_client
from pulsr.cli import report_command
from pulsr.config import Config, load_config
from pulsr.events import APP_CRASH, BSOD, DumpInfo, EventGroup, EventsReport
from pulsr.findings import RED, YELLOW, Context, Finding, evaluate
from pulsr.history import History
from pulsr.machine_info import DiskModel, MachineInfo, parse_machine
from pulsr.report import (
    AI_INSTRUCTION,
    OverlayHistory,
    ReportData,
    past_findings,
    render,
    summarize,
)
from pulsr.rules_config import load_rules
from pulsr.sanitize import PrivateValues, scrub
from pulsr.snapshot import GpuInfo, Snapshot
from pulsr.sources.base import DiskSpace, MemoryReading

NOW = 1_800_000_000

# Выдуманные «секреты» этого ПК. Ни один не должен попасть в отчёт.
SECRETS = PrivateValues(
    users=["Ivan Petrov", "ivanp"],
    computers=["DESKTOP-IVAN7", "WORKGROUP-IP"],
    serials=["5CD1234XYZ", "S4EVNX0R123456", "4C4C4544-0042-3510-8051-B4C04F4E4D32"],
    macs=["00-1A-2B-3C-4D-5E"],
    ips=["192.168.1.37", "fe80::1c2b:3d4e:5f60:7a8b%12"],
)
LEAKS = [
    "Ivan Petrov", "ivanp", "DESKTOP-IVAN7", "WORKGROUP-IP", "5CD1234XYZ", "S4EVNX0R123456",
    "4C4C4544", "00-1A-2B-3C-4D-5E", "00:1a:2b:3c:4d:5e", "192.168.1.37", "10.20.30.40",
    "fe80::", "ivan.petrov@mail.ru", "S-1-5-21-", "Резюме", "Мои фото", "secret_project",
]  # fmt: skip


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    """Имя пользователя и ПК из окружения тоже должны вычищаться."""
    monkeypatch.setenv("USERNAME", "ivanp")
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-IVAN7")
    monkeypatch.setenv("USERDOMAIN", "WORKGROUP-IP")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Ivan Petrov")


def leaky_data(**changes) -> ReportData:
    when = datetime(2027, 1, 14, 10, 0, tzinfo=UTC)
    events = EventsReport(
        days=7,
        since=when,
        groups=[
            EventGroup(
                BSOD,
                "синий экран 0x0000009F",
                1,
                when,
                when,
                ["BugCheck"],
                r"Дамп сохранён: C:\Users\Ivan Petrov\AppData\Local\CrashDumps\x.dmp "
                "на DESKTOP-IVAN7",
            ),
            EventGroup(
                APP_CRASH,
                "game.exe — закрылась с ошибкой",
                3,
                when,
                when,
                ["WER"],
                r"Путь: D:\Мои фото\secret_project\game.exe, IP 10.20.30.40, "
                "почта ivan.petrov@mail.ru, SID S-1-5-21-111-222-333-1001",
            ),
        ],
        dumps={BSOD: DumpInfo(2)},
    )
    snap = Snapshot(
        taken_at=when,
        cpu_per_core=[10.0, 30.0],
        cpu_temp_c=55.0,
        memory=MemoryReading(16, 8, 50, 4, 1, 25),
        disks=[DiskSpace("C:\\", 500, 100, 80)],
        uptime_seconds=3 * 86400,
        gpus=[GpuInfo("NVIDIA GeForce RTX 3050 Laptop GPU", load_percent=3)],
    )
    data = ReportData(
        created=datetime(2027, 1, 15, 12, 0),
        machine=MachineInfo(
            manufacturer="HP",
            model="OmniBook 5CD1234XYZ",  # серийник иногда попадает в модель
            cpu="Intel(R) Core(TM) i7-12650H",
            ram_gb=7.7,
            os="Microsoft Windows 11 Pro",
            os_version="10.0.26100",
            gpus=["NVIDIA GeForce RTX 3050 Laptop GPU", "Intel(R) UHD Graphics"],
            disks=[DiskModel("Samsung SSD S4EVNX0R123456", "SSD", "NVMe", 512)],
        ),
        snapshot=snap,
        periods=[],
        current=[
            Finding(
                "disk_free:C:",
                RED,
                "На диске C: почти нет места",
                "Когда места нет, Windows не может обновиться.",
                [r"Освободите место в C:\Users\ivanp\Downloads\Резюме.docx"],
                "свободно 3 ГБ (MAC 00:1a:2b:3c:4d:5e, ip 192.168.1.37)",
            )
        ],
        past=[],
        events=events,
        tjmax=100,
        tjmax_source="Intel ARK",
        private=SECRETS,
    )
    for key, value in changes.items():
        setattr(data, key, value)
    return data


# ---------- личные данные ----------


def test_report_has_no_private_data():
    text = render(leaky_data()).lower()
    for secret in LEAKS:
        assert secret.lower() not in text, secret


def test_report_keeps_useful_parts():
    text = render(leaky_data())
    for kept in ["game.exe", "RTX 3050", "i7-12650H", "10.0.26100", "<ПАПКА_ПОЛЬЗОВАТЕЛЯ>",
                 "<ИМЯ_ПК>", "<СЕРИЙНЫЙ_НОМЕР>", "<IP>", "<MAC>", "<E-MAIL>", "<SID>"]:  # fmt: skip
        assert kept in text, kept


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"C:\Users\Ivan Petrov\Desktop\a.txt", "<ПАПКА_ПОЛЬЗОВАТЕЛЯ>"),
        (r"C:\Users\ivanp\Games\run.exe", r"<ПАПКА_ПОЛЬЗОВАТЕЛЯ>\…\run.exe"),
        (r"E:\Работа\отчёт.xlsx", "<ПУТЬ>"),
        (r"\\NAS\share\x.txt", "<ПУТЬ>"),
        (r"C:\Windows\System32\drivers\nvlddmkm.sys", r"C:\Windows\System32\drivers\nvlddmkm.sys"),
        ("диск C:\\ почти полон", "диск C:\\ почти полон"),
        ("mac 00-1a-2b-3c-4d-5e", "mac <MAC>"),
        ("ip 8.8.8.8", "ip <IP>"),
        ("ip ::1", "ip <IP>"),
        ("guid {12345678-1234-1234-1234-123456789abc}", "guid <ID>"),
        ("e-mail a.b+c@example.co.uk", "e-mail <E-MAIL>"),
        ("сервис DESKTOP-IVAN7 упал", "сервис <ИМЯ_ПК> упал"),
        ("пользователь IVANP вошёл", "пользователь <ПОЛЬЗОВАТЕЛЬ> вошёл"),
    ],
)
def test_scrub_patterns(text, expected):
    assert scrub(text, SECRETS) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Windows 10.0.26100.4652",  # пять чисел — не IP
        "время 17:30:45",  # не IPv6
        "std::string",
        "User32 user profile",  # общее слово рядом с именем пользователя
        "ivanpetrova",  # имя пользователя — только целым словом
        "размер 1.5 ГБ",
    ],
)
def test_scrub_keeps_ordinary_text(text):
    assert scrub(text, SECRETS) == text


def test_generic_values_are_not_replaced():
    private = PrivateValues(users=["User"], serials=["To be filled by O.E.M.", "0"])
    assert scrub("User32 0 dll", private) == "User32 0 dll"


def test_parse_machine_separates_private_values():
    info, private = parse_machine(
        {
            "Manufacturer": "HP", "Model": "Laptop", "Cpu": " Intel i7 ", "RamGb": 7.7,
            "Gpus": "Intel UHD", "Disks": [{"Name": "SSD", "Media": "SSD", "SizeGb": 512}],
            "Private": {"Serials": ["ABC123", None], "Macs": "00-1A-2B-3C-4D-5E",
                        "Ips": ["192.168.1.37", "fe80::1/64"], "Users": None,
                        "Computers": ["PC1"]},
        }
    )  # fmt: skip
    assert info.cpu == "Intel i7" and info.gpus == ["Intel UHD"]
    assert info.disks[0].size_gb == 512
    assert private.serials == ["ABC123"] and private.macs == ["00-1A-2B-3C-4D-5E"]
    assert private.ips == ["192.168.1.37", "fe80::1"] and private.users == []


def test_parse_machine_survives_garbage():
    info, private = parse_machine(None)
    assert info.cpu is None and private.serials == []


# ---------- разделы ----------


def test_sections_in_order_and_instruction_last():
    text = render(leaky_data())
    heads = [line for line in text.splitlines() if line.startswith("## ")]
    assert heads == [
        "## Компьютер",
        "## Текущие показания",
        "## Сводки",
        "## Найденные проблемы",
        "## Важные события Windows за 7 дней",
        "## Инструкция для ИИ-помощника",
    ]
    tail = text.split("## Инструкция для ИИ-помощника")[1]
    for must in [
        "простыми словами",
        "по важности",
        "сервисный центр",
        "копию",
        "Отвечай по-русски",
    ]:
        assert must in tail, must
    assert "предел температуры 100 °C — Intel ARK" in text
    assert "Файлов с подробностями сбоя (дампов): 2" in text


def test_uzbek_language_line():
    assert "українською" in render(leaky_data(language="uk"))
    assert "Answer in English" in render(leaky_data(language="en"))


def test_instruction_forbids_data_loss_without_warning():
    assert "Ничего, что может удалить данные, без предупреждения" in AI_INSTRUCTION


def test_report_without_history_and_snapshot():
    text = render(leaky_data(periods=[], snapshot=None, events=None, current=[]))
    assert "Истории замеров пока нет" in text
    assert "Проблем сейчас не найдено" in text
    assert "Журнал событий Windows прочитать не удалось" in text


def test_report_size_is_chat_friendly():
    assert len(render(leaky_data())) < 15_000


# ---------- сводки из истории ----------


@pytest.fixture
def history(tmp_path):
    h = History(tmp_path / "h.db")
    yield h
    h.close()


def test_summaries_min_avg_max_and_coverage(history):
    for i in range(120):  # 2 часа раз в минуту
        ts = NOW - 60 * i
        history.add(ts, {m.CPU_LOAD: 10 + i % 3 * 10, m.disk("C:", "free_percent"): 40,
                         m.PASSIVE_LIMIT: 80 if i < 5 else 100})  # fmt: skip
    history.add(NOW - 3 * 86400, {m.CPU_LOAD: 90})  # только в недельной сводке
    day, week = summarize(history, NOW)
    cpu = next(r for r in day.rows if r.label == "Загрузка процессора")
    assert (cpu.low, cpu.high, cpu.n) == (10, 30, 120)
    assert pytest.approx(cpu.avg, abs=0.1) == 20
    assert day.samples == 120 and day.throttled_minutes == 5
    assert next(r for r in week.rows if r.label == "Загрузка процессора").high == 90
    assert any(r.label == "Свободно на диске C:" for r in day.rows)

    text = render(leaky_data(periods=[day, week]))
    assert "Замеров: 120 из 1440 возможных (8 %)" in text
    assert "Данных мало" in text
    assert "| Загрузка процессора | 10 % | 20 % | 30 % |" in text
    assert "(троттлинг): 5" in text


def test_findings_see_what_happens_right_now(history):
    """Истории ещё нет, а компьютер замедляется прямо сейчас — отчёт должен это заметить."""
    now_values = {m.PASSIVE_LIMIT: 60.0}
    rules = load_rules()
    (f,) = evaluate(OverlayHistory(history, now_values, NOW), Context(), rules, NOW)
    assert (f.rule_id, f.severity) == ("throttling", YELLOW)
    for i in range(1, 5):
        history.add(NOW - 60 * i, {m.PASSIVE_LIMIT: 50})
    (f,) = evaluate(OverlayHistory(history, now_values, NOW), Context(), rules, NOW)
    assert f.severity == RED  # четыре минуты в истории и ещё сейчас — пять


def test_past_findings_from_log(history):
    history.log_finding(NOW - 7200, "cpu_temp_idle", YELLOW, "Тёплый в простое", "")
    history.log_finding(NOW - 3600, "cpu_temp_idle", RED, "Перегрев в простое", "")
    history.log_finding(NOW - 1800, "cpu_temp_idle", "ok", "", "")
    history.log_finding(NOW - 60, "disk_free:C:", RED, "Мало места", "")
    history.log_finding(NOW - 9 * 86400, "uptime", YELLOW, "Давно не перезагружали", "")
    current = [Finding("disk_free:C:", RED, "Мало места", "", [])]
    past = past_findings(history, NOW, current)
    assert [p.rule_id for p in past] == ["cpu_temp_idle"]  # активная и старая не попали
    # сначала жёлтая, потом красная, потом прошла — это один случай
    assert past[0].worst == RED and past[0].times == 1
    assert past[0].first.timestamp() == NOW - 7200 and past[0].last.timestamp() == NOW - 1800


def test_past_findings_count_cases_not_records(history):
    def log(hours_ago, rule_id, severity):
        history.log_finding(NOW - 3600 * hours_ago, rule_id, severity, "Название", "")

    # Старые версии при каждом запуске писали то же самое ещё раз: три записи — один случай
    for hours_ago in (30, 20, 10):
        log(hours_ago, "ram", YELLOW)
    # Прошло и началось снова — два случая
    for hours_ago, severity in ((40, RED), (39, "ok"), (12, YELLOW), (11, "ok")):
        log(hours_ago, "throttling", severity)
    past = {p.rule_id: p for p in past_findings(history, NOW, [])}
    assert past["ram"].times == 1 and past["ram"].last.timestamp() == NOW - 36_000
    assert past["throttling"].times == 2 and past["throttling"].worst == RED


def test_past_findings_leave_windows_events_to_the_journal(history):
    for hours_ago in (3, 2, 1):
        history.log_finding(NOW - 3600 * hours_ago, "events:unexpected", RED, "Выключался сам", "")
    assert past_findings(history, NOW, []) == []


def test_past_finding_started_before_the_week(history):
    day = 86_400
    history.log_finding(NOW - 9 * day, "ram", RED, "Не хватает памяти", "")
    history.log_finding(NOW - 2 * day, "ram", "ok", "прошло", "")
    history.log_finding(NOW - 1 * day, "cpu_temp_idle", "ok", "прошло", "")  # начала нет
    (p,) = past_findings(history, NOW, [])
    assert (p.title, p.worst, p.times) == ("Не хватает памяти", RED, 1)
    assert p.last.timestamp() == NOW - 2 * day


# ---------- команда, буфер обмена, ИИ ----------


def args(**kw):
    base = {"copy": False, "out": None, "ask_ai": False}
    return argparse.Namespace(**(base | kw))


def test_report_copy_uses_clipboard(capsys):
    copied = []
    code = report_command(args(copy=True), Config(), collect=lambda lang: leaky_data(),
                          copy=copied.append)  # fmt: skip
    assert code == 0 and len(copied) == 1
    assert "ivanp" not in copied[0] and "## Инструкция" in copied[0]
    assert "Ctrl+V" in capsys.readouterr().out


def test_report_out_writes_file(tmp_path):
    out = tmp_path / "r.md"
    assert report_command(args(out=out), Config(), collect=lambda lang: leaky_data()) == 0
    assert "DESKTOP-IVAN7" not in out.read_text(encoding="utf-8")


def test_ask_ai_is_off_by_default(capsys):
    def never(lang):
        raise AssertionError("выключенный ИИ не должен собирать отчёт")

    assert report_command(args(ask_ai=True), Config(), collect=never) == 2
    assert "--copy" in capsys.readouterr().out
    assert isinstance(get_client(Config().ai_enabled), DisabledAi)


def test_enabled_ai_is_only_a_stub():
    with pytest.raises(AiUnavailable):
        get_client(True).ask("отчёт")


def test_ai_flag_in_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[ai]\nenabled = true\n", encoding="utf-8")
    assert load_config(path)[0].ai_enabled is True
    path.write_text('[ai]\nenabled = "да"\n', encoding="utf-8")
    assert load_config(path)[0].ai_enabled is False


def test_every_language_has_ai_answer_line():
    from pulsr.i18n import LANGS
    from pulsr.report import LANGUAGE_LINE

    assert set(LANGUAGE_LINE) == set(LANGS)
