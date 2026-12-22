"""Правила на синтетической истории: перегрев, троттлинг, переполненный диск и т. д."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from pulsr import metrics as m
from pulsr.events import BSOD, SHUTDOWN_SUBJECTS, UNEXPECTED, EventGroup, EventsReport
from pulsr.findings import RED, YELLOW, Context, evaluate
from pulsr.history import History
from pulsr.rules_config import load_rules
from pulsr.runner import Runner
from pulsr.sampler import Tick
from pulsr.sources.base import DiskHealth

NOW = 1_800_000_000


@pytest.fixture
def rules(tmp_path):
    return load_rules(tmp_path / "нет-такого.toml")


@pytest.fixture
def history(tmp_path):
    h = History(tmp_path / "h.db")
    yield h
    h.close()


def series(h: History, metric: str, values: list[float], end: int = NOW) -> None:
    """Значения раз в минуту, последнее — в момент end."""
    for i, v in enumerate(reversed(values)):
        h.add(end - 60 * i, {metric: v})


def run_rules(h, rules, **ctx):
    found = evaluate(h, Context(**ctx), rules, NOW)
    return {f.rule_id: f for f in found}


# ---------- перегрев процессора ----------


def test_overheat_in_idle_is_red(history, rules):
    series(history, m.CPU_LOAD, [5] * 6)
    series(history, m.CPU_TEMP, [88] * 6)
    f = run_rules(history, rules, tjmax=100)["cpu_temp_idle"]
    assert f.severity == RED
    assert "Диспетчер задач" in f.check_first[0]
    assert "100 °C" in f.explanation


def test_warm_in_idle_is_yellow(history, rules):
    series(history, m.CPU_LOAD, [5] * 6)
    series(history, m.CPU_TEMP, [75] * 6)
    assert run_rules(history, rules, tjmax=100)["cpu_temp_idle"].severity == YELLOW


def test_same_temperature_under_load_is_fine(history, rules):
    series(history, m.CPU_LOAD, [80] * 6)
    series(history, m.CPU_TEMP, [88] * 6)
    assert run_rules(history, rules, tjmax=100) == {}


def test_near_tjmax_under_load_is_yellow_not_red(history, rules):
    series(history, m.CPU_LOAD, [90] * 6)
    series(history, m.CPU_TEMP, [96, 97, 98, 96, 97, 99])
    f = run_rules(history, rules, tjmax=100)["cpu_temp_load"]
    assert f.severity == YELLOW


def test_short_spike_under_load_is_ignored(history, rules):
    series(history, m.CPU_LOAD, [90] * 6)
    series(history, m.CPU_TEMP, [80, 80, 99, 80, 80, 80])
    assert run_rules(history, rules, tjmax=100) == {}


def test_unknown_cpu_gets_no_temperature_verdict(history, rules):
    series(history, m.CPU_LOAD, [5] * 6)
    series(history, m.CPU_TEMP, [99] * 6)
    assert run_rules(history, rules, tjmax=None) == {}


def test_too_few_samples(history, rules):
    series(history, m.CPU_LOAD, [5] * 2)
    series(history, m.CPU_TEMP, [95] * 2)
    assert run_rules(history, rules, tjmax=100) == {}


# ---------- троттлинг ----------


@pytest.mark.parametrize(("limited", "severity"), [(0, None), (1, YELLOW), (6, RED)])
def test_throttling(history, rules, limited, severity):
    series(history, m.PASSIVE_LIMIT, [100] * (15 - limited) + [70] * limited)
    f = run_rules(history, rules).get("throttling")
    assert (f.severity if f else None) == severity


# ---------- видеокарта ----------


@pytest.mark.parametrize(("temp", "severity"), [(80, None), (84, YELLOW), (88, RED)])
def test_gpu_temperature_uses_device_limit(history, rules, temp, severity):
    series(history, m.gpu("rtx", "temp"), [temp] * 5)
    f = run_rules(history, rules, gpu_limits={"rtx": 87}).get("gpu_temp:rtx")
    assert (f.severity if f else None) == severity


def test_gpu_without_known_limit(history, rules):
    series(history, m.gpu("rtx", "temp"), [99] * 5)
    assert run_rules(history, rules) == {}


# ---------- память ----------


@pytest.mark.parametrize(("value", "severity"), [(70, None), (90, YELLOW), (97, RED)])
def test_ram(history, rules, value, severity):
    series(history, m.RAM, [value] * 15)
    f = run_rules(history, rules).get("ram")
    assert (f.severity if f else None) == severity


# ---------- диск заполняется ----------


def fill_disk(h, mount, percents, total_gb):
    for i, p in enumerate(percents):
        ts = NOW - 60 * (len(percents) - 1 - i)
        h.add(ts, {m.disk(mount, "free_percent"): p, m.disk(mount, "free_gb"): p * total_gb / 100})


def test_disk_filling_up_turns_yellow_then_red(history, rules):
    fill_disk(history, "C:", [40, 30, 20, 12], total_gb=500)  # 12 % = 60 ГБ
    assert run_rules(history, rules)["disk_free:C:"].severity == YELLOW
    fill_disk(history, "C:", [8, 6, 4], total_gb=500)
    f = run_rules(history, rules)["disk_free:C:"]
    assert f.severity == RED
    assert "Windows не может обновиться" in f.explanation


def test_system_disk_checked_in_gigabytes(history, rules):
    fill_disk(history, "C:", [18], total_gb=100)  # 18 % — по процентам нормально, но 18 ГБ мало
    assert run_rules(history, rules)["disk_free:C:"].severity == YELLOW


def test_other_disk_only_in_percent(history, rules):
    fill_disk(history, "G:", [30], total_gb=15)  # 4,5 ГБ, но 30 % — не системный, ок
    assert run_rules(history, rules) == {}


def test_old_disk_metrics_ignored(history, rules):
    history.add(NOW - 2 * 3600, {m.disk("E:", "free_percent"): 1.0})  # диск давно отключён
    assert run_rules(history, rules) == {}


# ---------- здоровье диска, uptime, события ----------


def test_disk_health(history, rules):
    disks = [
        DiskHealth(
            "SSD", "SSD", "Warning", wear_percent=85, temperature_c=66, temperature_max_c=70
        ),
        DiskHealth("HDD", "HDD", "Healthy", read_errors=3),
    ]
    found = run_rules(history, rules, disk_health=disks)
    assert found["disk_health:SSD"].severity == YELLOW
    assert found["disk_wear:SSD"].severity == YELLOW
    assert found["disk_temp:SSD"].severity == YELLOW
    assert found["disk_errors:HDD"].severity == YELLOW


def test_uptime(history, rules):
    assert run_rules(history, rules, uptime_days=8)["uptime"].severity == YELLOW
    assert run_rules(history, rules, uptime_days=2) == {}


def group(cat, subject, count):
    t = datetime(2026, 12, 1, tzinfo=UTC)
    return EventGroup(cat, subject, count, t, t, [], "")


def test_events(history, rules):
    report = EventsReport(
        7,
        datetime(2026, 12, 1, tzinfo=UTC),
        [
            group(BSOD, "синий экран, код ошибки 0x9F", 1),
            group(UNEXPECTED, "компьютер выключился неправильно", 3),
        ],
        {},
    )
    found = run_rules(history, rules, events=report)
    assert found["events:bsod"].severity == RED
    assert found["events:unexpected"].severity == RED
    assert "0x9F" in found["events:bsod"].evidence


def test_one_blue_screen_is_one_finding(history, rules):
    # Событие 41 после синего экрана — и «синий экран», и «выключился»: это один случай
    groups = [
        group(BSOD, "синий экран, код ошибки 0x9F", 1),
        group(UNEXPECTED, SHUTDOWN_SUBJECTS["bluescreen"], 1),
    ]
    report = EventsReport(7, datetime(2026, 12, 1, tzinfo=UTC), groups, {})
    found = run_rules(history, rules, events=report)
    assert set(found) == {"events:bsod"}
    # …а выключение по другой причине остаётся, и синий экран в него не подмешан
    groups.append(group(UNEXPECTED, SHUTDOWN_SUBJECTS["power_loss"], 1))
    found = run_rules(history, rules, events=report)
    assert set(found) == {"events:bsod", "events:unexpected"}
    assert found["events:unexpected"].severity == YELLOW
    assert "1 раз " in found["events:unexpected"].explanation
    assert "синего экрана" not in found["events:unexpected"].explanation


@pytest.mark.parametrize("form", ["laptop", "desktop", None])
def test_overheat_shutdown_explains_cooling(history, rules, form):
    groups = [group(UNEXPECTED, SHUTDOWN_SUBJECTS["overheat"], 1)]
    report = EventsReport(7, datetime(2026, 12, 1, tzinfo=UTC), groups, {})
    f = run_rules(history, rules, events=report, form=form)["events:unexpected"]
    assert "выключился из-за перегрева — 1 раз" in f.explanation
    assert "жарко" in f.explanation and "пыль" in f.explanation
    assert f.check_first and not any("розетк" in s for s in f.check_first)


def test_unexpected_shutdown_explains_why(history, rules):
    report = EventsReport(
        7,
        datetime(2026, 12, 1, tzinfo=UTC),
        [
            group(UNEXPECTED, SHUTDOWN_SUBJECTS["power_loss"], 2),
            group(UNEXPECTED, SHUTDOWN_SUBJECTS["power_button"], 1),
        ],
        {},
    )
    desktop = run_rules(history, rules, events=report, form="desktop")["events:unexpected"]
    assert "питание пропало внезапно — 2 раза" in desktop.explanation
    assert "завис, и его выключили кнопкой питания — 1 раз" in desktop.explanation
    assert "блок питания" in desktop.explanation  # объяснение главной причины
    assert any("блоку питания" in s for s in desktop.check_first)
    laptop = run_rules(history, rules, events=report, form="laptop")["events:unexpected"]
    assert not any("блоку питания" in s for s in laptop.check_first)
    en = run_rules(history, rules, events=report, form="desktop", lang="en")
    assert "power was lost suddenly — 2 times" in en["events:unexpected"].explanation


def test_red_findings_come_first(history, rules):
    series(history, m.RAM, [90] * 15)
    series(history, m.PASSIVE_LIMIT, [50] * 15)
    found = evaluate(history, Context(), rules, NOW)
    assert [f.severity for f in found] == [RED, YELLOW]


# ---------- правила из TOML ----------


def test_user_rules_override(tmp_path):
    user = tmp_path / "rules.toml"
    user.write_text(
        '[ram]\nyellow_percent = 50\n[[cpu]]\nmatch = "Ryzen 7 7840HS"\n'
        'tjmax = 100\nsource = "x"\n',
        encoding="utf-8",
    )
    cfg = load_rules(user)
    assert cfg.get("ram", "yellow_percent") == 50
    assert cfg.get("ram", "red_percent") == 95  # остальное — стандартное
    assert cfg.tjmax_for("AMD Ryzen 7 7840HS w/ Radeon 780M").tjmax == 100
    assert cfg.tjmax_for("12th Gen Intel(R) Core(TM) i7-12650H").tjmax == 100
    assert cfg.tjmax_for("Some Unknown CPU") is None


def test_broken_user_rules_fall_back(tmp_path):
    user = tmp_path / "rules.toml"
    user.write_text("[ram\nyellow = ", encoding="utf-8")
    cfg = load_rules(user)
    assert cfg.warning and cfg.get("ram", "yellow_percent") == 85


# ---------- фоновый цикл: появление и исчезновение находки ----------


class FakeSampler:
    def __init__(self):
        self.temp = 90.0

    def tick(self):
        return Tick(metrics={m.CPU_LOAD: 3.0, m.CPU_TEMP: self.temp}, tjmax=100)

    def close(self):
        pass


def test_runner_reports_new_and_resolved_findings(history, rules):
    out: list[str] = []
    sampler = FakeSampler()
    r = Runner(interval=60, history=history, rules=rules, sampler=sampler, out=out.append)
    r.next_disk = r.next_events = r.next_maintain = float("inf")  # без PowerShell
    for i in range(5):
        r.step(now=NOW + 60 * i)
    assert sum("КРАСНЫЙ" in line for line in out) == 1  # сообщили один раз, а не каждую минуту
    sampler.temp = 40.0
    for i in range(5, 12):
        r.step(now=NOW + 60 * i)
    assert any("Прошло: cpu_temp_idle" in line for line in out)
    log = history.conn.execute(
        "SELECT severity FROM findings_log WHERE rule_id = 'cpu_temp_idle' ORDER BY ts"
    ).fetchall()
    # Остывание видно по среднему за 5 минут: красный → жёлтый → прошло.
    assert [row[0] for row in log] == ["red", "yellow", "ok"]


def make_runner(history, rules, sampler=None) -> Runner:
    """Новый запуск программы: история та же, источники на PowerShell отключены."""
    r = Runner(interval=60, history=history, rules=rules, sampler=sampler or FakeSampler(),
               out=lambda text: None)  # fmt: skip
    r.next_disk = r.next_events = r.next_maintain = r.next_battery = float("inf")
    return r


def work(r: Runner, start: int, minutes: int) -> None:
    for i in range(minutes):
        r.step(now=start + 60 * i)


def log_of(history, rule_id) -> list[tuple[int, str]]:
    return [(ts, sev) for ts, rule, sev, *_ in history.findings_since(0) if rule == rule_id]


def journal(*groups, error=None) -> EventsReport:
    since = datetime.fromtimestamp(NOW, UTC) - timedelta(days=7)
    return EventsReport(7, since, list(groups), {}, error)


def crash(hours_ago=1) -> EventGroup:
    t = datetime.fromtimestamp(NOW, UTC) - timedelta(hours=hours_ago)
    return EventGroup(UNEXPECTED, SHUTDOWN_SUBJECTS["power_loss"], 1, t, t, [], "")


def test_launching_again_is_not_a_new_case(history, rules, monkeypatch):
    """Выключение было одно, а программу открывали трижды — раньше выходило «3 раза»."""
    monkeypatch.setattr("pulsr.events.collect_events", lambda days: journal(crash()))
    for launch in range(3):
        r = make_runner(history, rules)
        r.next_events = 0
        work(r, NOW + 3600 * launch, 5 if launch != 1 else 1)  # второй раз — на минутку
    assert log_of(history, "events:unexpected") == [(NOW, "yellow")]
    assert [s for _, s in log_of(history, "cpu_temp_idle")] == ["red"]


def test_sleep_is_not_a_new_case(history, rules):
    # Компьютер спал всю ночь: замеров за последние минуты нет, но проблема не проходила
    r = make_runner(history, rules)
    for night in range(3):
        work(r, NOW + 36_000 * night, 10)
    assert [s for _, s in log_of(history, "cpu_temp_idle")] == ["red"]


def test_problem_gone_while_program_was_closed(history, rules):
    work(make_runner(history, rules), NOW, 10)
    cool = FakeSampler()
    cool.temp = 40.0
    r = make_runner(history, rules, cool)
    work(r, NOW + 86_400, 15)
    assert [s for _, s in log_of(history, "cpu_temp_idle")] == ["red"]  # ещё рано судить
    work(r, NOW + 86_400 + 15 * 60, 2)
    # Прошла — и время то, когда её видели в последний раз, а не сегодняшнее
    assert log_of(history, "cpu_temp_idle")[1:] == [(NOW + 9 * 60, "ok")]


def test_unread_journal_is_not_good_news(history, rules, monkeypatch):
    """Журнал иногда не читается (компьютер занят). Это не значит, что событий не было."""
    answers = [journal(crash()), *[journal(error="журнал не прочитался")] * 2, journal()]
    clock, read_at = [0], []

    def collect(days):
        read_at.append(clock[0])
        return answers[min(len(read_at), len(answers)) - 1]

    monkeypatch.setattr("pulsr.events.collect_events", collect)
    r = make_runner(history, rules)
    r.next_events = 0
    for minute in range(80):
        clock[0] = minute
        found = {f.rule_id for f in r.step(now=NOW + 60 * minute)}
        assert ("events:unexpected" in found) == (minute < 75)
        assert history.get_state("events")[1]["error"] is None
    # раз в час, а после неудачи — через 5 и ещё через 10 минут
    assert read_at == [0, 60, 65, 75]
    assert log_of(history, "events:unexpected") == [(NOW, "yellow"), (NOW + 60 * 74, "ok")]


def test_unread_journal_right_after_start(history, rules, monkeypatch):
    broken = journal(error="журнал не прочитался")
    monkeypatch.setattr("pulsr.events.collect_events", lambda days: broken)
    r = make_runner(history, rules)
    r.next_events = 0
    r.step(now=NOW)
    assert history.get_state("events")[1]["error"]  # совсем ничего не знаем — так и говорим

    monkeypatch.setattr("pulsr.events.collect_events", lambda days: journal(crash()))
    r = make_runner(history, rules)
    r.next_events = 0
    r.step(now=NOW + 600)
    monkeypatch.setattr("pulsr.events.collect_events", lambda days: broken)
    r = make_runner(history, rules)  # новый запуск: помним, что узнали в прошлый раз
    r.next_events = 0
    assert "events:unexpected" in {f.rule_id for f in r.step(now=NOW + 1200)}


def test_journal_unread_for_days_is_said_honestly(history, rules, monkeypatch):
    """Журнал не читается больше суток: писать «сбоев не было» нельзя."""
    clock = [NOW]

    def collect(days):
        since = datetime.fromtimestamp(clock[0], UTC) - timedelta(days=days)
        if clock[0] == NOW:
            return EventsReport(days, since, [crash()], {})
        return EventsReport(days, since, [], {}, "журнал не прочитался")

    monkeypatch.setattr("pulsr.events.collect_events", collect)
    r = make_runner(history, rules)
    r.next_events = 0
    errors = {}
    for hours in range(0, 9 * 24, 2):
        clock[0] = NOW + 3600 * hours
        r.step(now=clock[0])
        errors[hours] = history.get_state("events")[1]["error"]
    assert errors[2] is None and errors[22] is None
    assert errors[26] and errors[214]
    # и «прошло» тоже не записано: никто этого не видел
    assert log_of(history, "events:unexpected") == [(NOW, "yellow")]


def test_failed_read_is_retried_soon_but_not_forever(history, rules):
    r = make_runner(history, rules)
    waits = [r._retry_in("events", 3600) / 60 for _ in range(30)]
    assert waits[:6] == [5, 10, 20, 40, 60, 60] and waits[-1] == 60


def test_loop_does_not_catch_up_after_sleep(history, rules, monkeypatch):
    """Компьютер спал 8 часов — раньше программа делала 480 замеров подряд."""
    clock = [0.0]
    steps: list[float] = []
    r = make_runner(history, rules)

    def wait(timeout):
        clock[0] += timeout + (8 * 3600 if len(steps) == 3 else 0)  # после третьего замера — сон
        return False

    monkeypatch.setattr("pulsr.runner.time", SimpleNamespace(monotonic=lambda: clock[0]))
    r._wake = SimpleNamespace(wait=wait, clear=lambda: None)
    r.step = lambda: steps.append(clock[0])
    r.loop(max_ticks=6)
    pauses = [b - a for a, b in zip(steps, steps[1:], strict=False)]
    assert pauses == [60, 60, 8 * 3600 + 60, 60, 60]


def test_burst_of_samples_is_not_minutes_of_throttling(history, rules):
    for second in range(20):  # 20 замеров за 20 секунд — это одна минута, а не двадцать
        history.add(NOW - 60 + second, {m.PASSIVE_LIMIT: 50})
    f = run_rules(history, rules)["throttling"]
    assert f.severity == YELLOW and "1 раз" in f.explanation


def test_battery_worn_only_below_threshold():
    from pulsr.findings import Context, evaluate
    from pulsr.rules_config import load_rules

    rules = load_rules()

    class Empty:
        def window(self, metric, since_ts):
            return []

        def minutes_below(self, metric, since_ts, threshold):
            return 0

        def latest(self, metric):
            return None

        def metrics(self, prefix, since_ts):
            return []

    def ids(battery, lang="ru"):
        ctx = Context(battery=battery, lang=lang)
        return {f.rule_id: f for f in evaluate(Empty(), ctx, rules, 0)}

    assert "battery_worn" not in ids(None)
    assert "battery_worn" not in ids({"design_mwh": 68000, "full_mwh": 67010, "cycles": 9})
    found = ids({"design_mwh": 68000, "full_mwh": 30000, "cycles": 820}, "uk")["battery_worn"]
    assert found.severity == "yellow"
    assert "44 %" in found.explanation and "820" in found.evidence
