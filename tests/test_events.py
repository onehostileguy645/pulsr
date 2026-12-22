"""События Windows на сохранённых образцах: настоящий журнал в тестах не читаем."""

from __future__ import annotations

import json
import os
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pulsr import events as ev_mod
from pulsr.events import (
    APP_CRASH,
    BSOD,
    DISK,
    GPU_TDR,
    SHUTDOWN_SUBJECTS,
    TDR_SUBJECT,
    UNEXPECTED,
    UNEXPECTED_SUBJECT,
    WHEA,
    EventsReport,
    RawEvent,
    build_query,
    collect_events,
    count_dumps,
    group_events,
    parse_raw,
    shutdown_cause,
)
from pulsr.events_text import from_json_dict, render, times, to_json_dict
from pulsr.powershell import PowerShellError
from pulsr.sanitize import PC, USER_DIR, PrivateValues, clean

SAMPLE = Path(__file__).parent / "data" / "events_sample.json"


@pytest.fixture
def raw():
    return parse_raw(json.loads(SAMPLE.read_text(encoding="utf-8")))


@pytest.fixture
def groups(raw):
    return {(g.category, g.subject): g for g in group_events(raw)}


def test_broken_items_are_skipped(raw):
    assert len(raw) == 20  # 21 запись, одна без Id


def test_unexpected_shutdown_pairs_are_one_case(groups):
    # 41 + 6008 в одну минуту — один случай, плюс отдельный 41 через два дня.
    unexpected = {subj: g for (cat, subj), g in groups.items() if cat == UNEXPECTED}
    assert sum(g.count for g in unexpected.values()) == 2
    assert UNEXPECTED_SUBJECT not in unexpected  # у каждого выключения есть причина
    assert unexpected[SHUTDOWN_SUBJECTS["bluescreen"]].count == 1
    assert not any("EventLog 6008" in g.sources for g in unexpected.values())


@pytest.mark.parametrize(
    ("data", "cause"),
    [
        ({"BugcheckCode": "159", "SleepInProgress": "4"}, "bluescreen"),
        ({"BugcheckCode": "0", "WHEABootErrorCount": "2"}, "hardware"),
        ({"BugcheckCode": "0", "LongPowerButtonPressDetected": "true"}, "power_button"),
        ({"PowerButtonTimestamp": "133797120000000000"}, "power_button"),
        ({"SleepInProgress": "4", "PowerButtonTimestamp": "0"}, "sleep"),  # сон
        ({"SleepInProgress": "5"}, "sleep"),  # гибернация
        ({"ConnectedStandbyInProgress": "true"}, "sleep"),
        # 6 — «выключение»: компьютер выключался по команде, это не сбой
        ({"SleepInProgress": "6", "PowerButtonTimestamp": "0"}, "ordered"),
        ({"SleepInProgress": "6", "BugcheckCode": "159"}, "bluescreen"),
        ({"SleepInProgress": "6", "LongPowerButtonPressDetected": "true"}, "power_button"),
        (
            {
                "BugcheckCode": "0",
                "SleepInProgress": "0",
                "PowerButtonTimestamp": "0",
                "LongPowerButtonPressDetected": "false",
            },
            "power_loss",
        ),  # fmt: skip
        ({}, "power_loss"),  # старая Windows: полей нет
        ({"BugcheckCode": "мусор"}, "power_loss"),
    ],
)
def test_shutdown_cause_from_event_41(data, cause):
    assert shutdown_cause(data) == cause


def test_lonely_6008_still_counts():
    # 41 не записалось (бывает) — 6008 остаётся единственным следом, без причины
    t = datetime(2026, 12, 1, 8, tzinfo=UTC)
    lone = [RawEvent("System", "EventLog", 6008, 2, t, "", {})]
    (g,) = group_events(lone)
    assert (g.category, g.subject, g.count) == (UNEXPECTED, UNEXPECTED_SUBJECT, 1)


# ---------- обычное выключение, которое Windows записала как сбой ----------

T0 = datetime(2026, 12, 1, 8, tzinfo=UTC)
POWER = "Microsoft-Windows-Kernel-Power"
BOOT = "Microsoft-Windows-Kernel-Boot"


