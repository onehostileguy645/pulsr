"""Главное окно Pulsr.

Четыре вкладки: «Обзор» (живые показания раз в секунду и находки), «История» (графики за
24 часа и 7 дней), «Журнал» (сбои Windows), «Помощь» (вопросы и словарик). У каждого
термина — значок «i» с объяснением простыми словами. Пока окно свёрнуто, живой замер спит.
Фоновое наблюдение (Runner, раз в минуту, пишет историю) работает в этом же процессе,
если оно не запущено отдельно автозапуском.
"""

from __future__ import annotations

import logging
import math
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from importlib import resources
from pathlib import Path

from pulsr import dashboard, i18n, settings
from pulsr.gui import theme
from pulsr.gui.texts import Texts, num
from pulsr.gui.widgets import (
    Box,
    Button,
    Chart,
    Dropdown,
    InfoButton,
    ListCard,
    MetricCard,
    Segmented,
    Switch,
    Tabs,
    Tooltip,
    attach_tooltip,
    dot,
    info_icon,
    round_rect,
    same_width,
)
from pulsr.history import History
from pulsr.live import LiveSampler, LiveThread
from pulsr.rules_config import load_rules

log = logging.getLogger(__name__)

AUTHOR = "lavitahor"
DONATE_URL = "https://boosty.to/grazox/donate"
UPDATE_TICK_MS = 5 * 60_000  # как часто окно спрашивает себя «не пора ли проверить сайт?»
UPDATE_SLACK_S = 90  # проверить чуть раньше срока, чтобы не пропустить тик на секунды
OPEN_CHECK_AGE = 5 * 60  # человек открыл окно, а проверка была дольше 5 мин назад — сейчас

TITLE = "Pulsr"
LIVE_MS = 1000
DB_MS = 15_000
CHARTS_MS = 60_000
PAGES = ("overview", "history", "journal", "care", "settings", "help")
CARE_EVERY = 600  # «Порядок» пересчитывается не чаще раза в 10 минут

# Кнопки в находках: открыть нужное окно Windows. Сами они ничего не меняют.
ACTIONS = {
    "cpu_temp_idle": ("taskmgr",),
    "cpu_temp_load": ("taskmgr",),
    "throttling": ("taskmgr",),
    "ram": ("taskmgr",),
    "disk_free": ("storage",),
    "events:bsod": ("update",),
    "events:gpu": ("update",),
}
CHATS = (
    ("ChatGPT", "https://chatgpt.com/"),
    ("Claude", "https://claude.ai/new"),
    ("Gemini", "https://gemini.google.com/app"),
)


SETTINGS_PAGES = {
    "update": "ms-settings:windowsupdate",
    "network": "ms-settings:network-status",
    "startup": "ms-settings:startupapps",
}
FOLDERS = {
    "downloads": lambda: str(Path.home() / "Downloads"),
    "bin": lambda: "shell:RecycleBinFolder",
    "temp": lambda: os.environ.get("TEMP", str(Path.home())),
}


def actions_for(rule_id: str) -> tuple[str, ...]:
    if rule_id in ACTIONS:
        return ACTIONS[rule_id]
    return ACTIONS.get(rule_id.split(":")[0], ())


def run_action(kind: str) -> None:
    """Открыть окно Windows. Только открыть — решать и нажимать будет человек."""
    try:
        if kind == "taskmgr":
            system = os.environ.get("SystemRoot", r"C:\Windows")
            subprocess.Popen([os.path.join(system, "System32", "Taskmgr.exe")])
        elif kind == "storage":
            os.startfile("ms-settings:storagesense")  # noqa: S606 — адрес Параметров Windows
        elif kind in SETTINGS_PAGES:
            os.startfile(SETTINGS_PAGES[kind])  # noqa: S606 — адрес Параметров Windows
        elif kind in FOLDERS:
            os.startfile(FOLDERS[kind]())  # noqa: S606 — открыть папку в Проводнике
    except OSError:
        log.exception("Не удалось открыть %s", kind)


# ---------- плашки обзора ----------


class StatusBox(Box):
    def __init__(self, master, pal, fonts, scale, texts: Texts):
        super().__init__(master, pal, fonts, scale)
        self.t = texts
        self.status = "empty"
        self.checked: float | None = None
        self.live = True
        self.counts = {"red": 0, "yellow": 0}

    def set(self, status, checked, live, counts) -> None:
        state = (status, self.t.ago(checked), live, tuple(counts.items()))
        if getattr(self, "_last", None) == state:
            return
        self._last = state
        self.status, self.checked, self.live, self.counts = status, checked, live, counts
        self.fill = {
            "ok": self.pal.ok_soft,
            "yellow": self.pal.warn_soft,
            "red": self.pal.crit_soft,
        }.get(status, self.pal.surface)
        self.redraw()

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(22)
        level = {"ok": "ok", "yellow": "yellow", "red": "red"}.get(self.status, "none")
        color = p.level(level)
        r = px(26)
        cx, cy = pad + r, pad + r
        dot(self, cx, cy, r, color)
        glyph = {"ok": "✓", "yellow": "!", "red": "!", "stale": "…", "empty": "…"}.get(
            self.status, "…"
        )
        self.create_text(cx, cy, text=glyph, font=f.title(20), fill="#ffffff")
        if self.status in ("stale", "empty"):
            title, sub = self.t.pair(f"app.{self.status}")
        else:
            title, sub = self.t.pair(f"status.{self.status}")
        x = cx + r + px(18)
        right_w = px(190)
        item = self.create_text(x, pad - px(2), text=title, font=f.title(20), fill=p.text,
                                anchor="nw", width=w - x - right_w - px(30))  # fmt: skip
        box = self.bbox(item)
        y = box[3]
        info_icon(self, box[2] + px(10), (box[1] + box[3]) / 2, self.t("app.info.status"))
        y = self.text(x, y + px(2), sub, f.body(10), fill=p.muted, width=w - x - right_w)
        # справа: «в реальном времени» и время последней проверки
        live_dot = p.ok if self.live else p.faint
        word = self.t("app.live") if self.live else self.t("app.paused")
        t = self.create_text(
            w - pad, pad + px(4), text=word, anchor="ne", font=f.small(9), fill=p.muted
        )
        bx = self.bbox(t)
        rr = px(4)
        dy = (bx[1] + bx[3]) / 2
        dot(self, bx[0] - px(10), dy, rr, live_dot)
        if self.checked:
            self.create_text(
                w - pad,
                bx[3] + px(4),
                text=self.t("checked", ago=self.t.ago(self.checked)),
                anchor="ne",
                font=f.small(9),
                fill=p.muted,
            )
        return max(y, cy + r)


class SettingsCard(Box):
    """Карточка настроек: в каждой строке слева название и пояснение, справа — переключатель,
    список или кнопка. Строки разделены тонкой линией."""

    def __init__(self, master, pal, fonts, scale, title: str):
        super().__init__(master, pal, fonts, scale)
        self.title = title
        self.rows: list[tuple[str, str, tk.Widget | None]] = []

    def add(self, name: str, hint: str, widget: tk.Widget | None = None) -> None:
        self.rows.append((name, hint, widget))

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(22)
        y = self.text(pad, pad - px(2), self.title, f.heading(12))
        for i, (name, hint, widget) in enumerate(self.rows):
            y += px(14)
            if i:
                self.create_line(pad, y, w - pad, y, fill=p.border)
                y += px(14)
            ww = int(widget.winfo_reqwidth()) if widget is not None else 0
            text_w = max(px(160), w - 2 * pad - ww - px(24))
            top = y
            y = self.text(pad, y, name, f.body(11), width=text_w)
            if hint:
                y = self.text(pad, y + px(3), hint, f.small(9), fill=p.muted, width=text_w)
            if widget is not None:
                wh = int(widget.winfo_reqheight())
                cy = top + max(wh, y - top) / 2
                self.create_window(w - pad, cy, window=widget, anchor="e")
                y = max(y, top + wh)
        return y


class PcCard(Box):
    """«Этот компьютер»: короткая таблица «что — какое» и кнопка «Скопировать» у заголовка."""

    def __init__(self, master, pal, fonts, scale, title: str, rows: list[tuple[str, str]], button):
        super().__init__(master, pal, fonts, scale)
        self.title, self.rows, self.button = title, rows, button

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(22)
        y = self.text(pad, pad - px(2), self.title, f.heading(12))
        self.create_window(w - pad, pad - px(6), window=self.button, anchor="ne")
        y = max(y, pad - px(6) + self.button.winfo_reqheight() - px(4))
        from tkinter import font as tkfont

        measure = tkfont.Font(font=f.small(10)).measure
        label_w = max((measure(name) for name, _ in self.rows), default=0) + px(18)
        for name, value in self.rows:
            top = y + px(10)
            self.text(pad, top + px(1), name, f.small(10), fill=p.muted)
            y = self.text(pad + label_w, top, value, f.body(10), width=w - 2 * pad - label_w)
        return y


class FindingBox(Box):
    """Находка: цвет, заголовок, объяснение; по щелчку — шаги «что сделать»."""

    def __init__(self, master, pal, fonts, scale, texts, finding: dict, expanded: bool, toggle):
        super().__init__(master, pal, fonts, scale)
        self.t, self.f_data, self.expanded = texts, finding, expanded
        self.configure(cursor="hand2")
        self.bind("<Button-1>", lambda e: toggle(finding["rule_id"]))
        self.action_buttons = [
            Button(
                self,
                pal,
                fonts,
                scale,
                texts(f"app.actions.{kind}"),
                lambda kind=kind: run_action(kind),
                bg=pal.surface,
            )  # fmt: skip
            for kind in actions_for(finding["rule_id"])
        ]

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        d = self.f_data
        pad = px(20)
        level = d["severity"]
        r = px(6)
        dot(self, pad + r, pad + px(5) + r, r, p.level(level))
        x = pad + 2 * r + px(12)
        more = self.t("app.findings.less") if self.expanded else self.t("app.findings.more")
        self.create_text(
            w - pad, pad + px(2), text=more, anchor="ne", font=f.small(9), fill=p.accent
        )
        y = self.text(x, pad, d["title"], f.heading(11), width=w - x - pad - px(80))
        y = self.text(x, y + px(4), d["explanation"], f.body(10), fill=p.muted, width=w - x - pad)
        if self.expanded and d.get("check_first"):
            y = self.text(x, y + px(12), self.t("app.findings.steps"), f.heading(10))
            for i, step in enumerate(d["check_first"], 1):
                self.text(x, y + px(6), f"{i}.", f.body(10), fill=p.muted)
                y = self.text(x + px(22), y + px(6), step, f.body(10), width=w - x - pad - px(22))
            bx = x
            for button in self.action_buttons:
                self.create_window(bx, y + px(12), window=button, anchor="nw")
                bx += int(button["width"]) + px(10)
            if self.action_buttons:
                y += px(12) + int(self.action_buttons[0]["height"])
            if d.get("evidence"):
                y = self.text(
                    x,
                    y + px(12),
                    self.t("app.findings.details", v=d["evidence"]),
                    f.small(9),
                    fill=p.faint,
                    width=w - x - pad,
                )
        return y


def event_time(iso: object) -> str:
    """Время события по часам этого компьютера: в истории оно хранится по Гринвичу (UTC)."""
    try:
        return datetime.fromisoformat(str(iso)).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ""


class EventBox(Box):
    def __init__(self, master, pal, fonts, scale, texts, cat: dict, expanded: bool, toggle):
        super().__init__(master, pal, fonts, scale)
        self.t, self.cat, self.expanded = texts, cat, expanded
        if cat["total"]:
            self.configure(cursor="hand2")
            self.bind("<Button-1>", lambda e: toggle(cat["id"]))

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        c = self.cat
        pad = px(20)
        title, explain = self.t.pair(f"events.categories.{c['id']}")
        level = c.get("level") or ("yellow" if c["total"] else "ok")
        r = px(5)
        dot(self, pad + r, pad + px(6) + r, r, p.level(level))
        x = pad + 2 * r + px(12)
        count = self.t.plural("times", c["total"]) if c["total"] else self.t("events.none")
        self.create_text(
            w - pad,
            pad + px(1),
            text=count,
            anchor="ne",
            font=f.body(10),
            fill=p.text if c["total"] else p.faint,
        )
        item = self.create_text(x, pad, text=title, font=f.heading(11), fill=p.text, anchor="nw",
                                width=w - x - pad - px(120))  # fmt: skip
        box = self.bbox(item)
        y = box[3]
        info_icon(self, box[2] + px(8), (box[1] + box[3]) / 2, explain)
        if c["total"]:
            y = self.text(x, y + px(4), explain, f.body(10), fill=p.muted, width=w - x - pad)
        if self.expanded:
            for g in c["groups"][:12]:
                line = self.t(
                    "events.item",
                    subject=self.t.subject(g["subject"]),
                    times=self.t.plural("times", g["count"]),
                    when=event_time(g["last"]),
                )
                y = self.text(x, y + px(8), "• " + line, f.body(10), width=w - x - pad)
                if g.get("example"):
                    y = self.text(
                        x + px(14),
                        y + px(2),
                        f"«{g['example']}»",
                        f.small(9),
                        fill=p.faint,
                        width=w - x - pad - px(14),
                    )
        return y


