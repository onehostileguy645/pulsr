"""Языки интерфейса (i18n.LANGS). Все ключи на месте, подстановки совпадают,
находки и события переводятся, а окно переключает язык без перезапуска."""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from importlib import resources

import pytest

from pulsr import i18n
from pulsr import metrics as m
from pulsr.events import (
    APP_CRASH,
    BSOD,
    DISK,
    SHUTDOWN_SUBJECTS,
    UNEXPECTED,
    EventGroup,
    EventsReport,
)
from pulsr.findings import Context, evaluate, title_for
from pulsr.history import History
from pulsr.rules_config import load_rules

NOW = 1_800_000_000
CYRILLIC = re.compile(r"[а-яА-ЯёЁіїєґІЇЄҐ]")
PLACEHOLDER = re.compile(r"\{\w+\}")


def _flat(node, path=""):
    out = {}
    if isinstance(node, dict):
        for k, v in node.items():
            out.update(_flat(v, f"{path}.{k}" if path else k))
    elif isinstance(node, list) and all(isinstance(x, str) for x in node):
        out[path] = node
    elif isinstance(node, list):
        for i, x in enumerate(node):
            out.update(_flat(x, f"{path}[{i}]"))
    else:
        out[path] = node
    return out


def _raw(lang: str) -> dict:
    path = resources.files("pulsr") / "web" / "i18n" / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))


OTHER = [lang for lang in i18n.LANGS if lang != "ru"]


@pytest.mark.parametrize("lang", OTHER)
def test_translation_has_every_key_and_placeholder(lang):
    ru, other = _flat(_raw("ru")), _flat(_raw(lang))
    assert set(ru) == set(other), set(ru) ^ set(other)
    for key in ru:
        a = ru[key] if isinstance(ru[key], list) else [ru[key]]
        b = other[key] if isinstance(other[key], list) else [other[key]]
        assert sorted(PLACEHOLDER.findall(" ".join(map(str, a)))) == sorted(
            PLACEHOLDER.findall(" ".join(map(str, b)))
        ), key


@pytest.mark.parametrize("lang", [x for x in OTHER if x != "uk"])
def test_no_cyrillic_except_event_keys(lang):
    for key, value in _flat(_raw(lang)).items():
        if key.startswith("event_subjects.parts") or key.startswith("event_subjects.disk."):
            continue  # ключи этих словарей — русские названия из events.py, значения английские
        if key in ("lang",):
            continue
        text = " ".join(value) if isinstance(value, list) else str(value)
        # Подсказка выбора языка намеренно на трёх языках — её здесь нет, она в коде.
        assert not CYRILLIC.search(text), key


@pytest.mark.parametrize(
    ("lang", "n", "text"),
    [
        ("ru", 1, "1 раз"), ("ru", 3, "3 раза"), ("ru", 5, "5 раз"),
        ("uk", 1, "1 раз"), ("uk", 3, "3 рази"), ("uk", 11, "11 разів"),
        ("en", 1, "1 time"), ("en", 2, "2 times"),
        ("es", 1, "1 vez"), ("es", 3, "3 veces"),
        ("zh", 3, "3 次"), ("ko", 3, "3번"), ("ja", 3, "3回"),
        ("hi", 1, "1 बार"), ("hi", 3, "3 बार"),
    ],
)  # fmt: skip
def test_plurals(lang, n, text):
    from pulsr.gui.texts import Texts

    assert Texts(lang).plural("times", n).replace("\ufeff", "") == text  # метка Tk для хинди


def test_decimal_separator_follows_language():
    from pulsr.gui.texts import Texts, num

    Texts("en")
    assert num(12.5, 1) == "12.5"
    Texts("uk")
    assert num(12.5, 1) == "12,5"