def rec(minutes, provider, event_id, died=None, **data):
    """Запись журнала через столько-то минут после T0."""
    ev = RawEvent("System", provider, event_id, 2, T0 + timedelta(minutes=minutes), "", data)
    ev.died = None if died is None else T0 + timedelta(minutes=died)
    return ev


def crash_at_boot(minutes, died=None, **data):
    """Что Windows пишет при включении, если прошлый раз «завершился неправильно»."""
    return [
        rec(minutes, BOOT, 27),
        rec(minutes, POWER, 41, **data),
        rec(minutes, "EventLog", 6008, died=died),
    ]


def shutdowns(*events):
    groups = group_events(list(events))
    return [(g.subject, g.count) for g in groups if g.category == UNEXPECTED]


@pytest.mark.parametrize(
    "before",
    [
        [rec(0, "User32", 1074)],  # «Завершение работы» в меню «Пуск»
        [rec(0, "User32", 1074), rec(0, POWER, 42, TargetState="6")],  # «Быстрый запуск»
        [rec(0, POWER, 42, TargetState="6")],
        [rec(0, POWER, 109)],
        # прошлый раз выключили так же, и он нормально включился
        [rec(-600, "User32", 1074), rec(-60, BOOT, 27), rec(0, "User32", 1074)],
    ],
)
def test_ordinary_shutdown_is_not_a_crash(before):
    """Выключили по команде, а потом сняли питание (розетка, удлинитель с кнопкой): Windows
    при включении пишет «выключился неправильно», хотя ничего не случилось."""
    assert shutdowns(*before, *crash_at_boot(600)) == []
    assert shutdowns(*before, rec(600, BOOT, 27), rec(600, "EventLog", 6008)) == []  # без 41


def test_shutdown_state_alone_is_enough():
    # Последние записи не успели попасть на диск: команды в журнале нет, есть только код 6
    assert shutdowns(*crash_at_boot(600, SleepInProgress="6")) == []


@pytest.mark.parametrize(
    "between",
    [
        [rec(10, BOOT, 27)],  # выключили, включили, поработал — и погас
        [rec(0, POWER, 42, TargetState="6"), rec(0, POWER, 107), rec(10, BOOT, 27)],
        [rec(60, POWER, 42, TargetState="4")],  # выключение отменили, потом он уснул
        [rec(60, POWER, 42, TargetState="4"), rec(90, POWER, 107)],  # …и проснулся
    ],
)
def test_crash_after_the_computer_worked_again_is_real(between):
    events = [rec(0, "User32", 1074), *between, *crash_at_boot(600)]
    assert shutdowns(*events) == [(SHUTDOWN_SUBJECTS["power_loss"], 1)]


def test_crash_without_boot_record_still_counts():
    # Непонятно, сколько раз включали, — лучше показать, чем промолчать
    events = [rec(0, "User32", 1074), rec(600, POWER, 41)]
    assert shutdowns(*events) == [(SHUTDOWN_SUBJECTS["power_loss"], 1)]


def test_cancelled_shutdown_then_crash():
    # 6008 помнит, когда компьютер ещё работал: через 2 часа после команды — её отменили
    command = rec(0, "User32", 1074)
    assert shutdowns(command, *crash_at_boot(600, died=120)) == [
        (SHUTDOWN_SUBJECTS["power_loss"], 1)
    ]
    assert shutdowns(command, *crash_at_boot(600, died=1)) == []


@pytest.mark.parametrize(
    ("data", "cause"),
    [
        ({"BugcheckCode": "159"}, "bluescreen"),
        ({"WHEABootErrorCount": "1"}, "hardware"),
        ({"LongPowerButtonPressDetected": "true"}, "power_button"),
    ],
)
def test_failure_during_shutdown_still_counts(data, cause):
    # Выключали по команде, но при этом был синий экран или пришлось держать кнопку
    events = [rec(0, "User32", 1074), *crash_at_boot(10, SleepInProgress="6", **data)]
    assert shutdowns(*events) == [(SHUTDOWN_SUBJECTS[cause], 1)]