class AppsBox(Box):
    """«Что сейчас нагружает компьютер»: самые «тяжёлые» программы, как в Диспетчере задач."""

    def __init__(self, master, pal, fonts, scale, texts):
        super().__init__(master, pal, fonts, scale)
        self.t = texts
        self.apps: list = []
        self.button = Button(self, pal, fonts, scale, texts("app.actions.taskmgr"),
                             lambda: run_action("taskmgr"), bg=pal.surface)  # fmt: skip
        self._last = None

    def set(self, apps: list) -> None:
        state = tuple((a.name, round(a.cpu), round(a.memory_mb / 50)) for a in apps)
        if state == self._last:
            return
        self._last = state
        self.apps = apps
        self.redraw()

    def _memory(self, mb: float) -> str:
        if mb >= 1000:
            return f"{num(mb / 1024, 1)} {self.t('app.apps.gb')}"
        return f"{num(mb)} {self.t('app.apps.mb')}"

    def _app_label(self, name: str) -> str:
        if "Antimalware" in name or "Defender" in name:
            return self.t("app.apps.antivirus")
        return name if len(name) <= 44 else name[:43] + "…"

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(20)
        item = self.create_text(pad, pad, text=self.t("app.apps.title"), font=f.heading(11),
                                fill=p.text, anchor="nw")  # fmt: skip
        box = self.bbox(item)
        info_icon(self, box[2] + px(8), (box[1] + box[3]) / 2, self.t("app.info.apps"))
        y = self.text(pad, box[3], self.t("app.apps.hint"), f.small(8), fill=p.muted)
        self.create_window(w - pad, pad - px(6), window=self.button, anchor="ne")
        y = max(y, pad + int(self.button["height"]) - px(6)) + px(10)
        if not self.apps:
            return self.text(pad, y, self.t("app.apps.waiting"), f.body(10), fill=p.faint)
        col_mem, col_cpu = w - pad, w - pad - px(110)
        bar_x1 = col_cpu - px(64)
        bar_x0 = max(pad + px(240), bar_x1 - px(160))
        self.create_text(col_cpu, y, text=self.t("app.apps.cpu"), anchor="ne", font=f.small(8),
                         fill=p.faint)  # fmt: skip
        self.create_text(col_mem, y, text=self.t("app.apps.memory"), anchor="ne",
                         font=f.small(8), fill=p.faint)  # fmt: skip
        y += px(20)
        row = px(28 * f.zoom)
        for i, a in enumerate(self.apps):
            if i:
                self.create_line(pad, y - px(4), w - pad, y - px(4), fill=p.border)
            mid = y + row / 2 - px(4)
            self.create_text(pad, mid, text=self._app_label(a.name), anchor="w", font=f.body(10),
                             fill=p.text)  # fmt: skip
            # полоска «доля процессора»: серая дорожка и синяя часть (100 % = весь процессор)
            if bar_x1 - bar_x0 > px(40):
                r = px(3)
                self.create_line(bar_x0, mid, bar_x1, mid, fill=p.grid, width=2 * r,
                                 capstyle="round")  # fmt: skip
                part = (bar_x1 - bar_x0) * min(1.0, a.cpu / 100)
                if part >= 1:
                    self.create_line(bar_x0, mid, bar_x0 + part, mid, fill=p.series[0],
                                     width=2 * r, capstyle="round")  # fmt: skip
            self.create_text(col_cpu, mid, text=f"{num(a.cpu, 1 if a.cpu < 10 else 0)} %",
                             anchor="e", font=f.body(10), fill=p.text)  # fmt: skip
            self.create_text(col_mem, mid, text=self._memory(a.memory_mb), anchor="e",
                             font=f.body(10), fill=p.muted)  # fmt: skip
            y += row
        return y


def _size(t, size: int, complete: bool = True) -> str:
    text = (f"{num(size / 1024**3, 1)} {t('app.apps.gb')}" if size >= 1000 * 1024**2
            else f"{num(size / 1024**2)} {t('app.apps.mb')}")  # fmt: skip
    return text if complete else t("app.care.at_least", v=text)


class SpaceBox(Box):
    """«Куда делось место»: «Загрузки», корзина, временные файлы — и кнопка открыть."""

    ACTIONS = {"downloads": "downloads", "bin": "bin", "temp": "storage"}

    def __init__(self, master, pal, fonts, scale, texts):
        super().__init__(master, pal, fonts, scale)
        self.t = texts
        self.items: list | None = None
        self.buttons = {
            key: Button(
                self,
                pal,
                fonts,
                scale,
                texts(f"app.care.space.{key}_button"),
                lambda a=action: run_action(a),
                bg=pal.surface,
            )  # fmt: skip
            for key, action in self.ACTIONS.items()
        }

    def set(self, items: list | None) -> None:
        self.items = items
        self.redraw()

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(20)
        if self.items is None:
            return self.text(pad, pad, self.t("app.care.counting"), f.body(10), fill=p.faint)
        y = pad - px(4)
        biggest = max([i.bytes for i in self.items] + [1])
        btn_w = max(int(b["width"]) for b in self.buttons.values())
        for n, item in enumerate(self.items):
            if n:
                self.create_line(pad, y + px(4), w - pad, y + px(4), fill=p.border)
                y += px(16)
            top = y
            text_w = w - 2 * pad - btn_w - px(24)
            y = self.text(pad, y, self.t(f"app.care.space.{item.key}"), f.heading(11))
            size = _size(self.t, item.bytes, item.complete)
            self.create_text(pad + text_w, top, text=size, anchor="ne", font=f.heading(11),
                             fill=p.text)  # fmt: skip
            y = self.text(pad, y + px(2), self.t(f"app.care.space.{item.key}_hint"), f.small(9),
                          fill=p.muted, width=text_w)  # fmt: skip
            y += px(6)
            bh = px(5)
            round_rect(self, pad, y, pad + text_w, y + bh, bh / 2, fill=p.grid, outline="")
            frac = item.bytes / biggest
            if frac > 0.01:
                round_rect(self, pad, y, pad + max(bh, text_w * frac), y + bh, bh / 2,
                           fill=p.series[0], outline="")  # fmt: skip
            y += bh + px(4)
            btn = self.buttons[item.key]
            self.create_window(w - pad, (top + y) / 2, window=btn, anchor="e")
        return y


class StartupBox(Box):
    """«Что запускается вместе с Windows»: сколько включено и список."""

    def __init__(self, master, pal, fonts, scale, texts):
        super().__init__(master, pal, fonts, scale)
        self.t = texts
        self.items: list | None = None
        self.button = Button(self, pal, fonts, scale, texts("app.care.startup.button"),
                             lambda: run_action("startup"), bg=pal.surface)  # fmt: skip

    def set(self, items: list | None) -> None:
        self.items = items
        self.redraw()

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(20)
        self.create_window(w - pad, pad - px(6), window=self.button, anchor="ne")
        if self.items is None:
            return self.text(pad, pad, self.t("app.care.counting"), f.body(10), fill=p.faint)
        on = [i for i in self.items if i.enabled]
        head = (self.t("app.care.startup.count", n=self.t.plural("programs", len(on))) if on
                else self.t("app.care.startup.none"))  # fmt: skip
        y = self.text(pad, pad, head, f.heading(11), width=w - 3 * pad - int(self.button["width"]))
        advice = "many" if len(on) >= 6 else "few"
        y = self.text(pad, y + px(2), self.t(f"app.care.startup.{advice}"), f.small(9),
                      fill=p.muted, width=w - 3 * pad - int(self.button["width"]))  # fmt: skip
        y = max(y, pad + int(self.button["height"]) - px(6)) + px(10)
        for item in self.items:
            self.create_line(pad, y, w - pad, y, fill=p.border)
            mid = y + px(14 * f.zoom)
            r = px(4)
            color = p.ok if item.enabled else p.faint
            dot(self, pad + r, mid, r, color)
            self.create_text(pad + px(16), mid, text=item.name, anchor="w", font=f.body(10),
                             fill=p.text if item.enabled else p.muted)  # fmt: skip
            word = self.t("app.care.startup.on" if item.enabled else "app.care.startup.off")
            self.create_text(w - pad, mid, text=word, anchor="e", font=f.small(9), fill=p.muted)
            y += px(28 * f.zoom)
        return y


class UpdateBox(Box):
    """«Есть новая версия» — с кнопкой, которая открывает страницу загрузки в браузере."""

    def __init__(self, master, pal, fonts, scale, texts, info, apply_now=None):
        super().__init__(master, pal, fonts, scale)
        self.t, self.info, self.ready = texts, info, apply_now is not None
        self.fill = pal.ok_soft
        if self.ready:  # уже скачано и проверено — одна кнопка, всё остальное сделает программа
            label, action = texts("app.update.apply"), apply_now
        else:
            label, action = texts("app.update.button"), lambda: webbrowser.open(info.page)
        self.button = Button(self, pal, fonts, scale, label, action, primary=True,
                             bg=pal.ok_soft)  # fmt: skip

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(20)
        text_w = w - 3 * pad - int(self.button["width"])
        y = self.text(pad, pad - px(4), self.t("app.update.title", v=self.info.version),
                      f.heading(12), width=text_w)  # fmt: skip
        note = self.info.notes.get(self.t.lang) or self.info.notes.get("ru") or ""
        hint = self.t("app.update.ready_hint" if self.ready else "app.update.hint")
        hint += f" {note}" if note else ""
        y = self.text(pad, y + px(2), hint, f.small(9), fill=p.muted, width=text_w)
        self.create_window(w - pad, pad - px(6), window=self.button, anchor="ne")
        return max(y, pad + int(self.button["height"]) - px(6))


class HelpBox(Box):
    """Вопрос и ответ (или словарик: термин — объяснение) на вкладке «Помощь»."""

    def __init__(self, master, pal, fonts, scale, pairs, compact: bool = False):
        super().__init__(master, pal, fonts, scale)
        self.pairs, self.compact = pairs, compact

    def draw(self, w: int) -> float:
        p, f, px = self.pal, self.fonts, self.px
        pad = px(20)
        y = pad - px(4)
        for i, (head, text) in enumerate(self.pairs):
            if i:
                y += px(10 if self.compact else 14)
            y = self.text(pad, y, head, f.heading(11), width=w - 2 * pad)
            y = self.text(pad, y + px(3), text, f.body(10), fill=p.muted, width=w - 2 * pad)
        return y