@pytest.mark.parametrize(
    ("subject", "uk", "en"),
    [
        ("синий экран, код ошибки 0x9F", "синій екран, код помилки 0x9F",
         "blue screen, error code 0x9F"),
        ("неустранимая ошибка: память", "невиправна помилка: пам’ять",
         "uncorrectable error: memory"),
        ("game.exe — закрылась с ошибкой", "game.exe — закрилася з помилкою",
         "game.exe — closed with an error"),
        ("ошибка контроллера диска (диск 1)", "помилка контролера диска (диск 1)",
         "drive controller error (drive 1)"),
        ("компьютер выключился неправильно", "комп’ютер вимкнувся неправильно",
         "the computer shut down incorrectly"),
        ("выключился из-за перегрева", "вимкнувся через перегрів",
         "shut down because of overheating"),
        ("что-то новое", "что-то новое", "что-то новое"),  # незнакомое — как есть
    ],
)  # fmt: skip
def test_event_subjects_translate(subject, uk, en):
    assert i18n.translate_subject(subject, "uk") == uk
    assert i18n.translate_subject(subject, "en") == en
    assert i18n.translate_subject(subject, "ru") == subject


@pytest.fixture
def busy(tmp_path):
    h = History(tmp_path / "h.db")
    for i in range(16):
        values = {m.CPU_LOAD: 5, m.CPU_TEMP: 88, m.PASSIVE_LIMIT: 60, m.RAM: 97}
        values |= {m.disk("C:", "free_percent"): 3.0, m.disk("C:", "free_gb"): 7.5}
        h.add(NOW - 60 * i, values)
    yield h
    h.close()


def _events() -> EventsReport:
    t = datetime(2026, 12, 1, tzinfo=UTC)
    return EventsReport(
        7,
        t,
        [
            EventGroup(BSOD, "синий экран, код ошибки 0x124", 1, t, t, [], ""),
            EventGroup(UNEXPECTED, "компьютер выключился неправильно", 2, t, t, [], ""),
            EventGroup(DISK, "повреждена файловая система", 1, t, t, [], ""),
            EventGroup(APP_CRASH, "game.exe — закрылась с ошибкой", 4, t, t, [], ""),
        ],
        {},
    )


@pytest.mark.parametrize("lang", OTHER)
def test_findings_in_other_languages(tmp_path, busy, lang):
    ctx = Context(tjmax=100, uptime_days=9, form="laptop", events=_events(), lang=lang)
    found = evaluate(busy, ctx, load_rules(tmp_path / "нет.toml"), NOW)
    assert len(found) >= 8
    ru_texts = {
        f.title
        for f in evaluate(
            busy, Context(tjmax=100, uptime_days=9, form="laptop", events=_events()),
            load_rules(tmp_path / "нет.toml"), NOW,
        )
    }  # fmt: skip
    for f in found:
        assert f.title not in ru_texts, f.title  # переведено, а не русский текст
        text = " ".join([f.title, f.explanation, *f.check_first, f.evidence])
        if lang not in ("uk", "ru"):
            assert not CYRILLIC.search(text), text
    disk = next(f for f in found if f.rule_id == "disk_free:C:")
    want = {"uk": "7,5 ГБ", "es": "7,5 GB", "uz": "7,5 GB"}.get(lang, "7.5 GB")
    assert want in disk.explanation


@pytest.mark.parametrize("lang", ["ru", *OTHER])
def test_every_shutdown_cause_is_explained(lang):
    """У каждой причины есть перевод и объяснение. У синего экрана — своя находка."""
    d = _raw(lang)
    for key in SHUTDOWN_SUBJECTS:
        assert d["event_subjects"][f"shutdown_{key}"]
        assert bool(d["rules"]["unexpected"]["why"].get(key)) == (key != "bluescreen")


@pytest.mark.parametrize("lang", ["ru", "uk"])
def test_uptime_sentence_ends_with_a_full_stop(tmp_path, busy, lang):
    found = evaluate(busy, Context(uptime_days=9, lang=lang), load_rules(tmp_path / "нет"), NOW)
    text = next(f.explanation for f in found if f.rule_id == "uptime")
    assert ("9 дней. " if lang == "ru" else "9 днів. ") in text


@pytest.mark.parametrize("lang", list(i18n.LANGS))
def test_update_card_text_is_not_cut(lang):
    """Старая версия берёт с сайта не больше 300 знаков: целые пункты, а не полслова."""
    from pulsr import __version__
    from pulsr.update import parse
    from pulsr.whatsnew import items, summary

    lines, text = items(__version__, lang), summary(__version__, lang)
    assert text in [" ".join(lines[:n]) for n in range(1, len(lines) + 1)]
    doc = json.dumps({"version": "99.0", "notes": {lang: text}}).encode()
    assert parse(doc, "https://x.vercel.app/pulsr.json").notes[lang] == text