def test_three_crashes_are_three():
    # Проверка в обратную сторону: настоящие сбои подряд никуда не деваются
    events = [e for i in range(3) for e in crash_at_boot(600 * i, died=600 * i - 5)]
    assert shutdowns(*events) == [(SHUTDOWN_SUBJECTS["power_loss"], 3)]


def test_overheating_is_reported_once():
    hot = SHUTDOWN_SUBJECTS["overheat"]
    # Windows пишет 88 по записи на каждый датчик
    assert shutdowns(rec(0, POWER, 88), rec(0, POWER, 88)) == [(hot, 1)]
    # 86 — выключился; при включении Windows добавит 41 и 6008 о том же самом
    assert shutdowns(rec(0, POWER, 86), *crash_at_boot(30, died=0)) == [(hot, 1)]
    # уснул от жары, проснулся, поработал, а потом сбой — это уже два разных случая
    events = [rec(0, POWER, 88), rec(20, BOOT, 27), rec(20, POWER, 107), *crash_at_boot(600)]
    assert shutdowns(*events) == [(hot, 1), (SHUTDOWN_SUBJECTS["power_loss"], 1)]


# Двоичные данные настоящего 6008: местное время 03:30:37 (UTC+5) и то же по Гринвичу
STAMP_6008 = (
    "EA070B000100170003001E0025009200EA070B000000160016001E0025009200"
    "DC0500003C00000001000000DC050000010000001E0000000100000000000000"
)


def test_shutdown_time_is_when_it_went_off_not_when_it_was_started():
    def item(event_id, provider, data):
        return {"Log": "System", "Provider": provider, "Id": event_id, "Level": 2,
                "Time": "2026-11-23T04:40:00Z", "Message": "", "Data": data}  # fmt: skip

    went_off = datetime(2026, 11, 22, 22, 30, 37, tzinfo=UTC)
    raw = parse_raw(
        [item(41, POWER, {"BugcheckCode": "0"}), item(6008, "EventLog", {"Binary": STAMP_6008})]
    )
    (g,) = group_events(raw)
    assert (g.first, g.last, g.count) == (went_off, went_off, 1)


@pytest.mark.parametrize("binary", ["", "мусор", "EA07", "00" * 64, "FF" * 64])
def test_broken_shutdown_time_is_ignored(binary):
    raw = parse_raw([{"Id": 6008, "Provider": "EventLog", "Time": "2026-11-23T04:40:00Z",
                      "Data": {"Binary": binary}}])  # fmt: skip
    (g,) = group_events(raw)
    assert g.last == datetime(2026, 11, 23, 4, 40, tzinfo=UTC)


@pytest.mark.parametrize("died", [700, -365 * 24 * 60])  # «из будущего» и год назад
def test_wrong_clock_is_not_believed(died):
    (g,) = group_events([rec(600, "EventLog", 6008, died=died)])
    assert g.last == T0 + timedelta(minutes=600)


def test_bsod_code_decimal_and_hex_merge(groups):
    # BugcheckCode=159 (десятичный) в 41 и 0x0000009f в 1001 — одна и та же ошибка 0x9F.
    g = groups[(BSOD, "синий экран, код ошибки 0x9F")]
    assert g.count == 1
    assert len(g.sources) == 2


def test_whea_split_by_severity(groups):
    assert groups[(WHEA, "исправленная ошибка: процессор")].count == 3
    assert groups[(WHEA, "неустранимая ошибка: процессор")].count == 1


def test_tdr_display_and_live_kernel_event_are_one_case(groups):
    g = groups[(GPU_TDR, TDR_SUBJECT)]
    assert g.count == 1
    assert sorted(g.sources) == ["Display 4101", "Windows Error Reporting 1001"]


def test_disk_events_filtered_by_provider_and_level(groups):
    disk = {s for (c, s) in groups if c == DISK}
    assert disk == {
        "сбойный участок на диске (диск 0)",
        "контроллер диска сброшен из-за зависания",  # stornvme, а не Hyper-V
        "том нужно проверить на ошибки (chkdsk)",  # только уровень «ошибка», не «сведения»
    }