class LanguagePicker(tk.Frame):
    """Первый запуск: выбор языка крупными кнопками поверх окна."""

    def __init__(self, master, pal, fonts, scale, on_pick):
        super().__init__(master, bg=pal.bg)
        px = lambda v: round(v * scale)  # noqa: E731
        box = tk.Frame(self, bg=pal.bg)
        box.place(relx=0.5, rely=0.42, anchor="center")
        tk.Label(box, text="Pulsr", font=fonts.title(26), bg=pal.bg, fg=pal.text).pack()
        tk.Label(box, text=i18n.CHOOSE, font=fonts.body(12), bg=pal.bg, fg=pal.muted,
                 justify="center").pack(pady=(px(8), px(24)))  # fmt: skip
        grid = tk.Frame(box, bg=pal.bg)
        grid.pack()
        buttons = []
        for i, code in enumerate(i18n.PICK_ORDER):
            btn = Button(grid, pal, fonts, scale, i18n.NAMES[code],
                         lambda code=code: on_pick(code), primary=True)  # fmt: skip
            btn.grid(row=i // 3, column=i % 3, padx=px(6), pady=px(6))
            buttons.append(btn)
        same_width(buttons, px(28))
        tk.Label(box, text=i18n.CHANGE_LATER, font=fonts.small(9), bg=pal.bg, fg=pal.faint,
                 justify="center").pack(pady=(px(24), 0))  # fmt: skip


class ReportDialog(tk.Toplevel):
    """Отчёт скопирован: что делать дальше и кнопки, открывающие чаты с ИИ."""

    def __init__(self, master, pal, fonts, scale, texts):
        super().__init__(master, bg=pal.bg)
        px = lambda v: round(v * scale)  # noqa: E731
        self.title(texts("app.report.dialog_title"))
        self.resizable(False, False)
        self.transient(master)
        _set_icon(self)
        frame = tk.Frame(self, bg=pal.bg)
        frame.pack(padx=px(28), pady=px(24))
        tk.Label(frame, text="✓ " + texts("app.report.dialog_title"), font=fonts.title(16),
                 bg=pal.bg, fg=pal.text).pack(anchor="w")  # fmt: skip
        tk.Label(frame, text=texts("app.report.dialog_text"), font=fonts.body(10), bg=pal.bg,
                 fg=pal.muted, justify="left", wraplength=px(440)).pack(
            anchor="w", pady=(px(10), px(18))
        )  # fmt: skip
        row = tk.Frame(frame, bg=pal.bg)
        row.pack(fill="x")
        for name, url in CHATS:
            Button(row, pal, fonts, scale, name, lambda url=url: self._open(url),
                   primary=True).pack(side="left", padx=(0, px(10)))  # fmt: skip
        Button(row, pal, fonts, scale, texts("app.report.close"), self.destroy).pack(side="right")
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_reqwidth()) // 2
        y = master.winfo_rooty() + max(0, (master.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        try:
            theme.style_title_bar(_hwnd(self), pal.dark)
        except Exception:
            pass
        self.lift()
        self.focus_force()

    def _open(self, url: str) -> None:
        webbrowser.open(url)  # открывает только сайт; отчёт вставляет сам человек
        self.destroy()


class UpdateToast(tk.Frame):
    """Карточка справа внизу окна: «Есть обновление» и кнопки «Обновить» / «Позже».
    Выезжает снизу и уезжает обратно плавно."""

    ANIM_S = 0.25

    def __init__(self, master, pal, fonts, scale, texts, version, on_update, on_later):
        super().__init__(master, bg=pal.accent, padx=1, pady=1)  # тонкая рамка
        px = lambda v: round(v * scale)  # noqa: E731
        self.px = px
        inner = tk.Frame(self, bg=pal.surface, padx=px(18), pady=px(14))
        inner.pack(fill="both", expand=True)
        top = tk.Frame(inner, bg=pal.surface)
        top.pack(fill="x")
        tk.Label(top, text="↑  " + texts("app.update.toast_title", v=version),
                 font=fonts.heading(11), bg=pal.surface, fg=pal.text).pack(side="left")  # fmt: skip
        close = tk.Label(top, text="✕", font=fonts.body(10), bg=pal.surface, fg=pal.faint,
                         cursor="hand2")  # fmt: skip
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: on_later())
        tk.Label(inner, text=texts("app.update.toast_text"), font=fonts.small(9),
                 bg=pal.surface, fg=pal.muted, justify="left",
                 wraplength=px(300)).pack(anchor="w", pady=(px(6), px(12)))  # fmt: skip
        row = tk.Frame(inner, bg=pal.surface)
        row.pack(fill="x")
        Button(row, pal, fonts, scale, texts("app.update.apply"), on_update, primary=True,
               bg=pal.surface).pack(side="left")  # fmt: skip
        Button(row, pal, fonts, scale, texts("app.update.later"), on_later,
               bg=pal.surface).pack(side="left", padx=(px(8), 0))  # fmt: skip
        self.margin = px(18)

    def _place(self, offset: int) -> None:
        self.place(relx=1.0, rely=1.0, x=-self.margin, y=offset, anchor="se")

    def slide_in(self) -> None:
        self.update_idletasks()
        h = self.winfo_reqheight() + self.margin
        self._animate(h, -self.margin)

    def slide_out(self) -> None:
        h = self.winfo_height() + self.margin
        self._animate(-self.margin, h, done=self.destroy)

    def _animate(self, start: int, end: int, done=None) -> None:
        t0 = time.monotonic()
        self.lift()

        def frame():
            if not self.winfo_exists():
                return
            k = min(1.0, (time.monotonic() - t0) / self.ANIM_S)
            e = 1 - (1 - k) ** 3  # быстро в начале, мягко в конце
            self._place(round(start + (end - start) * e))
            if k < 1:
                self.after(10, frame)
            elif done:
                done()

        frame()


class WhatsNewDialog(tk.Toplevel):
    """Маленькое окошко после обновления: номер версии и что в ней нового."""

    def __init__(self, master, pal, fonts, scale, texts, version: str):
        from pulsr.whatsnew import items

        super().__init__(master, bg=pal.bg)
        px = lambda v: round(v * scale)  # noqa: E731
        self.title(texts("app.whatsnew.title", v=version))
        self.resizable(False, False)
        self.transient(master)
        _set_icon(self)
        frame = tk.Frame(self, bg=pal.bg)
        frame.pack(padx=px(28), pady=px(22))
        tk.Label(frame, text="✨ " + texts("app.whatsnew.title", v=version), font=fonts.title(15),
                 bg=pal.bg, fg=pal.text).pack(anchor="w")  # fmt: skip
        tk.Label(frame, text=texts("app.whatsnew.sub"), font=fonts.body(10), bg=pal.bg,
                 fg=pal.muted).pack(anchor="w", pady=(px(4), px(12)))  # fmt: skip
        for line in texts.safe(items(version, texts.lang)):
            row = tk.Frame(frame, bg=pal.bg)
            row.pack(fill="x", pady=(0, px(6)))
            tk.Label(row, text="•", font=fonts.body(11), bg=pal.bg, fg=pal.ok).pack(
                side="left", anchor="n", padx=(0, px(8)))  # fmt: skip
            tk.Label(row, text=line, font=fonts.body(10), bg=pal.bg, fg=pal.text,
                     justify="left", wraplength=px(400)).pack(side="left", anchor="w")  # fmt: skip
        Button(frame, pal, fonts, scale, texts("app.whatsnew.ok"), self.close,
               primary=True).pack(anchor="e", pady=(px(12), 0))  # fmt: skip
        self.bind("<Escape>", lambda e: self.close())
        self.bind("<Return>", lambda e: self.close())
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_reqwidth()) // 2
        y = master.winfo_rooty() + max(0, (master.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        try:
            theme.style_title_bar(_hwnd(self), pal.dark)
        except Exception:
            pass
        self._fade(0.0)
        self.lift()
        self.focus_force()

    def _fade(self, a: float) -> None:
        """Мягкое появление за ~0.2 с."""
        try:
            self.attributes("-alpha", min(1.0, a))
        except tk.TclError:
            return
        if a < 1.0:
            self.after(15, lambda: self._fade(a + 0.08))

    def close(self) -> None:
        self.destroy()


# ---------- прокручиваемая страница ----------


class Page(tk.Frame):
    """Страница с плавной прокруткой. Содержимое кладётся в self.body.

    Колесо и тачпад двигают цель на пиксели; страница догоняет цель по времени, а не по
    кадрам: путь за кадр = остаток × (1 − e^(−dt/TAU)). TAU подобрано так, чтобы движение
    от одного щелчка колеса ещё шло, когда приходит следующий, — прокрутка идёт непрерывно,
    без остановок «шаг-пауза-шаг». Позиция хранится дробной, поэтому хвост не «залипает»
    на округлении до пикселя.
    """

    FRAME_MS = 7
    TAU = 0.10  # с: чем больше, тем мягче и «длиннее» движение
    MIN_SPEED = 600  # пикселей в секунду: хвост не тянется бесконечно

    def __init__(self, master, pal, scale: float = 1.0):
        super().__init__(master, bg=pal.bg)
        self.s = scale
        self.canvas = tk.Canvas(self, bg=pal.bg, highlightthickness=0, bd=0, yscrollincrement=1)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=pal.bg)
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", self._fit)
        self.body.bind("<Configure>", lambda e: self._update_region())
        self._target: float | None = None
        self._pos = 0.0
        self._last_t = 0.0
        self._anim = None

    def _fit(self, e) -> None:
        self.canvas.itemconfigure(self._win, width=e.width)
        self._update_region()

    def _update_region(self) -> None:
        h = max(self.body.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))

    def _top(self) -> int:
        return round(self.canvas.canvasy(0))

    def _limit(self) -> int:
        return max(0, self.body.winfo_reqheight() - self.canvas.winfo_height())

    def scroll(self, units: int) -> None:
        """Прокрутка на «строки» (стрелки клавиатуры, старые вызовы)."""
        self.scroll_pixels(units * 60 * self.s)

    def scroll_wheel(self, delta: int) -> None:
        # одна «защёлка» колеса (120) ≈ 130 пикселей; тачпад шлёт маленькие доли — плавно
        self.scroll_pixels(-delta / 120 * 130 * self.s)

    def page(self, direction: int) -> None:
        self.scroll_pixels(direction * self.canvas.winfo_height() * 0.85)

    def to_edge(self, end: bool) -> None:
        self._target = float(self._limit() if end else 0)
        self._start()

    def scroll_pixels(self, dy: float) -> None:
        if self._limit() <= 0:
            return
        base = self._target if self._target is not None else self._top()
        self._target = max(0.0, min(float(self._limit()), base + dy))
        self._start()

    def _start(self) -> None:
        if self._anim is None:
            self._pos = float(self._top())
            self._last_t = time.monotonic() - self.FRAME_MS / 1000
            self._step()

    def _step(self) -> None:
        self._anim = None
        if self._target is None:
            return
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last_t))
        self._last_t = now
        diff = self._target - self._pos
        if abs(diff) < 0.5:
            self._finish()
            return
        move = diff * (1 - math.exp(-dt / self.TAU))
        floor = min(abs(diff), self.MIN_SPEED * self.s * dt)
        if abs(move) < floor:
            move = math.copysign(floor, diff)
        self._pos += move
        top = self._top()
        shift = round(self._pos) - top
        if shift:
            self.canvas.yview_scroll(shift, "units")
            if self._top() == top:  # упёрлись в край
                self._target = None
                return
        self._anim = self.after(self.FRAME_MS, self._step)

    def _finish(self) -> None:
        shift = round(self._target) - self._top()
        if shift:
            self.canvas.yview_scroll(shift, "units")
        self._target = None

    def reset(self) -> None:
        if self._anim is not None:
            self.after_cancel(self._anim)
        self._anim, self._target = None, None
        self.canvas.yview_moveto(0)


# ---------- окно ----------