def test_title_for_rule_ids():
    assert title_for("disk_free:D:", "uk") == "Мало місця на диску D:"
    assert title_for("events:app:game.exe", "en") == "game.exe crashes often"
    assert title_for("ram", "ru") == "Не хватает оперативной памяти"
    assert title_for("unknown_rule", "ru") is None


def test_window_recounts_findings_in_chosen_language(tmp_path, busy):
    """Наблюдение записало находки по-русски, окно на украинском — пересчитывает само."""
    from dataclasses import asdict

    from pulsr import dashboard
    from pulsr.sources.base import DiskHealth

    rules = load_rules(tmp_path / "нет.toml")
    ctx = Context(tjmax=100, form="desktop", disk_health=[DiskHealth("SSD", "SSD", "Warning")])
    busy.set_state("findings", NOW, [asdict(f) for f in evaluate(busy, ctx, rules, NOW)])
    busy.set_state("context", NOW, {"tjmax": 100, "form": "desktop", "lang": "ru"})
    busy.set_state("disk_health", NOW, [asdict(d) for d in ctx.disk_health])
    ru = dashboard.build_findings(busy, NOW, rules, "ru")["current"]
    uk = dashboard.build_findings(busy, NOW, rules, "uk")["current"]
    assert {f["rule_id"] for f in ru} <= {f["rule_id"] for f in uk} | {"uptime"}
    titles = {f["title"] for f in uk}
    assert "Windows вважає, що з диском SSD щось не так" in titles
    assert "Бракує оперативної пам’яті" in titles


def test_runner_refreshes_findings_on_wake(tmp_path, monkeypatch):
    """Смена языка: окно будит наблюдение, и оно переписывает находки без нового замера."""
    import threading

    from pulsr import settings
    from pulsr.runner import Runner
    from pulsr.sampler import Tick

    monkeypatch.setattr(settings, "settings_path", lambda: tmp_path / "s.json")

    class Sampler:
        def tick(self):
            return Tick(metrics={m.RAM: 97.0, m.CPU_LOAD: 5.0})

        def close(self):
            pass

    h = History(tmp_path / "h.db", any_thread=True)  # наблюдение работает в своём потоке
    for i in range(20):
        h.add(int(time.time()) - 60 * (i + 1), {m.RAM: 97.0})
    runner = Runner(interval=3600, history=h, rules=load_rules(tmp_path / "нет.toml"),
                    sampler=Sampler(), out=lambda s: None)  # fmt: skip
    runner._slow_checks = lambda now: None
    settings.put("lang", "ru")
    stop = threading.Event()
    thread = threading.Thread(target=runner.loop, args=(stop,), daemon=True)
    thread.start()
    time.sleep(0.5)
    titles = lambda: {f["title"] for f in h.get_state("findings")[1]}  # noqa: E731
    assert "Не хватает оперативной памяти" in titles()
    settings.put("lang", "uk")
    runner.wake()
    time.sleep(0.5)
    assert "Бракує оперативної пам’яті" in titles()
    stop.set()
    runner.wake()
    thread.join(timeout=3)
    assert not thread.is_alive()
    h.close()


def test_actions_map():
    from pulsr.gui.window import actions_for

    assert actions_for("ram") == ("taskmgr",)
    assert actions_for("disk_free:C:") == ("storage",)
    assert actions_for("events:bsod") == ("update",)
    assert actions_for("uptime") == ()  # перезагрузку человек делает сам


def test_language_choice_order(tmp_path, monkeypatch):
    from pulsr import settings

    monkeypatch.setattr(settings, "settings_path", lambda: tmp_path / "s.json")
    monkeypatch.setattr(i18n, "windows_language", lambda: "uk")
    assert not i18n.language_chosen()
    assert i18n.current_language("en") == "en"  # config.toml, пока человек не выбрал
    assert i18n.current_language() == "uk"  # язык Windows
    settings.put("lang", "ru")
    assert i18n.language_chosen() and i18n.current_language("en") == "ru"