def test_app_crashes_counted_per_app(groups):
    assert groups[(APP_CRASH, "game.exe — закрылась с ошибкой")].count == 2
    assert groups[(APP_CRASH, "SnippingTool.exe — зависла и была закрыта")].count == 1


def test_unrelated_events_ignored(groups):
    assert all("unrelated" not in g.example for g in groups.values())
    assert all("Store" not in g.example for g in groups.values())


def test_examples_are_cleaned(raw, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-IVAN")
    monkeypatch.setenv("USERNAME", "Ivan Petrov")
    g = next(g for g in group_events(raw) if g.subject.startswith("game.exe"))
    assert "Ivan" not in g.example and "DESKTOP-IVAN" not in g.example
    assert "<" in g.example  # на месте личных данных метки


# ---------- очистка ----------


def test_clean_removes_personal_data():
    text = (
        r"C:\Users\Ivan\Documents\a.txt S-1-5-21-1-2-3-1001 mail ivan@mail.ru "
        "on PC-IVAN"
    )
    out = clean(text, PrivateValues(computers=["PC-IVAN"]))
    assert out == f"{USER_DIR} <SID> mail <E-MAIL> on {PC}"


def test_clean_keeps_generic_names_and_words(monkeypatch):
    monkeypatch.setenv("USERNAME", "User")
    monkeypatch.setenv("COMPUTERNAME", "PC")  # короче 3 символов — не трогаем
    assert clean("User32 User Profile Service on PC") == "User32 User Profile Service on PC"


def test_clean_truncates_and_strips_invisible():
    out = clean("а\u200e" + "б" * 500, PrivateValues())
    assert len(out) == 200 and out.endswith("…") and "\u200e" not in out


def test_clean_empty():
    assert clean(None) == ""


# ---------- запрос, дампы, сбои ----------


def test_query_is_valid_xml():
    root = ET.fromstring(build_query(7))
    paths = [el.get("Path") for el in root.iter() if el.tag in ("Select", "Suppress")]
    assert paths == ["System", "System", "Application", "Application"]
    assert "604800000" in build_query(7)  # 7 дней
    assert "3196800000" in build_query(7)  # 37 — служебные записи: выключить могли раньше


def test_count_dumps(tmp_path):
    since = datetime.now(UTC).replace(microsecond=0)
    old = tmp_path / "Minidump" / "old.dmp"
    new = tmp_path / "Minidump" / "new.dmp"
    old.parent.mkdir()
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    (tmp_path / "Minidump" / "note.txt").write_bytes(b"x")
    past = time.time() - 30 * 86400
    os.utime(old, (past, past))
    info = count_dumps([tmp_path / "Minidump", tmp_path / "MEMORY.DMP", tmp_path / "nope"], since)
    assert (info.count, info.note) == (1, None)


def test_count_dumps_access_denied(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(ev_mod.os, "walk", denied)
    info = count_dumps([tmp_path], datetime.now(UTC))
    assert info.count is None and "администратора" in info.note


def test_powershell_failure_is_reported_not_raised(monkeypatch):
    def fail(days):
        raise PowerShellError("нет PowerShell")

    monkeypatch.setattr(ev_mod, "read_events", fail)
    report = collect_events(7)
    assert report.error and report.groups == []
    assert "Не получилось" in render(report)


# ---------- вывод ----------


@pytest.mark.parametrize(
    ("n", "text"), [(1, "1 раз"), (2, "2 раза"), (5, "5 раз"), (12, "12 раз"), (22, "22 раза")]
)
def test_times(n, text):
    assert times(n) == text


def test_render_and_json(raw):
    report = EventsReport(7, datetime(2026, 12, 1, tzinfo=UTC), group_events(raw), {})
    text = render(report)
    assert "СИНИЕ ЭКРАНЫ: 1 раз" in text
    assert "АППАРАТНЫЕ ОШИБКИ: 4 раза" in text
    assert "Что это:" in text
    saved = json.dumps(to_json_dict(report), ensure_ascii=False)
    assert from_json_dict(json.loads(saved)) == report  # сохранили — прочитали то же самое


def test_render_nothing_found():
    text = render(EventsReport(7, datetime(2026, 12, 1, tzinfo=UTC), [], {}))
    assert text.count("не было") == 6
