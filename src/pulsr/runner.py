"""Фоновый режим: замер раз в минуту, история, находки. Только наблюдение, без исправлений."""

from __future__ import annotations

import logging
import msvcrt
import os
import threading
import time
import winreg
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

import psutil

from pulsr import metrics as m
from pulsr.config import app_dir
from pulsr.events import EventsReport
from pulsr.findings import SEVERITY_RU, Context, Finding, evaluate
from pulsr.history import History
from pulsr.rules_config import RulesConfig, load_rules
from pulsr.sampler import Sampler
from pulsr.sources.base import DiskHealth, Unavailable
from pulsr.sources.chassis import detect_form

log = logging.getLogger(__name__)

DISK_HEALTH_EVERY = 6 * 3600
BATTERY_EVERY = 3600
EVENTS_EVERY = 3600
MAINTAIN_EVERY = 3600
RETRY_AFTER = 5 * 60  # источник не прочитался (компьютер занят после включения) — повторить скорее
GAP = 3 * 60  # замеров не было дольше — был перерыв: программу запустили или компьютер спал
SETTLE = 15 * 60  # самое длинное окно правил: сразу после перерыва не понять, прошла ли находка


def cpu_name() -> str | None:
    try:
        key = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except OSError:
        return None


class SingleInstance:
    """Не даёт запустить второй фоновый процесс: оба писали бы одну историю."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(path, "a+b")  # noqa: SIM115 — держим открытым, пока работаем
        try:
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.file.close()
            raise

    def release(self) -> None:
        try:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.file.close()


def _lower_priority() -> None:
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except (psutil.Error, AttributeError):
        pass


def _format(f: Finding) -> str:
    lines = [f"{SEVERITY_RU[f.severity]}: {f.title}", f"  {f.explanation}"]
    if f.check_first:
        lines.append("  Что проверить в первую очередь:")
        lines += [f"    {i}. {step}" for i, step in enumerate(f.check_first, 1)]
    if f.evidence:
        lines.append(f"  (данные: {f.evidence})")
    return "\n".join(lines)


class Runner:
    def __init__(
        self,
        interval: float = 60,
        history: History | None = None,
        rules: RulesConfig | None = None,
        sampler: Sampler | None = None,
        out=print,
    ) -> None:
        self.interval = interval
        self.history = history or History()
        self.rules = rules or load_rules()
        self.sampler = sampler or Sampler()
        self.out = out
        self.ctx = Context(system_drive=os.environ.get("SystemDrive", "C:"), form=detect_form())
        spec = self.rules.tjmax_for(cpu_name())
        self.spec_tjmax = (spec.tjmax, spec.source) if spec else None
        # Находки, которые не прошли до закрытия программы. Проблема осталась той же — без
        # этого каждый запуск записывал бы её как новый случай.
        opened = self.history.open_findings()
        self.active = {rule: severity for rule, (_ts, severity) in opened.items()}
        self.seen = {rule: ts for rule, (ts, _severity) in opened.items()}  # видели последний раз
        seen_at, shown = self.history.get_state("findings") or (0, [])
        self.seen |= {f["rule_id"]: seen_at for f in shown if f["rule_id"] in self.active}
        self.carried: set[str] = set()  # известны ещё с тех пор, как был перерыв в замерах
        self.last_step = float("-inf")
        self.fresh_since = 0.0  # с какого момента замеры идут без перерыва
        self.failures: dict[str, int] = {}  # сколько раз подряд не прочитался источник
        self.next_disk = self.next_events = self.next_maintain = self.next_battery = 0.0
        self._wake = threading.Event()  # «пересчитай находки сейчас» (сменили язык)
        self._stopping = False

    def step(self, now: float | None = None) -> list[Finding]:
        now = time.time() if now is None else now
        if now - self.last_step > max(GAP, 3 * self.interval):
            self.fresh_since, self.carried = now, set(self.active)
        self.last_step = now
        tick = self.sampler.tick()
        self.history.add(int(now), tick.metrics)

        if tick.tjmax:
            self.ctx.tjmax, self.ctx.tjmax_source = tick.tjmax, "LibreHardwareMonitor"
        elif self.spec_tjmax:
            self.ctx.tjmax, self.ctx.tjmax_source = self.spec_tjmax
        self.ctx.gpu_limits.update(tick.gpu_limits)
        self.ctx.gpu_names.update(tick.gpu_names)
        self.ctx.uptime_days = (now - psutil.boot_time()) / 86400
        self._slow_checks(now)
        findings = self.refresh_findings(now)
        self._report_changes(findings, now)
        return findings

    def refresh_findings(self, now: float | None = None) -> list[Finding]:
        """Пересчитать находки на текущем языке и записать их для окна (без нового замера)."""
        from pulsr.i18n import current_language

        now = time.time() if now is None else now
        try:
            self.ctx.lang = current_language()
        except Exception:
            log.exception("Язык не определён, оставляю прежний")
        findings = evaluate(self.history, self.ctx, self.rules, now)
        # Для окна: оно само ничего не замеряет и не вычисляет, только читает.
        self.history.set_state("findings", int(now), [asdict(f) for f in findings])
        self.history.set_state(
            "context",
            int(now),
            {
                "tjmax": self.ctx.tjmax,
                "tjmax_source": self.ctx.tjmax_source,
                "gpu_names": self.ctx.gpu_names,
                "gpu_limits": self.ctx.gpu_limits,
                "battery": self.ctx.battery,
                "system_drive": self.ctx.system_drive,
                "form": self.ctx.form,
                "interval": self.interval,
                "lang": self.ctx.lang,
            },
        )
        return findings

    def wake(self) -> None:
        """Из другого потока: пересчитать находки как можно скорее (или выйти из loop)."""
        self._wake.set()

    def _retry_in(self, source: str, every: float) -> float:
        """Источник не прочитался: через сколько секунд повторить — 5, 10, 20… минут. Раньше
        обычного срока, но и не дёргаем без конца то, что не работает никогда."""
        n = self.failures[source] = self.failures.get(source, 0) + 1
        return min(every, RETRY_AFTER * 2 ** min(n - 1, 10))

    def _known_events(self, failed: EventsReport) -> EventsReport:
        """Журнал не прочитался. Это не значит, что событий не было: остаёмся при том, что
        узнали в прошлый раз, хоть и до перезапуска. Но если он не читается больше суток,
        честно говорим об этом: «сбоев не было» стало бы выдумкой."""
        from pulsr.events_text import from_json_dict

        known = self.ctx.events
        if known is None and (state := self.history.get_state("events")):
            try:
                known = from_json_dict(state[1])
            except (KeyError, TypeError, ValueError):
                log.exception("Сохранённые события не разобраны")
        # since обоих отчётов — неделя до чтения, поэтому разница и есть возраст известного
        if known is None or known.error or failed.since - known.since > timedelta(days=1):
            return failed
        groups = [g for g in known.groups if g.last >= failed.since]
        return EventsReport(known.days, known.since, groups, known.dumps)

    def _known_disks(self) -> list[DiskHealth] | None:
        state = self.history.get_state("disk_health")
        try:
            return [DiskHealth(**d) for d in state[1]] if state else None
        except TypeError:
            log.exception("Сохранённое здоровье дисков не разобрано")
            return None

    def _slow_checks(self, now: float) -> None:
        # Срок следующего чтения — до самого чтения: иначе неожиданная ошибка в нём
        # повторялась бы каждую минуту.
        if now >= self.next_disk:
            self.next_disk = now + DISK_HEALTH_EVERY
            from pulsr.sources.storage import PsDiskHealth

            try:
                self.ctx.disk_health = PsDiskHealth().read()
                self.history.set_state(
                    "disk_health", int(now), [asdict(d) for d in self.ctx.disk_health]
                )
                self.failures.pop("disk", None)
            except Unavailable as e:
                log.info("Здоровье дисков: %s", e)
                self.next_disk = now + self._retry_in("disk", DISK_HEALTH_EVERY)
                if self.ctx.disk_health is None:
                    self.ctx.disk_health = self._known_disks()
        if now >= self.next_battery:
            self.next_battery = now + BATTERY_EVERY
            self.ctx.battery = _battery_state()
            b = self.ctx.battery
            if b:
                health = min(100.0, b["full_mwh"] / b["design_mwh"] * 100)
                self.history.add(int(now), {m.BATTERY_HEALTH: health})
        if now >= self.next_events:
            self.next_events = now + EVENTS_EVERY
            from pulsr.events import collect_events
            from pulsr.events_text import to_json_dict

            report = collect_events(7)
            if report.error:
                self.next_events = now + self._retry_in("events", EVENTS_EVERY)
                report = self._known_events(report)
            else:
                self.failures.pop("events", None)
            self.ctx.events = report
            self.history.set_state("events", int(now), to_json_dict(report))
        if now >= self.next_maintain:
            self.next_maintain = now + MAINTAIN_EVERY
            self.history.maintain(now)

    def _unsure(self, rule_id: str, now: float) -> bool:
        """Находки сейчас нет, но говорить «прошло» рано: после запуска или пробуждения
        замеров ещё мало, или её источник не прочитался."""
        if rule_id in self.carried and now - self.fresh_since < SETTLE:
            return True
        if rule_id.startswith("events:"):
            return self.ctx.events is None or self.ctx.events.error is not None
        if rule_id.startswith(("disk_health:", "disk_wear:", "disk_temp:", "disk_errors:")):
            return self.ctx.disk_health is None
        return rule_id == "battery_worn" and self.ctx.battery is None

    def _report_changes(self, findings: list[Finding], now: float) -> None:
        stamp = datetime.fromtimestamp(now).strftime("%d.%m %H:%M")
        for f in findings:
            if self.active.get(f.rule_id) != f.severity:
                self.out(f"\n[{stamp}] {_format(f)}")
                self.history.log_finding(int(now), f.rule_id, f.severity, f.title, f.evidence)
                log.info("Находка %s: %s (%s)", f.severity, f.title, f.evidence)
            self.active[f.rule_id] = f.severity
            self.seen[f.rule_id] = int(now)
            self.carried.discard(f.rule_id)
        for rule_id in set(self.active) - {f.rule_id for f in findings}:
            if self._unsure(rule_id, now):
                continue
            self.out(f"\n[{stamp}] Прошло: {rule_id}")
            # Время — когда находку видели в последний раз, а не когда заметили, что её нет:
            # между этими моментами компьютер мог быть выключен.
            self.history.log_finding(self.seen.pop(rule_id), rule_id, "ok", "прошло", "")
            log.info("Находка прошла: %s", rule_id)
            del self.active[rule_id]
            self.carried.discard(rule_id)

    def loop(self, stop: threading.Event | None = None, max_ticks: int | None = None) -> None:
        stop = stop or threading.Event()
        ticks = 0
        next_at = time.monotonic()
        while not stop.is_set():
            if time.monotonic() >= next_at:
                try:
                    self.step()
                except Exception:
                    log.exception("Сбой в фоновом цикле, продолжаю")
                ticks += 1
                if max_ticks is not None and ticks >= max_ticks:
                    break
                next_at += self.interval
                if next_at <= time.monotonic():  # компьютер спал или замер затянулся —
                    next_at = time.monotonic() + self.interval  # пропущенное не догоняем
            # Ждём следующего замера; wake() будит раньше — пересчитать находки или выйти.
            if self._wake.wait(max(0.0, next_at - time.monotonic())):
                self._wake.clear()
                if stop.is_set():
                    break
                try:
                    self.refresh_findings()
                except Exception:
                    log.exception("Находки не пересчитаны")

    def close(self) -> None:
        self.sampler.close()
        self.history.close()


def run(interval: float = 60) -> int:
    try:
        lock = SingleInstance(app_dir() / "run.lock")
    except OSError:
        print("Pulsr уже работает в фоне — второй раз запускать не нужно.")
        return 2
    _lower_priority()
    runner = Runner(interval=interval)
    if runner.rules.warning:
        print(runner.rules.warning)
    print(
        "Pulsr наблюдает за компьютером: замер раз в "
        f"{interval:g} с. Остановить — Ctrl+C.\nИстория: {runner.history.path}"
    )
    try:
        runner.loop()
    except KeyboardInterrupt:
        print("\nОстановлено.")
    finally:
        runner.close()
        lock.release()
    return 0


def _battery_state() -> dict | None:
    """Ёмкость батареи ноутбука (только чтение у самой батареи). Нет батареи — None."""
    from pulsr.sources.base import Unavailable
    from pulsr.sources.battery import read_battery

    try:
        b = read_battery()
    except (Unavailable, OSError) as e:
        log.debug("Батарея: %s", e)
        return None
    if not b.design_mwh or not b.full_mwh:
        return None
    return {"design_mwh": b.design_mwh, "full_mwh": b.full_mwh, "cycles": b.cycles}