class App:
    def __init__(
        self,
        root: tk.Tk,
        db_path: Path | None = None,
        live_factory=LiveSampler,
        observe: bool = True,
        lang: str | None = None,
        start_hidden: bool = False,
        tray: bool = True,
    ) -> None:
        self.root = root
        self.t = Texts(lang or i18n.current_language())
        self.theme_mode = settings.theme()
        self.pal = theme.current_palette(self.theme_mode)
        self._families = set(_families(root))
        self.fonts = theme.make_fonts(self._families, _zoom(), self.t.lang)
        self.s = root.winfo_fpixels("1i") / 96
        self._last_scroll = 0.0
        self.history = History(db_path)
        self.rules = load_rules()
        self.expanded_findings: set[str] = set()
        self.expanded_events: set[str] = set()
        self.period = "24h"
        self.page = "overview"
        self.status: dict = {"status": "empty", "cards": []}
        self.board_fake = False
        self._closing = False
        self._report_busy = False
        self._calls: queue.Queue = queue.Queue()  # результаты фоновых потоков для окна
        self.background_on: bool | None = None
        self.tray = None
        self._tray_level = "ok"
        self.hidden = False
        self._zoomed = False  # окно было развёрнуто на весь экран
        self._fallback_job: str | None = None  # отсчёт до тихого обновления

        root.title(TITLE)
        root.configure(bg=self.pal.bg)
        self._fit_to_screen()
        _set_icon(root)
        root.report_callback_exception = self._tk_error
        root.update_idletasks()
        self._style_title_bar()

        self._build()
        self.live = LiveThread(live_factory)
        self.live.start()
        self.observer = _Observer(db_path) if observe else None

        root.bind("<Unmap>", lambda e: self._visibility(False) if e.widget is root else None)
        root.bind("<Unmap>", lambda e: self._on_unmap() if e.widget is root else None, add="+")
        root.bind("<Map>", lambda e: self._visibility(True) if e.widget is root else None)
        root.bind_all("<MouseWheel>", self._wheel)
        for key, action in (
            ("<Prior>", lambda pg: pg.page(-1)),
            ("<Next>", lambda pg: pg.page(1)),
            ("<Up>", lambda pg: pg.scroll(-1)),
            ("<Down>", lambda pg: pg.scroll(1)),
            ("<Home>", lambda pg: pg.to_edge(False)),
            ("<End>", lambda pg: pg.to_edge(True)),
        ):
            root.bind(key, lambda e, a=action: self._key_scroll(e, a))
        # Щелчок мимо значка «i» или Esc закрывают подсказку (щелчок по «i» сюда не доходит).
        root.bind_all("<Button-1>", _hide_tooltip_unless_info, add="+")
        root.bind_all("<Escape>", lambda e: Tooltip.hide(), add="+")
        root.bind_all("<Escape>", lambda e: self._escape(), add="+")
        for i, key in enumerate(PAGES, start=1):  # Ctrl+1…6 — вкладки
            root.bind_all(f"<Control-Key-{i}>", lambda e, k=key: self.show_page(k))
        root.bind_all("<F5>", lambda e: self._refresh_all())
        root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        if tray:
            self._start_tray()
        self.hidden = bool(start_hidden and self.tray)
        if self.hidden:
            root.withdraw()
        self._visibility(not self.hidden)
        self._refresh_db()
        self._tick_live()
        self._drain_calls()
        self.root.after(60_000, self._weekly_check)
        self.root.after(30_000, self._update_check)
        self._update_busy = False
        self._whatsnew_pending = bool(settings.get("just_updated"))
        self.root.after(5_000, self._greet_update)
        self._start_background_check()
        last = settings.get("page")
        if last in PAGES and last != "overview" and lang is None:
            self.root.after(0, lambda: self.show_page(last))
        if not self.hidden and lang is None and not i18n.language_chosen():
            self._ask_language()

    def _fit_to_screen(self) -> None:
        """Окно не больше рабочей области экрана: на ноутбуке 1366×768 с масштабом 125 %
        обычные 1080×780 просто не помещаются."""
        want_w, want_h = self.px(1080), self.px(780)
        area = _work_area() or (0, 0, self.root.winfo_screenwidth(),
                                self.root.winfo_screenheight() - self.px(48))  # fmt: skip
        left, top, right, bottom = area
        aw, ah = right - left, bottom - top
        w, h = min(want_w, int(aw * 0.94)), min(want_h, int(ah * 0.92))
        x, y = left + (aw - w) // 2, top + max(0, (ah - h) // 3)
        self.root.minsize(min(self.px(680), w), min(self.px(460), h))
        saved = settings.get("window")
        zoomed = False
        try:  # размер и место с прошлого раза — если окно целиком на нынешнем экране
            sw, sh, sx, sy, zoomed = saved
            sw, sh, sx, sy = int(sw), int(sh), int(sx), int(sy)
            if (sw >= self.px(500) and sh >= self.px(360) and sx >= left - 8 and sy >= top - 8
                    and sx + sw <= right + 8 and sy + sh <= bottom + 8):  # fmt: skip
                w, h, x, y = sw, sh, sx, sy
        except (TypeError, ValueError):
            zoomed = False
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self._zoomed = bool(zoomed)
        if zoomed:
            self.root.after(50, self._restore_zoom)

    def _restore_zoom(self) -> None:
        """Развернуть, как в прошлый раз. Спрятанное окно не трогаем: Tk показал бы его."""
        if not self.hidden:
            self.root.state("zoomed")

    def _on_screen(self) -> bool:
        """Окно открыто: обычное или развёрнутое (не свёрнуто и не спрятано в значок)."""
        return self.root.state() in ("normal", "zoomed")

    def _note_zoom(self) -> None:
        """Запомнить, развёрнуто ли окно: когда его прячут, Tk об этом забывает."""
        if self._on_screen():
            self._zoomed = self.root.state() == "zoomed"

    def _remember_window(self) -> None:
        """Запомнить размер, место и открытую вкладку — в следующий раз окно будет таким же."""
        try:
            state = self.root.state()
            if state not in ("normal", "zoomed"):
                return
            zoomed = state == "zoomed"
            if zoomed:  # у развёрнутого окна запоминаем только сам факт
                old = settings.get("window") or [0, 0, 0, 0, False]
                settings.put("window", [*old[:4], True])
            else:
                geo = [self.root.winfo_width(), self.root.winfo_height(),
                       self.root.winfo_x(), self.root.winfo_y(), False]  # fmt: skip
                settings.put("window", geo)
            settings.put("page", self.page)
        except (tk.TclError, OSError, ValueError):
            pass

    # ----- язык -----

    def _ask_language(self) -> None:
        """Первый запуск: крупно три языка. Потом язык меняется вверху окна."""
        picker = LanguagePicker(self.root, self.pal, self.fonts, self.s, self._picked_language)
        picker.place(relx=0, rely=0, relwidth=1, relheight=1)
        picker.lift()

    def _picked_language(self, lang: str) -> None:
        settings.put("lang", lang)
        self._set_lang(lang)

    def _set_lang(self, lang: str) -> None:
        if lang == self.t.lang and i18n.language_chosen():
            for w in self.root.winfo_children():
                if isinstance(w, LanguagePicker):
                    w.destroy()
            return
        settings.put("lang", lang)
        self.t = Texts(lang)
        self.fonts = theme.make_fonts(self._families, _zoom(), lang)
        if self.tray is not None:
            self.tray.menu.update(
                {"open": self.t("app.tray.open"), "quit": self.t("app.tray.quit")}
            )
        self._rebuild()
        if self.observer is not None:
            self.observer.refresh()  # находки перепишутся на новом языке за пару секунд

    def _style_title_bar(self) -> None:
        try:
            theme.style_title_bar(_hwnd(self.root), self.pal.dark)
        except Exception:
            log.debug("Заголовок окна не перекрашен", exc_info=True)

    # ----- значок возле часов -----

    def _start_tray(self) -> None:
        from pulsr.gui.tray import Tray

        icons = {"ok": icon_path()}
        for level in ("yellow", "red"):
            path = _asset(f"tray-{level}.ico")
            if path:
                icons[level] = path
        if not icons["ok"]:
            return
        tray = Tray(
            icons,
            "Pulsr",
            {"open": self.t("app.tray.open"), "quit": self.t("app.tray.quit")},
            on_open=lambda calls=self._calls: calls.put(("show_window", ())),
            on_quit=lambda calls=self._calls: calls.put(("close", ())),
        )
        tray.start()
        tray.ready.wait(5)
        if tray.ok:
            self.tray = tray
        else:
            log.warning("Значок возле часов не появился — крестик будет закрывать программу")
            tray.stop()

    def hide_to_tray(self) -> None:
        """Крестик: спрятать окно в значок возле часов (как Telegram). Без значка — выйти."""
        self._remember_window()
        if self.tray is None:
            self.close()
            return
        self._note_zoom()
        self.root.withdraw()
        self.hidden = True
        self._arm_fallback()
        self._visibility(False)
        self._background_notice("hint")

    NOTICE_GAP = 20  # с: не засыпать уведомлениями, если окно прячут и открывают подряд

    def _on_unmap(self) -> None:
        def check() -> None:
            if not self._closing and self.root.state() == "iconic":
                self._background_notice("min")

        self.root.after(50, check)

    def _background_notice(self, kind: str) -> None:
        """Уведомление Windows: окно убрано, а Pulsr продолжает следить в фоне."""
        if self.tray is None or self._closing:
            return
        now = time.monotonic()
        if now - getattr(self, "_notice_at", -1e9) < self.NOTICE_GAP:
            return
        self._notice_at = now
        self.tray.notify(self.t(f"app.tray.{kind}_title"), self.t(f"app.tray.{kind}"))
        settings.put("tray_hint_shown", True)

    def show_window(self) -> None:
        if self._closing:
            return
        self.hidden = False
        self._arm_fallback()
        if self.root.state() == "withdrawn" and self._zoomed:
            self.root.state("zoomed")
        else:  # свёрнутое вернётся таким, каким было, — в том числе развёрнутым
            self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)  # Windows не даёт фону красть фокус иначе
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()
        self._visibility(True)
        self._refresh_now()
        if getattr(self, "update_ready", None) is not None:
            self._show_update_toast()
        else:
            self._update_check(reschedule=False, min_age=OPEN_CHECK_AGE)  # открыли окно — свежо?

    def _update_tray(self) -> None:
        if self.tray is None:
            return
        status = self.status.get("status", "empty")
        level = status if status in ("yellow", "red") else "ok"
        if status in ("stale", "empty"):
            title = self.t.pair(f"app.{status}")[0]
        else:
            title = self.t.pair(f"status.{status}")[0]
        self.tray.set_status(level, self.t("app.tray.tooltip", status=title))
        if level == "red" and self._tray_level != "red" and self.hidden:
            self.tray.notify(self.t("app.tray.problem_title"), self.t("app.tray.problem"), True)
        self._tray_level = level

    def _update_check(self, reschedule: bool = True, min_age: float | None = None) -> None:
        if self._closing:
            return
        if reschedule:
            self.root.after(UPDATE_TICK_MS, self._update_check)  # не пора ли проверить?
        from pulsr import update

        if not settings.get("updates", True) or not update.UPDATE_URL:
            return
        if getattr(self, "update_ready", None) is not None or self._update_busy:
            return
        last = settings.get("update_checked", 0)
        age = min_age if min_age is not None else update.CHECK_EVERY - UPDATE_SLACK_S
        if isinstance(last, (int, float)) and time.time() - last < age:
            return
        self._update_busy = True
        settings.put("update_checked", time.time())
        threading.Thread(target=self._update_job, name="update", daemon=True).start()

    def _update_job(self, manual: bool = False) -> None:
        try:
            _update_worker(self._calls, manual)
        finally:
            self._update_busy = False

    def _update_found(self, info) -> None:
        self.update_info = info
        if info is None:
            return
        self._set_check_note(self.t("app.settings.found", v=info.version))
        for child in self.update_slot.winfo_children():
            child.destroy()
        UpdateBox(self.update_slot, self.pal, self.fonts, self.s, self.t, info).pack(
            fill="x", pady=(0, self.px(14))
        )

    UPDATE_FALLBACK_MS = 2 * 3600_000  # спрятан и никто не нажал «Обновить» — тихо сами

    def _update_ready(self, info, root) -> None:
        """Новая версия скачана и проверена: справа внизу окна — карточка «Обновить»,
        а если окно спрятано — уведомление Windows, по которому можно нажать. Окно спрятано
        уже 2 часа, и никто не ответил, — обновляемся тихо; при выходе — тоже."""
        first = getattr(self, "update_ready", None) is None
        self.update_ready = (info, root)
        self._set_check_note(self.t("app.settings.found", v=info.version))
        for child in self.update_slot.winfo_children():
            child.destroy()
        UpdateBox(self.update_slot, self.pal, self.fonts, self.s, self.t, info,
                  apply_now=lambda: self._apply_update("app")).pack(
            fill="x", pady=(0, self.px(14)))  # fmt: skip
        if first:
            self._toast_dismissed = False
        if not self.hidden:
            self._show_update_toast()
        elif self.tray is not None and first:
            calls = self._calls
            self.tray.notify(self.t("app.update.toast_title", v=info.version),
                             self.t("app.update.balloon", v=info.version),
                             on_click=lambda: calls.put(("_apply_update", ("app",))))  # fmt: skip
        if first:
            self._arm_fallback()

    def _arm_fallback(self) -> None:
        """Начать отсчёт до тихого обновления заново — с момента, когда окно спрятали. Пока
        окно открыто, отсчёта нет: человек решает сам."""
        if self._fallback_job is not None:
            self.root.after_cancel(self._fallback_job)
            self._fallback_job = None
        if self.hidden and getattr(self, "update_ready", None) is not None:
            self._fallback_job = self.root.after(self.UPDATE_FALLBACK_MS, self._update_fallback)

    def _update_fallback(self) -> None:
        self._fallback_job = None
        if getattr(self, "update_ready", None) is not None and self.hidden:
            self._apply_update("tray")

    def _show_update_toast(self) -> None:
        if getattr(self, "_toast_dismissed", False) or self._closing:
            return
        old = getattr(self, "update_toast", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        info = self.update_ready[0]
        self.update_toast = UpdateToast(
            self.root, self.pal, self.fonts, self.s, self.t, info.version,
            on_update=lambda: self._apply_update("app"), on_later=self._dismiss_toast,
        )  # fmt: skip
        self.update_toast.slide_in()

    def _dismiss_toast(self) -> None:
        self._toast_dismissed = True
        toast = getattr(self, "update_toast", None)
        if toast is not None and toast.winfo_exists():
            toast.slide_out()

    def _apply_update(self, start: str) -> None:
        from pulsr import update

        if getattr(self, "update_ready", None) is None:
            return
        _info, root = self.update_ready
        self.update_ready = None
        try:
            update.launch_apply(root, start)
        except OSError:
            log.exception("Обновление не запустилось")
            return
        self.close()

    def _greet_update(self) -> None:
        """Первый запуск после самообновления: окошко «что нового» (или, если окно спрятано,
        уведомление у часов, а окошко — когда человек откроет окно)."""
        from pulsr import __version__

        if not settings.get("just_updated") or self._closing:
            return
        if self.hidden or not self._on_screen():
            self._whatsnew_pending = True  # окошко — когда окно откроют
            if self.tray is not None and not getattr(self, "_update_toast", False):
                self._update_toast = True
                self.tray.notify(self.t("app.update.done_title"),
                                 self.t("app.update.done", v=__version__))  # fmt: skip
            return
        settings.put("just_updated", None)
        WhatsNewDialog(self.root, self.pal, self.fonts, self.s, self.t, __version__)

    def _weekly_check(self) -> None:
        """Раз в неделю спокойная сводка у часов: «всё хорошо» тоже важно знать."""
        if self._closing:
            return
        self.root.after(3600_000, self._weekly_check)
        try:
            weekly_summary(self.history, self.tray, self.t, time.time(), self.rules)
        except Exception:
            log.exception("Недельная сводка")

    # ----- тема -----

    def _set_dark(self, dark: bool) -> None:
        mode = "dark" if dark else "light"
        settings.put("theme", mode)
        self.theme_mode = mode
        self.pal = theme.current_palette(mode)
        self._rebuild()

    def _set_big_text(self, on: bool) -> None:
        settings.put("big_text", bool(on))
        self.fonts = theme.make_fonts(self._families, _zoom(), self.t.lang)
        self._rebuild()

    def _rebuild(self) -> None:
        """Перерисовать окно (новые цвета или язык): проще и надёжнее, чем менять по одному."""
        Tooltip.hide()
        page = self.page
        for w in self.root.winfo_children():
            if not isinstance(w, tk.Toplevel):
                w.destroy()
        for attr in ("_findings_key", "_journal_key"):
            if hasattr(self, attr):
                delattr(self, attr)
        self.root.configure(bg=self.pal.bg)
        self._style_title_bar()
        self.page = "overview"
        self._build()
        self._background_known(self.background_on)
        if page != "overview":
            self.show_page(page)
        self._refresh_now()

    def px(self, v: float) -> int:
        return round(v * self.s)

    def post(self, method: str, *args) -> None:
        """Выполнить метод окна в потоке Tk. Фоновые потоки держат только очередь, а не само
        окно: если последняя ссылка на окно пропадёт в чужом потоке, Tcl аварийно падает."""
        self._calls.put((method, args))

    def _drain_calls(self) -> None:
        if self._closing:
            return
        while True:
            try:
                method, args = self._calls.get_nowait()
            except queue.Empty:
                break
            try:
                getattr(self, method)(*args)
            except Exception:
                log.exception("Окно: ошибка при обработке результата")
        self.root.after(150, self._drain_calls)

    # ----- построение -----

    def _build(self) -> None:
        p, f, px = self.pal, self.fonts, self.px
        outer = tk.Frame(self.root, bg=p.bg)
        outer.pack(fill="both", expand=True, padx=px(28), pady=(px(18), 0))

        header = tk.Frame(outer, bg=p.bg)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=p.bg)
        brand.pack(side="left")
        tk.Label(brand, text=self.t("app.name"), font=f.title(17), bg=p.bg, fg=p.text).pack(
            side="left"
        )
        tk.Label(
            brand, text="  " + self.t("app.subtitle"), font=f.small(9), bg=p.bg, fg=p.muted
        ).pack(side="left", pady=(px(6), 0))
        self.report_btn = Button(
            header, p, f, self.s, self.t("app.report.button"), self._copy_report, primary=True
        )
        self.report_btn.pack(side="right")
        attach_tooltip(self.report_btn, self.t("app.info.report"), p, f, self.s)

        self.tabs = Tabs(
            outer,
            p,
            f,
            self.s,
            [(k, self.t(f"app.tabs.{k}")) for k in PAGES],
            self.show_page,
        )
        self.tabs.pack(anchor="w", pady=(px(14), px(6)))
        tk.Frame(outer, bg=p.border, height=1).pack(fill="x")

        self.pages: dict[str, Page] = {}
        host = tk.Frame(outer, bg=p.bg)
        host.pack(fill="both", expand=True)
        for key in PAGES:
            self.pages[key] = Page(host, p, self.s)
        self._build_overview(self.pages["overview"].body)
        self._build_history(self.pages["history"].body)
        self._build_journal(self.pages["journal"].body)
        self._build_care(self.pages["care"].body)
        self._build_settings(self.pages["settings"].body)
        self._build_help(self.pages["help"].body)
        self.pages["overview"].pack(fill="both", expand=True)

        from pulsr import __version__

        foot = tk.Frame(self.root, bg=p.bg)
        foot.pack(side="bottom", fill="x", padx=px(28), pady=px(8))
        tk.Label(foot, text=self.t("app.footer"), font=f.small(8), bg=p.bg, fg=p.faint).pack(
            side="left"
        )
        tk.Label(foot, text=f"{self.t('app.version', v=__version__)}  ·  {AUTHOR}",
                 font=f.small(8), bg=p.bg, fg=p.faint).pack(side="right")  # fmt: skip

    def _build_overview(self, body: tk.Frame) -> None:
        p, f, px = self.pal, self.fonts, self.px
        gap = px(14)
        self.status_box = StatusBox(body, p, f, self.s, self.t)
        self.status_box.pack(fill="x", pady=(px(16), gap))
        self.update_slot = tk.Frame(body, bg=p.bg)  # сюда встанет «Есть новая версия»
        self.update_slot.pack(fill="x")
        if getattr(self, "update_ready", None) is not None:
            toast = getattr(self, "update_toast", None)
            if toast is not None and toast.winfo_exists():
                toast.destroy()  # новая тема или язык — карточку рисуем заново
            self._update_ready(*self.update_ready)
        elif getattr(self, "update_info", None) is not None:
            self._update_found(self.update_info)
        grid = tk.Frame(body, bg=p.bg)
        grid.pack(fill="x")
        t = self.t
        s = self.s
        self.card_cpu = MetricCard(grid, p, f, s, t("app.cpu.title"), 0, t("cards.cpu.hint"),
                                   t("app.info.cpu"))  # fmt: skip
        self.card_ram = MetricCard(grid, p, f, s, t("app.ram.title"), 2, t("cards.ram.hint"),
                                   t("app.info.ram"))  # fmt: skip
        self.card_gpu = MetricCard(grid, p, f, s, t("app.gpu.title"), 1, t("cards.gpu.hint"),
                                   t("app.info.gpu"))  # fmt: skip
        self.card_disks = ListCard(grid, p, f, s, t("app.disks.title"), t("cards.disk.hint"),
                                   t("app.info.disks"))  # fmt: skip
        self.card_health = ListCard(grid, p, f, s, t("app.health.title"),
                                    t("cards.disk_health.hint"), t("app.info.health"))  # fmt: skip
        self.card_uptime = ListCard(grid, p, f, s, t("app.uptime.title"), t("cards.uptime.hint"),
                                    t("app.info.uptime"))  # fmt: skip
        self.card_net = ListCard(grid, p, f, s, t("app.net.title"), t("app.net.hint"),
                                 t("app.info.net"))  # fmt: skip
        self.card_net.configure(cursor="hand2")
        self.card_net.bind("<Button-1>", lambda e: _click_unless_info(e, "network"))
        self.card_battery = None
        if _has_battery():
            self.card_battery = ListCard(grid, p, f, s, t("app.battery.title"),
                                         t("app.battery.hint"), t("app.info.battery"))  # fmt: skip
        cards = [self.card_cpu, self.card_ram, self.card_gpu]
        if self.card_battery is not None:
            cards.append(self.card_battery)
        cards += [self.card_disks, self.card_health, self.card_uptime, self.card_net]
        self.cards = tuple(cards)
        self._card_cols = 0
        self._card_grid = grid
        self._layout_cards(3)
        grid.bind("<Configure>", self._on_grid_resize)
        self.apps_box = AppsBox(body, p, f, self.s, self.t)
        self.apps_box.pack(fill="x", pady=(px(2), px(4)))
        self._section_title(body, self.t("app.findings.title"), self.t("app.info.findings"))
        self.findings_box = tk.Frame(body, bg=p.bg)
        self.findings_box.pack(fill="x", pady=(0, px(6)))
        tk.Frame(body, bg=p.bg, height=px(10)).pack()

    def _section_title(self, body: tk.Frame, text: str, info: str, top: int = 10) -> tk.Frame:
        """Заголовок раздела со значком «i» рядом."""
        p, f, px = self.pal, self.fonts, self.px
        row = tk.Frame(body, bg=p.bg)
        row.pack(anchor="w", fill="x", pady=(px(top), px(8)))
        tk.Label(row, text=text, font=f.heading(13), bg=p.bg, fg=p.text).pack(side="left")
        InfoButton(row, p, f, self.s, info).pack(side="left", padx=(px(8), 0), pady=(px(3), 0))
        return row

    def _layout_cards(self, cols: int) -> None:
        if cols == self._card_cols:
            return
        self._card_cols = cols
        gap = self.px(14)
        grid = self._card_grid
        for col in range(3):
            grid.columnconfigure(col, weight=1 if col < cols else 0,
                                 uniform="cards" if col < cols else "")  # fmt: skip
        for i, card in enumerate(self.cards):
            col = i % cols
            card.grid(
                row=i // cols,
                column=col,
                sticky="nsew",
                padx=(0 if col == 0 else gap // 2, 0 if col == cols - 1 else gap // 2),
                pady=(0, gap),
            )

    def _on_grid_resize(self, e) -> None:
        """Узкое окно (ноутбук, крупный масштаб) — две колонки карточек вместо трёх."""
        cols = 3 if e.width >= self.px(840) else 2 if e.width >= self.px(520) else 1
        if cols != self._card_cols:
            self.root.after_idle(self._layout_cards, cols)

    def _build_history(self, body: tk.Frame) -> None:
        p, f, px = self.pal, self.fonts, self.px
        top = tk.Frame(body, bg=p.bg)
        top.pack(fill="x", pady=(px(16), px(4)))
        tk.Label(
            top, text=self.t("app.history.title"), font=f.heading(13), bg=p.bg, fg=p.text
        ).pack(side="left")
        InfoButton(top, p, f, self.s, self.t("app.info.history")).pack(
            side="left", padx=(px(8), 0), pady=(px(3), 0)
        )
        self.period_switch = Segmented(
            top,
            p,
            f,
            self.s,
            [(k, self.t(f"charts.periods.{k}")) for k in ("24h", "7d")],
            self._set_period,
        )
        self.period_switch.pack(side="right")
        tk.Label(body, text=self.t("app.history.hint"), font=f.small(9), bg=p.bg, fg=p.muted).pack(
            anchor="w", pady=(0, px(10))
        )
        self.charts_grid = tk.Frame(body, bg=p.bg)
        self.charts_grid.pack(fill="x", pady=(0, px(16)))
        for col in range(2):
            self.charts_grid.columnconfigure(col, weight=1, uniform="charts")
        self.charts: dict[str, Chart] = {}
        self.chart_big: str | None = None
        self._chart_anim = None
        self.charts_loaded_at = 0.0

    def _build_journal(self, body: tk.Frame) -> None:
        p, f, px = self.pal, self.fonts, self.px
        self._section_title(body, self.t("app.journal.title"), self.t("app.info.journal"), 16)
        tk.Label(
            body, text=self.t("events.hint"), font=f.small(9), bg=p.bg, fg=p.muted, justify="left"
        ).pack(anchor="w", pady=(0, px(10)))
        self.events_box = tk.Frame(body, bg=p.bg)
        self.events_box.pack(fill="x")
        self.past_title = tk.Label(
            body, text=self.t("app.journal.past"), font=f.heading(13), bg=p.bg, fg=p.text
        )
        self.past_box = tk.Frame(body, bg=p.bg)

    def _build_settings(self, body: tk.Frame) -> None:
        """Все настройки в одном месте: вид, работа программы, о программе."""
        from pulsr import __version__

        p, f, px = self.pal, self.fonts, self.px
        t = self.t
        self._section_title(body, t("app.settings.title"), t("app.info.settings"), 16)

        def switch(card, value, on_change) -> Switch:
            return Switch(card, p, f, self.s, "", value, on_change, bg=p.surface)

        look = SettingsCard(body, p, f, self.s, t("app.settings.look"))
        self.lang_switch = Dropdown(look, p, f, self.s,
                                    [(c, i18n.NAMES[c]) for c in i18n.LANGS], self._set_lang,
                                    bg=p.surface)  # fmt: skip
        self.lang_switch.select(t.lang)
        look.add(t("app.language.label"), t("app.settings.lang_hint"), self.lang_switch)
        self.theme_switch = switch(look, p.dark, self._set_dark)
        look.add(t("app.theme.label"), t("app.settings.dark_hint"), self.theme_switch)
        look.add(
            t("app.settings.big_text"),
            t("app.settings.big_text_hint"),
            switch(look, bool(settings.get("big_text", False)), self._set_big_text),
        )
        look.pack(fill="x", pady=(0, px(14)))

        work = SettingsCard(body, p, f, self.s, t("app.settings.work"))
        self.background_switch = switch(work, bool(self.background_on),
                                        lambda on: self._toggle_background())  # fmt: skip
        self.background_card = work
        work.add(t("app.background.title"), self._background_hint(), self.background_switch)
        work.add(t("app.settings.updates"), t("app.settings.updates_hint"),
                 switch(work, bool(settings.get("updates", True)),
                        lambda on: settings.put("updates", bool(on))))  # fmt: skip
        work.add(t("app.settings.weekly"), t("app.settings.weekly_hint"),
                 switch(work, bool(settings.get("weekly", True)),
                        lambda on: settings.put("weekly", bool(on))))  # fmt: skip
        work.pack(fill="x", pady=(0, px(14)))

        self.pc_card = PcCard(body, p, f, self.s, t("app.pc.title"), self._pc_rows(), None)
        self.pc_card.button = Button(self.pc_card, p, f, self.s, t("app.pc.copy"),
                                     self._copy_pc, bg=p.surface)  # fmt: skip
        self.pc_card.pack(fill="x", pady=(0, px(14)))

        about = SettingsCard(body, p, f, self.s, t("app.settings.about"))
        self.check_now_btn = Button(about, p, f, self.s, t("app.settings.check_now"),
                                    self._check_now, bg=p.surface)  # fmt: skip
        self.about_card = about
        about.add(
            t("app.version", v=__version__) + "  ·  " + AUTHOR,
            getattr(self, "_check_note", "") or t("app.settings.check_hint"),
            self.check_now_btn,
        )
        self.tip_btn = Button(about, p, f, self.s, t("app.settings.tip_button"),
                              lambda: webbrowser.open(DONATE_URL), bg=p.surface)  # fmt: skip
        about.add(t("app.settings.tip"), t("app.settings.tip_hint"), self.tip_btn)
        about.pack(fill="x", pady=(0, px(16)))

    def _pc_rows(self) -> list[tuple[str, str]]:
        from pulsr import pcinfo

        t, info = self.t, pcinfo.read()
        gpus = [name + (f" · {t('app.pc.vram', gb=num(vram, 0))}" if vram else "")
                for name, vram in info.gpus]  # fmt: skip
        rows = [
            (t("app.pc.cpu"), pcinfo.short_cpu(info.cpu) or "—"),
            (t("app.pc.gpu"), "\n".join(gpus) or t("app.pc.no_gpu")),
            (t("app.pc.ram"), t("app.pc.gb", gb=num(info.ram_gb, 0)) if info.ram_gb else "—"),
            (t("app.pc.system"), info.windows or "—"),
        ]
        return [(t.safe(a), t.safe(b)) for a, b in rows]

    def _copy_pc(self) -> None:
        from pulsr.clipboard import ClipboardError, copy_text

        text = "\n".join(f"{a}: {b}" for a, b in self._pc_rows()).replace("\ufeff", "")
        try:
            copy_text(text)
        except ClipboardError:
            return
        button = self.pc_card.button
        button.set_text(self.t("app.pc.copied"))
        self.root.after(
            2000, lambda: button.winfo_exists() and button.set_text(self.t("app.pc.copy"))
        )

    def _background_hint(self) -> str:
        if self.background_on is None:
            return self.t("app.info.background")
        return self.t("app.background.on" if self.background_on else "app.background.off")

    def _check_now(self) -> None:
        """Кнопка «Проверить сейчас»: проверка без ожидания 15 минут, итог — под версией."""
        from pulsr import update

        if self._update_busy or not update.UPDATE_URL:
            return
        if getattr(self, "update_ready", None) is not None:
            self._toast_dismissed = False
            self._show_update_toast()
            return
        self._set_check_note(self.t("app.settings.checking"))
        self._update_busy = True
        settings.put("update_checked", time.time())
        threading.Thread(target=self._update_job, args=(True,), name="update",
                         daemon=True).start()  # fmt: skip

    def _set_check_note(self, text: str) -> None:
        self._check_note = text
        card = getattr(self, "about_card", None)
        if card is not None and card.winfo_exists() and card.rows:
            name, _hint, widget = card.rows[0]
            card.rows[0] = (name, text, widget)
            card.redraw()

    def _update_none(self, failed: bool) -> None:
        key = "app.settings.check_failed" if failed else "app.settings.up_to_date"
        self._set_check_note(self.t(key))

    def _build_care(self, body: tk.Frame) -> None:
        p, f, px = self.pal, self.fonts, self.px
        self._section_title(body, self.t("app.care.space.title"), self.t("app.info.space"), 16)
        tk.Label(body, text=self.t("app.care.space.intro"), font=f.small(9), bg=p.bg,
                 fg=p.muted, justify="left").pack(anchor="w", pady=(0, px(10)))  # fmt: skip
        self.space_box = SpaceBox(body, p, f, self.s, self.t)
        self.space_box.pack(fill="x")
        self._section_title(body, self.t("app.care.startup.title"), self.t("app.info.startup"), 18)
        self.startup_box = StartupBox(body, p, f, self.s, self.t)
        self.startup_box.pack(fill="x", pady=(0, px(16)))
        self.care_loaded_at = 0.0
        self._care_busy = False

    def _load_care(self) -> None:
        if self._care_busy or time.monotonic() - self.care_loaded_at < CARE_EVERY:
            return
        self._care_busy = True
        threading.Thread(target=_care_worker, args=(self._calls,), name="care",
                         daemon=True).start()  # fmt: skip

    def _care_done(self, space, startup) -> None:
        self._care_busy = False
        self.care_loaded_at = time.monotonic()
        self.space_box.set(space or [])
        self.startup_box.set(startup or [])

    def _build_help(self, body: tk.Frame) -> None:
        p, f, px = self.pal, self.fonts, self.px
        tk.Label(body, text=self.t("app.help.faq"), font=f.heading(13), bg=p.bg,
                 fg=p.text).pack(anchor="w", pady=(px(16), px(8)))  # fmt: skip
        for question, answer in self.t.raw("app.help.items"):
            HelpBox(body, p, f, self.s, [(question, answer)]).pack(fill="x", pady=(0, px(8)))
        tk.Label(body, text=self.t("app.help.glossary"), font=f.heading(13), bg=p.bg,
                 fg=p.text).pack(anchor="w", pady=(px(16), px(8)))  # fmt: skip
        HelpBox(body, p, f, self.s, self.t.raw("app.help.terms"), compact=True).pack(
            fill="x", pady=(0, px(16))
        )

    # ----- переключение и видимость -----

    def show_page(self, key: str) -> None:
        if key == self.page:
            return
        Tooltip.hide()
        self.pages[self.page].pack_forget()
        self.page = key
        self.pages[key].pack(fill="both", expand=True)
        self.tabs.select(key)
        if key == "history":
            self._load_charts()
        elif key == "journal":
            self._render_journal()
        elif key == "care":
            self._load_care()
        self._visibility(True)

    def _visibility(self, shown: bool) -> None:
        """Живой замер — только когда «Обзор» открыт и окно не свёрнуто."""
        if shown and getattr(self, "_whatsnew_pending", False):
            self._whatsnew_pending = False
            self.root.after(400, self._greet_update)
        if shown and self.page == "overview" and self._on_screen():
            self.live.resume()
        else:
            self.live.pause()
        # надпись «в реальном времени / пауза» — сразу, а не при следующем чтении истории
        box = getattr(self, "status_box", None)
        if box is not None and getattr(box, "live", None) is not None:
            if box.live != (not self.live.paused) and box.winfo_exists():
                box.set(box.status, box.checked, not self.live.paused, box.counts)

    def _sync_live(self) -> None:
        """Раз в секунду сверяемся с настоящим состоянием окна: события сворачивания
        приходят не всегда (например, при «Свернуть все окна» Win+D)."""
        self._note_zoom()
        self._visibility(self._on_screen() and bool(self.root.winfo_viewable()))

    def _wheel(self, e) -> None:
        Tooltip.hide()
        self._last_scroll = time.monotonic()
        self.pages[self.page].scroll_wheel(e.delta)

    def _key_scroll(self, e, action) -> None:
        if isinstance(e.widget, (tk.Entry, tk.Text)):
            return
        Tooltip.hide()
        self._last_scroll = time.monotonic()
        action(self.pages[self.page])

    # ----- живые показания -----

    def _tick_live(self) -> None:
        if self._closing:
            return
        try:
            self._sync_live()
            # пока страницу крутят, карточки не перерисовываем — прокрутка остаётся плавной
            scrolling = (time.monotonic() - self._last_scroll < 0.4
                         or self.pages[self.page]._anim is not None)  # fmt: skip
            if self.page == "overview" and not self.live.paused and not scrolling:
                self._render_live()
        finally:
            self.root.after(LIVE_MS, self._tick_live)

    def _card_level(self, cid: str, key: str | None = None) -> str:
        for c in self.status.get("cards", []):
            if c["id"] == cid and (key is None or c.get("mount") == key or c.get("name") == key):
                return c.get("level", "ok")
        return "none"

    def _level_word(self, level: str) -> str:
        return self.t(f"level.{level}") if level in ("ok", "yellow", "red") else ""

    def _render_live(self) -> None:
        tick, cpu_trace, ram_trace, gpu_trace = self.live.snapshot()
        p = self.pal
        if tick is None:
            return
        lvl = self._card_level("cpu")
        lines: list[tuple[str, str | None]] = []
        if tick.cpu_temp is not None:
            lines.append((self.t("app.cpu.temp", v=num(tick.cpu_temp)), None))
        elif tick.board_temp is not None and not self.board_fake:
            lines.append((self.t("app.cpu.board", v=num(tick.board_temp)), None))
        else:
            lines.append((self.t("app.cpu.no_temp"), p.faint))
        if tick.throttled:
            lines.append((self.t("app.cpu.throttled"), p.warn))
        model = getattr(self, "_cpu_model", None)
        if model is None:
            from pulsr import pcinfo
            from pulsr.runner import cpu_name

            model = self._cpu_model = pcinfo.short_cpu(cpu_name())
        if model:
            lines.append((model, p.faint))
        self.card_cpu.set(
            f"{num(tick.cpu)} %",
            self.t("app.cpu.caption"),
            lines,
            cpu_trace,
            lvl,
            self._level_word(lvl),
        )

        lvl = self._card_level("ram")
        detail = self.t(
            "app.ram.detail", used=num(tick.ram_used_gb, 1), total=num(tick.ram_total_gb, 1)
        )
        self.card_ram.set(
            f"{num(tick.ram_percent)} %",
            self.t("app.ram.caption"),
            [(detail, None)],
            ram_trace,
            lvl,
            self._level_word(lvl),
        )

        if tick.gpus:
            awake = [g for g in tick.gpus if not g.asleep and g.load is not None]
            top = max(awake, key=lambda g: g.load) if awake else None
            glines = []
            for g in tick.gpus[:2]:
                name = _short_gpu(g.name)
                if g.asleep:
                    glines.append((f"{name}: {self.t('app.gpu.asleep')}", None))
                else:
                    temp = f", {self.t('app.gpu.temp', v=num(g.temp))}" if g.temp else ""
                    glines.append((f"{name}: {num(g.load)} %{temp}", None))
            value = f"{num(top.load)} %" if top else "—"
            levels = [c.get("level") for c in self.status.get("cards", []) if c["id"] == "gpu"]
            lvl = (
                "red"
                if "red" in levels
                else "yellow"
                if "yellow" in levels
                else ("ok" if levels else "none")
            )
            self.card_gpu.set(
                value, self.t("app.gpu.caption"), glines, gpu_trace, lvl, self._level_word(lvl)
            )
        else:
            self.card_gpu.set("—", self.t("app.gpu.none"), [], [], "none", "")

        rows = []
        worst = "none"
        system = self.status.get("system_drive", "C:")
        for d in tick.disks:
            lvl = self._card_level("disk", d.mount)
            if lvl == "red" or (lvl == "yellow" and worst != "red") or worst == "none":
                worst = lvl if lvl != "none" else worst
            label = d.mount + (
                f" · {self.t('app.disks.system')}" if d.mount.upper() == system.upper() else ""
            )
            rows.append(
                {
                    "label": label,
                    "right": self.t(
                        "app.disks.free", gb=num(d.free_gb, 1 if d.free_gb < 20 else 0)
                    ),
                    "bar": 1 - d.free_gb / d.total_gb if d.total_gb else 0,
                    "level": lvl if lvl in ("yellow", "red") else "ok",
                }
            )
        self.card_disks.set("", rows, "", worst, self._level_word(worst))

        if self.card_battery is not None:
            self._render_battery(tick.battery)
        self.apps_box.set(tick.apps)
        self._render_net(tick.net)

        days = (tick.uptime_s or 0) / 86400
        yellow = int(self.rules.get("uptime", "yellow_days"))
        lvl = "yellow" if days >= yellow else "ok"  # считаем сами: время работы видно сразу
        head = self.t("cards.uptime.less_day") if days < 1 else self.t.plural("days", int(days))
        self.card_uptime.set(
            head, [], self.t("cards.uptime.note", y=yellow), lvl, self._level_word(lvl)
        )

    def _render_net(self, state: str | None) -> None:
        if state is None:
            self.card_net.set("—", [], self.t("app.net.unknown"), "none", "")
            return
        level = {"online": "ok", "local": "yellow", "offline": "yellow"}[state]
        self.card_net.set(self.t(f"app.net.{state}"), [], self.t(f"app.net.{state}_note"),
                          level, self._level_word(level))  # fmt: skip

    def _duration(self, seconds: int) -> str:
        h, m = seconds // 3600, (seconds % 3600) // 60
        return self.t("app.time.hm", h=h, m=m) if h else self.t("app.time.m", m=max(1, m))

    def _render_battery(self, b) -> None:
        card = self.card_battery
        if b is None:
            card.set("—", [], self.t("app.battery.health_unknown"), "none", "")
            return
        percent = b.percent or 0
        if b.plugged:
            state = self.t("app.battery.full" if percent >= 99 else "app.battery.charging")
        elif b.seconds_left:
            state = self.t("app.battery.left", time=self._duration(b.seconds_left))
        else:
            state = self.t("app.battery.on_battery")
        level = "ok"
        notes = []
        if not b.plugged and percent < 15:
            level = "yellow"
            notes.append(self.t("app.battery.low"))
        health = b.health_percent
        if health is not None:
            notes.append(self.t("app.battery.health", v=num(health)))
            # тот же порог, что у находки «батарея износилась»; износ — не срочно, не красный
            if health < self.rules.get("battery", "health_yellow"):
                level = "yellow"
            if b.cycles:
                notes.append(self.t("app.battery.cycles", n=b.cycles))
        else:
            notes.append(self.t("app.battery.health_unknown"))
        row = {"label": state, "right": "", "bar": percent / 100,
               "level": "yellow" if level == "yellow" and percent < 15 else "ok"}  # fmt: skip
        card.set(f"{num(percent)} %", [row], " · ".join(notes), level, self._level_word(level))

    # ----- данные из истории -----

    def _refresh_db(self) -> None:
        if self._closing:
            return
        try:
            self._refresh_now()
        finally:
            self.root.after(DB_MS, self._refresh_db)

    def _refresh_now(self) -> None:
        now = time.time()
        try:
            self.status = dashboard.build_status(self.history, self.rules, now, self.t.lang)
            self._update_tray()  # цвет значка возле часов — даже когда окно спрятано
        except Exception:
            log.exception("Окно: не удалось прочитать состояние")
            return
        if self.hidden or self.root.state() == "iconic":
            return  # никто не смотрит — окно не перерисовываем
        try:
            ctx = (self.history.get_state("context") or (0, {}))[1]
            self.status["system_drive"] = ctx.get("system_drive", "C:")
            self.board_fake = dashboard.board_temp_is_fake(self.history, now)
            self.status_box.set(
                self.status["status"],
                self.status.get("updated"),
                not self.live.paused,
                self.status.get("counts", {}),
            )
            self._render_health()
            self._render_findings(
                dashboard.build_findings(self.history, now, self.rules, self.t.lang)
            )
            if self.page == "journal":
                self._render_journal()
            if self.page == "history" and now - self.charts_loaded_at > CHARTS_MS / 1000:
                self._load_charts()
            if self.page == "overview":
                self._render_live()
        except Exception:
            log.exception("Окно: не удалось обновить данные")

    def _render_health(self) -> None:
        state = self.history.get_state("disk_health")
        lvl = self._card_level("disk_health")
        if not state or not state[1]:
            self.card_health.set("—", [], self.t("app.health.unknown"), "none", "")
            return
        words = self.t.raw("cards.disk_health.health")
        rows = []
        for d in state[1][:3]:
            word = words.get(d.get("health") or "Unknown", d.get("health") or "?")
            wear = d.get("wear_percent")
            right = word + (f", {self.t('app.health.wear', v=num(wear))}" if wear else "")
            rows.append({"label": _short_disk(d["name"]), "right": right})
        # Заголовок — по худшему из известного: диск, о котором Windows ничего не говорит
        # (бывает у флешек и внешних дисков), — ещё не предупреждение.
        found = {d.get("health") for d in state[1]}
        known = [h for h in ("Unhealthy", "Warning", "Healthy") if h in found]
        head = words[known[0] if known else "Unknown"]
        if not known:
            lvl = "none"
        self.card_health.set(head.capitalize(), rows, "", lvl, self._level_word(lvl))

    def _toggle_finding(self, rule_id: str) -> None:
        self.expanded_findings ^= {rule_id}
        self._render_findings(
            dashboard.build_findings(self.history, time.time(), self.rules, self.t.lang)
        )

    def _render_findings(self, data: dict) -> None:
        key = repr((data["current"], sorted(self.expanded_findings)))
        if getattr(self, "_findings_key", None) == key:
            return
        self._findings_key = key
        for w in self.findings_box.winfo_children():
            w.destroy()
        p, f = self.pal, self.fonts
        if not data["current"]:
            box = _OkLine(self.findings_box, p, f, self.s, "✓  " + self.t("findings.none"))
            box.pack(fill="x")
            return
        for item in data["current"]:
            FindingBox(
                self.findings_box,
                p,
                f,
                self.s,
                self.t,
                self.t.safe(item) | {"rule_id": item["rule_id"]},
                item["rule_id"] in self.expanded_findings,
                self._toggle_finding,
            ).pack(fill="x", pady=(0, self.px(10)))

    def _toggle_event(self, cid: str) -> None:
        self.expanded_events ^= {cid}
        self._render_journal(force=True)

    def _render_journal(self, force: bool = False) -> None:
        data = dashboard.build_events(self.history)
        found = dashboard.build_findings(self.history, time.time(), self.rules, self.t.lang)
        past = found["past"]
        # цвет категории — как у находки о ней: синий экран красный и тут, и в «Что найдено»
        prefix = {"bsod": "events:bsod", "unexpected_shutdown": "events:unexpected",
                  "whea": "events:whea", "gpu_tdr": "events:gpu", "disk": "events:disk",
                  "app_crash": "events:app"}  # fmt: skip
        for cat in data.get("categories", []):
            levels = [f["severity"] for f in found["current"]
                      if f["rule_id"].startswith(prefix.get(cat["id"], "-"))]  # fmt: skip
            cat["level"] = ("red" if "red" in levels else "yellow") if cat["total"] else "ok"
        key = repr((data, past, sorted(self.expanded_events)))
        if not force and getattr(self, "_journal_key", None) == key:
            return
        self._journal_key = key
        for w in self.events_box.winfo_children():
            w.destroy()
        p, f = self.pal, self.fonts
        if data.get("updated") is None:
            _OkLine(self.events_box, p, f, self.s, self.t("events.waiting")).pack(fill="x")
        elif data.get("error"):
            _OkLine(self.events_box, p, f, self.s, self.t("events.error")).pack(fill="x")
        else:
            for cat in data["categories"]:
                EventBox(
                    self.events_box,
                    p,
                    f,
                    self.s,
                    self.t,
                    cat,
                    cat["id"] in self.expanded_events,
                    self._toggle_event,
                ).pack(fill="x", pady=(0, self.px(8)))
        for w in self.past_box.winfo_children():
            w.destroy()
        if past:
            self.past_title.pack(anchor="w", pady=(self.px(16), self.px(8)))
            self.past_box.pack(fill="x", pady=(0, self.px(16)))
            for item in past:
                line = self.t(
                    "findings.past_item",
                    title=item["title"],
                    times=self.t.plural("times", item["times"]),
                    when=self.t.ago(item["last"]),
                )
                _OkLine(self.past_box, p, f, self.s, line, level=item["severity"]).pack(
                    fill="x", pady=(0, self.px(6))
                )
        else:
            self.past_title.pack_forget()
            self.past_box.pack_forget()

    # ----- графики -----

    def _set_period(self, period: str) -> None:
        self.period = period
        self.period_switch.select(period)
        self._load_charts()

    def _load_charts(self) -> None:
        now = time.time()
        self.charts_loaded_at = now
        data = dashboard.build_series(self.history, self.rules, self.period, now)
        wanted = [c["id"] for c in data["charts"]]
        if list(self.charts) != wanted:
            for w in self.charts_grid.winfo_children():
                w.destroy()
            self.charts = {}
            self.chart_big = None
            for cid in wanted:
                title, hint = self.t.pair(f"charts.{cid}")
                chart = Chart(self.charts_grid, self.pal, self.fonts, self.s, title, hint, self.t)
                chart.configure(cursor="hand2")
                chart.bind("<Button-1>", lambda e, cid=cid: self._chart_click(e, cid), add="+")
                self.charts[cid] = chart
            self._layout_charts()
        for c in data["charts"]:
            self.charts[c["id"]].set(c, (data["from"], data["to"]), data["bucket"])
        if not data["charts"]:
            _OkLine(self.charts_grid, self.pal, self.fonts, self.s, self.t("charts.empty")).grid(
                row=0, column=0, columnspan=2, sticky="ew"
            )

    # ----- графики: щелчок — крупно, ещё щелчок — обратно -----

    CHART_ANIM_S = 0.28

    def _layout_charts(self, animating: str | None = None) -> None:
        """Пары графиков в два столбца. Увеличенный — один на всю ширину, остальные спрятаны;
        пока идёт анимация (animating), все стоят на своих местах."""
        gap = self.px(14)
        row = col = 0
        for cid, chart in self.charts.items():
            if self.chart_big and not animating and cid != self.chart_big:
                chart.grid_remove()
                continue
            if cid == self.chart_big:
                if col:
                    row, col = row + 1, 0
                sticky = "nw" if cid == animating else "nsew"
                chart.grid(row=row, column=0, columnspan=2, sticky=sticky, padx=0, pady=(0, gap))
                row += 1
                continue
            padx = (0, gap // 2) if col == 0 else (gap // 2, 0)
            chart.grid(row=row, column=col, columnspan=1, sticky="nsew", padx=padx, pady=(0, gap))
            if col:
                row += 1
            col = 1 - col

    def _chart_sizes(self) -> tuple[int, int, int, int]:
        """(ширина малого, высота малого, ширина большого, высота большого)."""
        full = max(self.px(300), self.charts_grid.winfo_width())
        small_h = round(300 * self.s)
        view = self.pages["history"].canvas.winfo_height()
        big_h = max(small_h, min(round(560 * self.s), view - self.px(40)))
        return (full - self.px(14)) // 2, small_h, full, big_h

    def _escape(self) -> None:
        """Esc: увеличенный график — обратно на место."""
        if self.page == "history" and self.chart_big in self.charts:
            self._chart_toggle(self.chart_big)

    def _refresh_all(self) -> None:
        """F5: перечитать всё сейчас, не дожидаясь очередного обновления."""
        self._refresh_now()
        if self.page == "history":
            self._load_charts()
        elif self.page == "journal":
            self._render_journal(force=True)
        elif self.page == "care":
            self.care_loaded_at = 0.0  # F5 — пересчитать сразу, без ожидания 10 минут
            self._load_care()

    def _chart_click(self, e, cid: str) -> None:
        if "info" not in e.widget.gettags("current"):
            self._chart_toggle(cid)

    def _chart_toggle(self, cid: str) -> None:
        if getattr(self, "_chart_anim", None):
            return
        Tooltip.hide()
        sw, sh, bw, bh = self._chart_sizes()
        chart = self.charts[cid]
        others = [c for k, c in self.charts.items() if k != cid]
        if self.chart_big == cid:  # уменьшить на место, остальные плавно раскрываются
            for c in others:
                c.configure(height=1)
            self._layout_charts(animating=cid)
            self._animate_chart(chart, (chart.winfo_width(), chart.winfo_height()), (sw, sh),
                                others, (1, sh), lambda: self._chart_small_done(cid))  # fmt: skip
            return
        start = (chart.winfo_width(), chart.winfo_height())
        self.chart_big = cid
        self._layout_charts(animating=cid)
        chart.configure(width=start[0], height=start[1])
        self._animate_chart(chart, start, (bw, bh), others, (sh, 1),
                            lambda: self._chart_big_done(cid))  # fmt: skip

    def _chart_big_done(self, cid: str) -> None:
        chart = self.charts.get(cid)
        if chart is None:
            return
        chart.configure(width=self.px(200))  # дальше ширину задаёт сетка (окно могут сузить)
        sh = round(300 * self.s)
        for k, c in self.charts.items():
            if k != cid:
                c.configure(height=sh)  # к следующему показу — обычного размера
        self._layout_charts()  # остальные убираются из сетки
        # увеличенный график — в начало страницы истории, если он не виден целиком
        page = self.pages["history"]
        self.root.update_idletasks()
        y0 = chart.winfo_rooty() - page.canvas.winfo_rooty()
        y1 = y0 + chart.winfo_height()
        view = page.canvas.winfo_height()
        if y1 > view:
            page.scroll_pixels(min(y0 - self.px(12), y1 - view + self.px(12)))
        elif y0 < 0:
            page.scroll_pixels(y0 - self.px(12))

    def _chart_small_done(self, cid: str) -> None:
        self.chart_big = None
        if cid in self.charts:
            self.charts[cid].configure(width=self.px(200))
        self._layout_charts()

    def _animate_chart(self, chart, start, end, others=(), others_h=(0, 0), done=None) -> None:
        """Плавно поменять размер графика и одновременно свернуть (или раскрыть) остальные:
        начало и конец мягкие (ease-in-out). Свёрнутые графики не перерисовываются —
        их просто «задвигает» по высоте, поэтому это дёшево."""
        t0 = time.monotonic()
        self._chart_anim = True
        gap = self.px(14)

        def frame():
            if self._closing or not chart.winfo_exists():
                self._chart_anim = None
                return
            k = min(1.0, (time.monotonic() - t0) / self.CHART_ANIM_S)
            e = 4 * k**3 if k < 0.5 else 1 - (-2 * k + 2) ** 3 / 2
            w = round(start[0] + (end[0] - start[0]) * e)
            h = round(start[1] + (end[1] - start[1]) * e)
            width_same = w == chart.winfo_width()
            chart.fixed_height = h
            chart.configure(width=w, height=h)
            if width_same:
                chart.redraw()
            oh = max(1, round(others_h[0] + (others_h[1] - others_h[0]) * e))
            share = (oh - 1) / max(1, max(others_h) - 1)  # 1 — раскрыт, 0 — свёрнут
            for c in others:
                if c.winfo_exists():
                    c.configure(height=oh)
                    c.grid_configure(pady=(0, round(gap * share)))
            if k < 1:
                self.root.after(10, frame)
            else:
                self._chart_anim = None
                if done:
                    done()

        frame()

    # ----- отчёт для ИИ -----

    def _copy_report(self) -> None:
        if self._report_busy:
            return
        Tooltip.hide()
        self._report_busy = True
        self.report_btn.set_text(self.t("app.report.busy"), enabled=False)
        threading.Thread(
            target=_report_worker, args=(self.t.lang, self._calls), name="report", daemon=True
        ).start()

    def _report_done(self, text, ok, err) -> None:
        self._report_busy = False
        self.report_btn.set_text(self.t("app.report.button"))
        if ok:
            ReportDialog(self.root, self.pal, self.fonts, self.s, self.t)
            return
        if text:
            self._show_report_text(text)
        else:
            from tkinter import messagebox

            messagebox.showerror(TITLE, self.t("report.failed"), parent=self.root)

    def _show_report_text(self, text: str) -> None:
        win = tk.Toplevel(self.root, bg=self.pal.bg)
        win.title(self.t("app.report.manual_title"))
        win.geometry(f"{self.px(720)}x{self.px(560)}")
        tk.Label(
            win,
            text=self.t("app.report.manual"),
            font=self.fonts.body(10),
            bg=self.pal.bg,
            fg=self.pal.text,
            wraplength=self.px(660),
            justify="left",
        ).pack(anchor="w", padx=self.px(16), pady=self.px(12))
        box = tk.Text(
            win,
            font=self.fonts.small(9),
            wrap="word",
            bg=self.pal.surface,
            fg=self.pal.text,
            relief="flat",
            padx=self.px(12),
            pady=self.px(12),
        )
        box.insert("1.0", text)
        box.pack(fill="both", expand=True, padx=self.px(16), pady=(0, self.px(16)))
        box.focus_set()
        box.tag_add("sel", "1.0", "end")

    # ----- наблюдение в фоне (ярлык в «Автозагрузке») -----

    def _start_background_check(self) -> None:
        threading.Thread(target=_background_worker, args=(self._calls,), daemon=True).start()

    def _background_known(self, enabled: bool | None) -> None:
        self.background_on = enabled
        sw = getattr(self, "background_switch", None)
        if sw is None or not sw.winfo_exists():
            return
        sw.set(bool(enabled))
        card = self.background_card
        name, _hint, widget = card.rows[0]
        card.rows[0] = (name, self._background_hint(), widget)
        card.redraw()

    def _toggle_background(self) -> None:
        from tkinter import messagebox

        from pulsr import autostart

        try:
            if self.background_on:
                autostart.disable()
            else:
                if not messagebox.askyesno(
                    self.t("app.background.confirm_title"),
                    self.t("app.background.confirm"),
                    parent=self.root,
                ):
                    self._background_known(self.background_on)  # переключатель — обратно
                    return
                autostart.enable()
        except Exception as e:
            log.exception("Автозапуск не переключён")
            messagebox.showerror(TITLE, self.t("app.background.failed", e=e), parent=self.root)
        self._start_background_check()

    # ----- закрытие и ошибки -----

    def _tk_error(self, exc, value, tb) -> None:
        log.error("Ошибка в окне", exc_info=(exc, value, tb))

    def close(self) -> None:
        if self._closing:
            return
        self._remember_window()
        self._closing = True
        if getattr(self, "update_ready", None) is not None:  # выход — поставить тихо, не открывая
            from pulsr import update

            try:
                update.launch_apply(self.update_ready[1], "none")
            except OSError:
                log.exception("Обновление при выходе не запустилось")
        self.live.stop()
        if self.tray:
            self.tray.stop()
        if self.observer:
            self.observer.stop()
        try:
            self.history.close()
        finally:
            self.root.destroy()


class _OkLine(Box):
    def __init__(self, master, pal, fonts, scale, text: str, level: str | None = None):
        super().__init__(master, pal, fonts, scale)
        self.line, self.level = text, level

    def draw(self, w: int) -> float:
        pad = self.px(20)
        x = pad
        if self.level:
            r = self.px(5)
            dot(self, pad + r, pad + self.px(5) + r, r, self.pal.level(self.level))
            x = pad + 2 * r + self.px(12)
        return self.text(
            x, pad, self.line, self.fonts.body(10), fill=self.pal.text, width=w - x - pad
        )


class _Observer:
    """Фоновое наблюдение в этом же процессе, если оно не запущено автозапуском."""

    def __init__(self, db_path: Path | None) -> None:
        from pulsr.config import app_dir
        from pulsr.runner import SingleInstance

        self.stop_event = threading.Event()
        self.runner = None
        self.lock = None
        self.thread = None
        if db_path is not None:
            return
        try:
            self.lock = SingleInstance(app_dir() / "run.lock")
        except OSError:
            log.info("Наблюдение уже работает отдельно — окно показывает его данные")
            return
        self.thread = threading.Thread(target=self._run, name="observer", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        from pulsr.runner import Runner

        try:
            runner = Runner(out=lambda text: log.info(text.strip()))
            self.runner = runner
        except Exception:
            log.exception("Фоновое наблюдение не запустилось")
            return
        try:
            runner.loop(self.stop_event)
        finally:
            runner.close()

    def refresh(self) -> None:
        """Пересчитать находки сейчас (например, после смены языка)."""
        if self.runner is not None:
            self.runner.wake()

    def stop(self) -> None:
        self.stop_event.set()
        if self.runner is not None:
            self.runner.wake()
        if self.thread is not None:
            self.thread.join(timeout=5)
        if self.lock is not None:
            self.lock.release()


# ---------- фоновые задачи (держат только очередь, не окно) ----------


def _report_worker(lang: str, calls: queue.Queue) -> None:
    from pulsr.clipboard import ClipboardError, copy_text
    from pulsr.report import collect_report_data, render

    text, ok, err = None, False, None
    try:
        text = render(collect_report_data(lang))
        try:
            copy_text(text)
            ok = True
        except ClipboardError as e:
            err = str(e)
    except Exception as e:
        log.exception("Отчёт для ИИ не собран")
        err = str(e)
    calls.put(("_report_done", (text, ok, err)))


def _background_worker(calls: queue.Queue) -> None:
    from pulsr import autostart, update

    try:
        if update.running_installed() and autostart.migrate():
            log.info("Автозапуск перенесён из Планировщика в папку «Автозагрузка»")
    except Exception:
        log.exception("Автозапуск не перенесён")
    try:
        enabled = autostart.is_enabled()
    except Exception:
        log.exception("Не удалось узнать состояние автозапуска")
        enabled = None
    calls.put(("_background_known", (enabled,)))


# ---------- вспомогательное ----------


def _update_worker(calls: queue.Queue, manual: bool = False) -> None:
    """Проверить; если Pulsr установлен — сразу скачать, проверить и распаковать.
    manual — человек нажал «Проверить сейчас»: ему нужен ответ и когда новой версии нет."""
    from pulsr import update

    failed = False
    try:
        info = update.check()
    except Exception:
        log.exception("Проверка обновлений")
        info, failed = None, True
    if info is None:
        if manual:
            calls.put(("_update_none", (failed or update.last_failed,)))
        return
    if info.zip and update.running_installed():
        try:
            calls.put(("_update_ready", (info, update.prepare(info))))
            return
        except Exception:
            log.exception("Обновление не скачалось — покажу ссылку на сайт")
    calls.put(("_update_found", (info,)))


def _care_worker(calls: queue.Queue) -> None:
    """Подсчёт места и список автозагрузки — в своём потоке, окно не ждёт."""
    space = startup = None
    try:
        from pulsr.sources.space import read_space

        space = read_space()
    except Exception:
        log.exception("Подсчёт места")
    try:
        from pulsr.sources.apps import friendly_name
        from pulsr.sources.startup import read_startup

        startup = read_startup(friendly_name)
    except Exception:
        log.exception("Список автозагрузки")
    calls.put(("_care_done", (space, startup)))


WEEK = 7 * 86400


def weekly_summary(history, tray, t, now: float, rules=None) -> str | None:
    """Показать сводку, если с прошлой прошла неделя. Возвращает текст (для тестов)."""
    if tray is None or not settings.get("weekly", True):
        return None
    last = settings.get("weekly_last")
    if not isinstance(last, (int, float)):
        settings.put("weekly_last", now)  # первая неделя — отсчёт с сегодняшнего дня
        return None
    if now - last < WEEK:
        return None
    settings.put("weekly_last", now)
    current = dashboard.build_findings(history, now, rules, t.lang)["current"]
    if not current:
        text = t("app.weekly.ok")
    else:
        text = t("app.weekly.some", n=t.plural("things", len(current)), first=current[0]["title"])
    tray.notify(t("app.weekly.title"), text, False)
    return text


def _zoom() -> float:
    return theme.BIG_TEXT_ZOOM if settings.get("big_text", False) else 1.0


def _click_unless_info(e, action: str) -> None:
    """Щелчок по карточке открывает окно Windows — но не щелчок по её значку «i»."""
    if "info" not in e.widget.gettags("current"):
        run_action(action)


def _has_battery() -> bool:
    try:
        import psutil

        return psutil.sensors_battery() is not None
    except Exception:
        return False


def _hide_tooltip_unless_info(e) -> None:
    """Щелчок мимо значка «i» закрывает подсказку. Щелчок по самому значку — нет:
    у Tk «break» в привязке элемента холста не останавливает привязки окна."""
    w = e.widget
    try:
        if isinstance(w, InfoButton):
            return
        if isinstance(w, tk.Canvas) and "info" in w.gettags("current"):
            return
    except tk.TclError:
        pass
    Tooltip.hide()


def _work_area() -> tuple[int, int, int, int] | None:
    """Рабочая область главного экрана без панели задач."""
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
    except (OSError, AttributeError):
        pass
    return None


def _families(root: tk.Tk) -> list[str]:
    import tkinter.font as tkfont

    return list(tkfont.families(root))


def _hwnd(root: tk.Tk) -> int:
    import ctypes

    return ctypes.windll.user32.GetParent(root.winfo_id())


def _asset(name: str) -> Path | None:
    path = resources.files("pulsr") / "assets" / name
    return Path(str(path)) if path.is_file() else None


def icon_path() -> Path | None:
    return _asset("pulsr.ico")


def _set_icon(root: tk.Tk) -> None:
    path = icon_path()
    if path:
        try:
            root.iconbitmap(default=str(path))
        except tk.TclError:
            log.debug("Значок не установлен", exc_info=True)


def _short_gpu(name: str) -> str:
    for junk in ("(R)", "(TM)", "(tm)", "NVIDIA ", "GeForce ", "Graphics", "GPU", "Laptop"):
        name = name.replace(junk, "")
    return " ".join(name.split())[:28] or "GPU"


def _short_disk(name: str) -> str:
    return name if len(name) <= 22 else name[:21] + "…"
