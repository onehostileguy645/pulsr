"""Окно приложения, живой замер, установка и удаление — без настоящего железа и реестра."""

from __future__ import annotations

import threading
import time
import tkinter as tk

import pytest

from pulsr import install
from pulsr import metrics as m
from pulsr.gui.texts import Texts, num
from pulsr.history import History
from pulsr.live import LiveDisk, LiveGpu, LiveThread, LiveTick

# ---------- тексты ----------


@pytest.mark.parametrize(
    ("n", "text"),
    [(1, "1 раз"), (2, "2 раза"), (5, "5 раз"), (11, "11 раз"), (22, "22 раза"), (25, "25 раз")],
)
def test_plural(n, text):
    assert Texts("ru").plural("times", n) == text


def test_texts_fallbacks():
    t = Texts("xx")  # нет такого языка — русский
    assert t.lang == "ru"
    assert t("app.tabs.overview") == "Обзор"
    assert t("нет.такого.ключа") == "нет.такого.ключа"
    assert t.ago(time.time() - 30) == "только что"
    assert num(9.56, 1) == "9,6" and num(None) == "—"


# ---------- живой замер ----------


class FakeSampler:
    def __init__(self) -> None:
        self.reads = 0
        self.closed = False

    def read(self) -> LiveTick:
        self.reads += 1
        return LiveTick(
            ts=time.time(),
            cpu=20.0 + self.reads,
            board_temp=41.0,
            ram_percent=55.0,
            ram_used_gb=8.8,
            ram_total_gb=16.0,
            gpus=[LiveGpu("Intel(R) UHD Graphics", 3.0), LiveGpu("NVIDIA RTX 3050", asleep=True)],
            disks=[LiveDisk("C:", 120.0, 476.0), LiveDisk("D:", 2.0, 100.0)],
            uptime_s=3 * 86400,
        )

    def close(self) -> None:
        self.closed = True


def test_live_thread_sleeps_while_paused():
    sampler = FakeSampler()
    live = LiveThread(lambda: sampler, interval=0.05)
    live.start()
    time.sleep(0.3)
    assert sampler.reads == 0  # пока окно не показано — ничего не замеряем
    live.resume()
    time.sleep(0.4)
    reads = sampler.reads
    assert reads >= 3
    live.pause()
    time.sleep(0.2)
    paused_at = sampler.reads
    time.sleep(0.4)
    assert sampler.reads == paused_at  # свёрнуто — тишина
    tick, cpu, ram, gpu = live.snapshot()
    assert tick is not None and len(cpu) == len(ram) == len(gpu) >= 3
    live.stop()
    live.join(timeout=2)
    assert sampler.closed


def test_live_thread_survives_broken_sampler():
    class Broken:
        def read(self):
            raise RuntimeError("датчик сломался")

        def close(self):
            pass

    live = LiveThread(Broken, interval=0.02)
    live.start()
    live.resume()
    time.sleep(0.2)
    assert live.is_alive() and live.latest is None
    live.stop()
    live.join(timeout=2)


# ---------- окно ----------


@pytest.fixture
def root():
    r = None
    for _ in range(3):  # Tcl иногда не успевает прочитать свои файлы (антивирус их держит)
        try:
            r = tk.Tk()
            break
        except tk.TclError as e:
            error = e
            time.sleep(0.5)
    if r is None:
        pytest.skip(f"Tk недоступен: {error}")
    r.withdraw()
    errors: list = []
    r.report_callback_exception = lambda *exc: errors.append(exc)
    r.errors = errors
    import gc

    # Мусор от прошлых тестов (сотни окон Tk) убираем до теста, а не посреди него: иначе
    # сборщик может остановить главный цикл на доли секунды и сбить проверки плавности.
    gc.collect()
    gc.disable()
    try:
        yield r
    finally:
        gc.enable()
    try:
        r.destroy()
    except tk.TclError:
        pass
    del r
    # Убрать окна Tk здесь, в главном потоке. Иначе сборщик мусора может удалить их позже
    # в чужом потоке (например, в потоке веб-сервера из тестов панели), и Tcl аварийно падает.
    import gc

    gc.collect()


def fill_history(path, now):
    h = History(path)
    for i in range(30):
        ts = int(now) - 60 * i
        h.add(ts, {m.CPU_LOAD: 10 + i % 7, m.RAM: 60, m.BOARD_TEMP: 40 + i % 3,
                   m.disk("C:", "free_percent"): 25.0, m.disk("C:", "free_gb"): 120.0})  # fmt: skip
    h.set_state(
        "findings",
        int(now),
        [
            {
                "rule_id": "disk_free:D:",
                "severity": "red",
                "title": "Мало места на диске D:",
                "explanation": "Осталось 2 ГБ.",
                "check_first": ["Удалите ненужные файлы"],
                "evidence": "2 %",
            }
        ],
    )
    h.set_state("context", int(now), {"system_drive": "C:", "gpu_names": {}})
    h.set_state("disk_health", int(now), [{"name": "SSD", "health": "Healthy",
                                           "wear_percent": 3}])  # fmt: skip
    h.close()


def texts_on(canvas: tk.Canvas) -> str:
    return " ".join(
        canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"
    )


def wait_anim(root, app, limit: float = 5.0) -> None:
    """Дождаться конца анимации графика (под нагрузкой кадры идут реже)."""
    end = time.monotonic() + limit
    while getattr(app, "_chart_anim", None) and time.monotonic() < end:
        root.update()
        time.sleep(0.01)
    pump(root, 0.05)


def pump(root, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def test_window_shows_live_values_and_findings(root, tmp_path):
    from pulsr.gui import window

    db = tmp_path / "h.db"
    fill_history(db, time.time())
    sampler = FakeSampler()
    app = window.App(root, db_path=db, live_factory=lambda: sampler, observe=False, tray=False)
    root.deiconify()
    root.geometry("1100x800")
    app.live.interval = 0.05
    pump(root, 1.6)
    assert sampler.reads >= 1
    cpu = texts_on(app.card_cpu)
    assert "Процессор" in cpu and "%" in cpu and "в корпусе" in cpu
    assert "55 %" in texts_on(app.card_ram)
    gpu = texts_on(app.card_gpu)
    assert "3 %" in gpu and "спит" in gpu  # NVIDIA спит, Intel работает
    disks = texts_on(app.card_disks)
    assert "C:" in disks and "Windows" in disks and "2,0 ГБ" in disks
    assert "В порядке" in texts_on(app.card_health)
    assert "3 дня" in texts_on(app.card_uptime)
    assert "Есть проблема" in texts_on(app.status_box)
    finding = app.findings_box.winfo_children()[0]
    assert "Мало места на диске D:" in texts_on(finding)
    assert "Удалите ненужные файлы" not in texts_on(finding)
    app._toggle_finding("disk_free:D:")
    pump(root, 0.2)
    assert "Удалите ненужные файлы" in texts_on(app.findings_box.winfo_children()[0])

    app.show_page("history")
    pump(root, 0.3)
    assert app.live.paused  # на других вкладках живой замер спит
    assert "cpu_load" in app.charts
    app.charts["cpu_load"].event_generate("<Motion>", x=300, y=150)
    app.show_page("journal")
    pump(root, 0.3)
    app.show_page("overview")
    pump(root, 1.3)
    assert not app.live.paused
    assert root.errors == []
    app.close()
    app.live.join(timeout=2)
    assert sampler.closed


def test_window_with_empty_history(root, tmp_path):
    from pulsr.gui import window

    app = window.App(root, db_path=tmp_path / "empty.db", live_factory=FakeSampler,
                     observe=False, tray=False)  # fmt: skip
    pump(root, 0.5)
    assert "Первая проверка" in texts_on(app.status_box)
    app.show_page("history")
    app.show_page("journal")
    pump(root, 0.3)
    assert root.errors == []
    app.close()


# ---------- установка ----------


class FakeReg:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ, REG_DWORD = 1, 4

    def __init__(self) -> None:
        self.keys: dict[str, dict] = {}

    def CreateKey(self, root, key):  # noqa: N802 — как в winreg
        store = self.keys.setdefault(key, {})

        class Key:
            def __enter__(self_inner):
                return store

            def __exit__(self_inner, *a):
                return False

        return Key()

    def SetValueEx(self, store, name, _r, _kind, value):  # noqa: N802
        store[name] = value

    def DeleteKey(self, root, key):  # noqa: N802
        self.keys.pop(key)


@pytest.fixture
def fake_system(tmp_path, monkeypatch):
    local, roaming, desk = tmp_path / "Local", tmp_path / "Roaming", tmp_path / "Desktop"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setattr(install, "desktop_link", lambda: desk / "pulsr.lnk")
    package = tmp_path / "распаковано" / "Pulsr"
    (package / "python").mkdir(parents=True)
    (package / "python" / "pythonw.exe").write_bytes(b"MZ")
    (package / "app" / "pulsr" / "assets").mkdir(parents=True)
    (package / "app" / "pulsr" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(install, "package_root", lambda: package)
    links: dict = {}

    def fake_shortcut(lnk, **kw):
        lnk.parent.mkdir(parents=True, exist_ok=True)
        lnk.write_bytes(b"lnk")
        links[lnk] = kw

    import pulsr.shortcut

    monkeypatch.setattr(pulsr.shortcut, "create_shortcut", fake_shortcut)
    reg = FakeReg()
    monkeypatch.setattr(install, "winreg", reg)
    import pulsr.legacy

    monkeypatch.setattr(pulsr.legacy, "winreg", reg)  # реестр — только поддельный
    removed: list = []
    monkeypatch.setattr(install, "_remove_after_exit", lambda folders: removed.extend(folders))
    stopped: list = []
    monkeypatch.setattr(
        install, "_stop_installed_copies", lambda folder=None: stopped.append(folder)
    )
    import pulsr.autostart

    monkeypatch.setattr(pulsr.autostart, "is_enabled", lambda: False)
    return {"links": links, "reg": reg, "removed": removed, "desk": desk, "stopped": stopped}


def test_upgrade_from_pcdoctor_moves_everything(fake_system):
    """До 3.0 программа звалась pcdoctor: установка Pulsr забирает историю, настройки,
    ярлык на рабочем столе и автозапуск, а старое убирает."""
    from pulsr import legacy
    from pulsr.config import app_dir

    old_data = legacy.old_data_dir()
    old_data.mkdir(parents=True)
    (old_data / "history.db").write_bytes(b"history")
    (old_data / "settings.json").write_text('{"lang": "uk"}', encoding="utf-8")
    (old_data / "logs").mkdir()
    (legacy.old_install_dir() / "python").mkdir(parents=True)
    desk = fake_system["desk"]
    desk.mkdir(parents=True)
    old_desk = desk / "pcdoctor.lnk"
    old_desk.write_bytes(b"lnk")
    for link in (legacy.old_start_menu_link(), legacy.old_startup_link()):
        link.parent.mkdir(parents=True, exist_ok=True)
        link.write_bytes(b"lnk")
    fake_system["reg"].keys[legacy.OLD_UNINSTALL_KEY] = {"DisplayName": "pcdoctor"}
    runs: list = []
    import subprocess

    original = subprocess.run
    subprocess.run = lambda args, **kw: runs.append(args)
    try:
        install.install(install.Options(desktop=False, autostart=False))
    finally:
        subprocess.run = original

    assert (app_dir() / "history.db").read_bytes() == b"history"
    assert (app_dir() / "settings.json").is_file() and not (app_dir() / "logs").exists()
    assert desk / "pulsr.lnk" in fake_system["links"]  # был ярлык на столе — остался
    assert any("autostart" in a for a in runs)  # был автозапуск — включён для Pulsr
    assert not old_desk.exists() and not legacy.old_start_menu_link().exists()
    assert not legacy.old_startup_link().exists()
    assert legacy.OLD_UNINSTALL_KEY not in fake_system["reg"].keys
    assert legacy.old_install_dir() in fake_system["stopped"]
    assert set(fake_system["removed"]) == {legacy.old_install_dir(), old_data}


def test_old_data_never_overwrites_new_history(tmp_path):
    from pulsr import legacy

    old, new = tmp_path / "pcdoctor", tmp_path / "Pulsr"
    old.mkdir()
    new.mkdir()
    (old / "history.db").write_bytes(b"old")
    (new / "history.db").write_bytes(b"new")
    assert legacy.move_data(old, new) == []
    assert (new / "history.db").read_bytes() == b"new"


def test_install_and_uninstall(fake_system):
    py = install.install(install.Options(desktop=True, autostart=False))
    target = install.install_dir()
    assert py == target / "python" / "pythonw.exe" and py.is_file()
    assert (target / "app" / "pulsr" / "__init__.py").is_file()
    links = fake_system["links"]
    assert install.start_menu_link() in links and fake_system["desk"] / "pulsr.lnk" in links
    args = links[install.start_menu_link()]
    assert args["target"] == py and args["arguments"] == "-m pulsr"
    entry = fake_system["reg"].keys[install.UNINSTALL_KEY]
    assert entry["DisplayName"] == "Pulsr"
    assert entry["UninstallString"].endswith("-m pulsr uninstall")

    before = len(fake_system["stopped"])
    install.install(install.Options(desktop=False))  # повторная установка = обновление
    assert install.is_installed()
    # Обновление сначала закрывает работающий Pulsr, иначе его файлы заняты.
    assert len(fake_system["stopped"]) > before

    install.uninstall(remove_data=False)
    assert install.UNINSTALL_KEY not in fake_system["reg"].keys
    assert not install.start_menu_link().exists()
    assert fake_system["removed"] == [target]


def test_uninstall_can_remove_history(fake_system):
    install.install(install.Options(desktop=False))
    from pulsr.config import app_dir

    app_dir().mkdir(parents=True)
    install.uninstall(remove_data=True)
    assert app_dir() in fake_system["removed"]


def test_remove_after_exit_only_touches_own_folders(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(install.subprocess, "Popen", lambda *a, **k: calls.append(a))
    install._remove_after_exit([tmp_path / "чужая папка", tmp_path])
    assert calls == []


def test_real_shortcut_has_app_id(tmp_path):
    from pulsr.shortcut import create_shortcut

    lnk = tmp_path / "ярлык.lnk"
    create_shortcut(lnk, tmp_path / "pythonw.exe", "-m pulsr", description="тест")
    data = lnk.read_bytes()
    assert "Pulsr.app".encode("utf-16-le") in data
    assert "-m pulsr".encode("utf-16-le") in data


def test_icon_is_valid_ico():
    from pulsr.gui.window import icon_path

    path = icon_path()
    assert path is not None
    data = path.read_bytes()
    assert data[:4] == b"\0\0\1\0" and int.from_bytes(data[4:6], "little") >= 6


def test_app_is_default_command(monkeypatch):
    from pulsr import cli

    called = threading.Event()
    import pulsr.gui.main

    monkeypatch.setattr(
        pulsr.gui.main, "run_app", lambda db_path=None, tray_only=False: called.set() or 0
    )
    assert cli.main([]) == 0
    assert called.is_set()


def test_removal_command_quotes_paths_for_cmd(tmp_path):
    folder = tmp_path / "папка с пробелом" / "Pulsr"
    line = install.removal_command([folder])
    assert line.startswith('"') and " /d /s /c " in line
    assert f'rmdir /s /q "{folder}"' in line and '\\"' not in line


# ---------- тема, значок возле часов ----------


def test_theme_setting_roundtrip(tmp_path):
    from pulsr import settings

    path = tmp_path / "settings.json"
    assert settings.theme(path) == "system"
    settings.put("theme", "dark", path)
    assert settings.theme(path) == "dark"
    path.write_text("{испорчено", encoding="utf-8")
    assert settings.theme(path) == "system"  # испорченный файл не роняет


def test_theme_switch_rebuilds_window(root, tmp_path, monkeypatch):
    from pulsr import settings
    from pulsr.gui import window

    monkeypatch.setattr(settings, "settings_path", lambda: tmp_path / "settings.json")
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler,
                     observe=False, tray=False)  # fmt: skip
    pump(root, 0.3)
    was_dark = app.pal.dark
    app.show_page("journal")
    app.theme_switch.toggle()
    pump(root, 0.3)
    assert app.pal.dark is not was_dark
    assert settings.theme() == ("dark" if not was_dark else "light")
    assert app.page == "journal" and app.theme_switch.value is app.pal.dark
    assert root.errors == []
    app.close()


def test_close_button_without_tray_quits(root, tmp_path):
    from pulsr.gui import window

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler,
                     observe=False, tray=False)  # fmt: skip
    app.hide_to_tray()  # значка нет — крестик просто закрывает, невидимым не остаётся
    assert app._closing


def test_real_tray_icon_appears_and_goes_away():
    import ctypes

    from pulsr.gui.tray import Tray
    from pulsr.gui.window import _asset, icon_path

    opened = []
    for _ in range(2):  # второй раз в том же процессе — проверка перерегистрации класса окна
        tray = Tray({"ok": icon_path(), "red": _asset("tray-red.ico")}, "Pulsr — тест",
                    {"open": "Открыть", "quit": "Выйти"}, opened.append, opened.append)  # fmt: skip
        tray.start()
        assert tray.ready.wait(5) and tray.ok
        hwnd = tray.hwnd
        assert hwnd and ctypes.windll.user32.IsWindow(hwnd)
        # (FindWindowW тут не годится: установленная Pulsr может сидеть у часов)
        tray.set_status("red", "Pulsr — есть проблема")
        time.sleep(0.2)
        tray.stop()
        assert not tray.is_alive()
        assert not ctypes.windll.user32.IsWindow(hwnd)


# ---------- подсказки, прокрутка, батарея, программы ----------


def test_tooltip_survives_card_redraw(root):
    """Карточка перерисовывается каждую секунду — подсказка у того же значка не мигает."""
    from pulsr.gui import theme
    from pulsr.gui.widgets import Tooltip, show_tooltip

    pal, fonts = theme.LIGHT, theme.make_fonts(set(root.tk.call("font", "families")))
    root.deiconify()
    c = tk.Canvas(root, width=200, height=100)
    c.pack()
    root.update()
    show_tooltip(c, "Процессор — это мозг", pal, fonts, 1.0, (10, 10, 24, 24))
    first = Tooltip.current
    assert first is not None
    for _ in range(3):  # «перерисовка»: тот же значок снова сообщает «мышь над ним»
        show_tooltip(c, "Процессор — это мозг", pal, fonts, 1.0, (10, 10, 24, 24))
    assert Tooltip.current is first
    show_tooltip(c, "Процессор — это мозг", pal, fonts, 1.0, (10, 10, 24, 24), pinned=True)
    assert Tooltip.current is first and first.pinned
    show_tooltip(c, "Память — это стол", pal, fonts, 1.0, (60, 10, 74, 24))
    assert Tooltip.current is not first
    Tooltip.hide()
    assert Tooltip.current is None


def test_page_scrolls_smoothly_by_pixels(root):
    from pulsr.gui import theme
    from pulsr.gui.window import Page

    root.deiconify()
    root.geometry("400x300")
    page = Page(root, theme.LIGHT, 1.0)
    page.pack(fill="both", expand=True)
    tk.Frame(page.body, height=2000, width=300).pack()
    pump(root, 0.2)
    page.scroll_wheel(-120)  # одна «защёлка» колеса вниз
    pump(root, 0.4)
    assert 100 <= page._top() <= 160
    page.scroll_wheel(-12)  # тачпад: маленький шаг — маленький сдвиг
    pump(root, 0.3)
    assert 0 < page._top() - 130 <= 20
    page.to_edge(True)
    pump(root, 0.6)
    assert page._top() == page._limit()
    page.scroll_wheel(120 * 50)  # далеко за край — останавливается в начале
    pump(root, 0.8)
    assert page._top() == 0
    assert root.errors == []


def test_battery_card_and_apps_list(root, tmp_path, monkeypatch):
    from pulsr.gui import window
    from pulsr.sources.apps import AppUsage
    from pulsr.sources.battery import BatteryInfo

    class LaptopSampler(FakeSampler):
        def read(self) -> LiveTick:
            tick = super().read()
            tick.battery = BatteryInfo(12.0, False, 50 * 60, 68000, 30000, 820)
            tick.apps = [
                AppUsage("Google Chrome", 23.4, 2300.0, 14),
                AppUsage("Microsoft Defender Antimalware Service", 4.0, 250.0, 1),
            ]
            return tick

    monkeypatch.setattr(window, "_has_battery", lambda: True)
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=LaptopSampler,
                     observe=False, tray=False)  # fmt: skip
    root.deiconify()
    root.geometry("1100x800")
    app.live.interval = 0.05
    pump(root, 1.6)
    battery = texts_on(app.card_battery)
    assert "12 %" in battery and "50 мин" in battery and "44 %" in battery
    apps = texts_on(app.apps_box)
    assert "Google Chrome" in apps and "23 %" in apps and "2,2 ГБ" in apps
    assert "Антивирус Windows" in apps
    assert root.errors == []
    app.close()


def test_apps_sampler_merges_same_names(monkeypatch):
    from pulsr.sources import apps

    snaps = iter([
        {10: ("python.exe", 0, 10 * apps.MB), 11: ("pythonw.exe", 0, 20 * apps.MB),
         12: ("svchost.exe", 0, 99 * apps.MB)},
        {10: ("python.exe", 10_000_000, 10 * apps.MB), 11: ("pythonw.exe", 0, 20 * apps.MB),
         12: ("svchost.exe", 0, 99 * apps.MB)},
    ])  # fmt: skip
    monkeypatch.setattr(apps, "snapshot", lambda: next(snaps))
    monkeypatch.setattr(apps, "friendly_name", lambda exe, fallback: "Python")
    sampler = apps.AppsSampler()
    sampler._own = set()
    sampler._exe_of = lambda pid: ""
    sampler.read()
    sampler._prev_at -= 1.0  # будто прошла секунда
    rows = sampler.read()
    assert [r.name for r in rows] == ["Python"]  # svchost скрыт, две части слиты
    assert rows[0].processes == 2 and round(rows[0].memory_mb) == 30
    assert rows[0].cpu > 0


def test_care_page_internet_card_and_update_banner(root, tmp_path, monkeypatch):
    from pulsr.gui import window
    from pulsr.sources.space import FolderSize
    from pulsr.sources.startup import StartupItem
    from pulsr.update import UpdateInfo

    class NetSampler(FakeSampler):
        def read(self) -> LiveTick:
            tick = super().read()
            tick.net = "local"
            return tick

    def fake_care(calls):
        space = [FolderSize("downloads", 3 * 1024**3, 900), FolderSize("bin", 5 * 1024**2, 2),
                 FolderSize("temp", 700 * 1024**2, 40, complete=False)]  # fmt: skip
        items = [StartupItem("Telegram Desktop", True, ""), StartupItem("Steam", False, "")]
        calls.put(("_care_done", (space, items)))

    monkeypatch.setattr(window, "_care_worker", fake_care)
    monkeypatch.setattr(window.settings, "settings_path", lambda: tmp_path / "settings.json")
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=NetSampler, observe=False,
                     tray=False)  # fmt: skip
    root.deiconify()
    root.geometry("1100x800")
    app.live.interval = 0.05
    pump(root, 1.6)
    assert "Без интернета" in texts_on(app.card_net)
    app._update_found(UpdateInfo("9.0", "https://example.vercel.app/", {"ru": "Новое"}))
    pump(root, 0.2)
    banner = app.update_slot.winfo_children()[0]
    assert "9.0" in texts_on(banner) and "Новое" in texts_on(banner)
    app.show_page("care")
    pump(root, 0.5)
    care = texts_on(app.space_box)
    assert "3,0 ГБ" in care and "не меньше 700 МБ" in care
    startup = texts_on(app.startup_box)
    assert "1 программа" in startup and "Steam" in startup and "выключено" in startup
    app._set_big_text(True)
    pump(root, 0.5)
    assert app.fonts.zoom > 1 and app.page == "care"
    app._set_big_text(False)
    assert root.errors == []
    app.close()


def test_update_apply_installs_and_restarts(fake_system, monkeypatch):
    """Новая версия ставит себя поверх старой и запускает Pulsr снова (без настоящей
    установки: папки, реестр и ярлыки ненастоящие)."""
    from pulsr import settings, update

    started: list = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda args, **kw: started.append(args))
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    assert update.apply(wait_pid=2**31 - 7, start="tray") == 0  # такого процесса нет
    target = install.install_dir()
    assert (target / "app" / "pulsr" / "__init__.py").is_file()
    assert fake_system["stopped"]  # перед заменой файлов закрыл старые копии
    assert started and started[0][-2:] == ["app", "--tray"]
    assert started[0][0] == str(target / "python" / "pythonw.exe")
    assert settings.get("just_updated")
    assert fake_system["reg"].keys[install.UNINSTALL_KEY]["DisplayVersion"]


def test_ready_update_banner_and_quiet_apply(root, tmp_path, monkeypatch):
    from pulsr import update
    from pulsr.gui import window
    from pulsr.update import UpdateInfo

    launched: list = []
    monkeypatch.setattr(update, "launch_apply", lambda path, start: launched.append(start))
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    pump(root, 0.3)
    app._update_ready(UpdateInfo("9.0", "https://x.vercel.app/", {}), tmp_path)
    pump(root, 0.2)
    banner = texts_on(app.update_slot.winfo_children()[0])
    assert "9.0" in banner and "уже скачана" in banner
    assert launched == []  # окно открыто — сама не перезапускается
    app._apply_update("app")
    assert launched == ["app"] and app._closing
    assert root.errors == []


def test_chart_grows_on_click_and_goes_back(root, tmp_path):
    from pulsr.gui import window

    db = tmp_path / "h.db"
    fill_history(db, time.time())
    app = window.App(root, db_path=db, live_factory=FakeSampler, observe=False, tray=False)
    root.deiconify()
    root.geometry("1100x800")
    app.show_page("history")
    pump(root, 0.4)
    ids = list(app.charts)
    assert len(ids) >= 2
    first, second = app.charts[ids[0]], app.charts[ids[1]]
    small_w, small_h = first.winfo_width(), first.winfo_height()
    assert first.grid_info()["row"] == second.grid_info()["row"]  # пара в одной строке
    clock = [time.monotonic()]
    real = window.time.monotonic
    window.time.monotonic = lambda: clock[0]  # своё время: нагрузка на ПК не влияет на кадры
    try:
        first.event_generate("<Button-1>", x=40, y=200)
        widths, others_h = [], []
        for _ in range(12):
            clock[0] += 0.03
            pump(root, 0.03)
            widths.append(first.winfo_width())
            others_h.append(second.winfo_height())
    finally:
        window.time.monotonic = real
    full = app.charts_grid.winfo_width()
    assert any(small_w + 20 < w < full - 20 for w in widths), (small_w, full, widths)
    assert widths == sorted(widths)  # только растёт, без скачков назад
    assert app.chart_big == ids[0]
    assert first.winfo_width() >= app.charts_grid.winfo_width() - 2
    assert first.winfo_height() > small_h * 1.3
    assert any(1 < h < small_h - 20 for h in others_h)  # остальные сворачивались плавно
    assert second.grid_info() == {} and not second.winfo_ismapped()  # и спрятались
    clock = [time.monotonic()]
    window.time.monotonic = lambda: clock[0]
    try:
        first.event_generate("<Button-1>", x=40, y=200)
        clock[0] += 0.12
        pump(root, 0.05)
        assert second.winfo_ismapped() and 1 < second.winfo_height() < small_h  # раскрывается
        clock[0] += 1.0
        pump(root, 0.1)
    finally:
        window.time.monotonic = real
    wait_anim(root, app)
    assert app.chart_big is None
    assert second.winfo_height() == small_h
    assert abs(first.winfo_width() - small_w) <= 2 and first.winfo_height() == small_h
    assert first.grid_info()["row"] == second.grid_info()["row"]
    assert root.errors == []
    app.close()


def test_page_scroll_keeps_moving_between_wheel_notches(root, tmp_path):
    """Щелчки колеса раз в 90 мс: страница не должна останавливаться между ними."""
    from pulsr.gui import window

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    root.deiconify()
    root.geometry("1100x600")
    app.show_page("help")
    pump(root, 0.3)
    page = app.pages["help"]
    assert page._limit() > 600
    tops, end = [], time.monotonic() + 0.9
    next_notch = 0.0
    start = time.monotonic()
    while time.monotonic() < end:
        if time.monotonic() - start >= next_notch and next_notch < 0.5:
            page.scroll_wheel(-120)
            next_notch += 0.09
        root.update()
        tops.append((time.monotonic() - start, page._top()))
        time.sleep(0.004)
    moving = [t for t, _ in tops if t < 0.5]
    # в окнах по 40 мс за время прокрутки страница сдвигается; одно «медленное» окно
    # прощаем — когда весь набор тестов грузит процессор, кадр иногда опаздывает
    stuck = []
    for w0 in [x / 100 for x in range(2, 50, 4)]:
        seg = [top for t, top in tops if w0 <= t < w0 + 0.04]
        if not (seg and seg[-1] > seg[0]):
            stuck.append((w0, seg))
    assert len(stuck) <= 1, stuck
    assert moving
    assert root.errors == []
    app.close()


def test_background_notice_and_whats_new(root, tmp_path, monkeypatch):
    from pulsr import settings
    from pulsr.gui import window

    class Tray:
        def __init__(self):
            self.notes = []

        def notify(self, title, text, warning=False):
            self.notes.append(title)

        def stop(self):
            pass

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    app.tray = Tray()
    root.deiconify()
    pump(root, 0.2)
    app.hide_to_tray()
    assert app.tray.notes == ["Pulsr работает в фоне"]
    app.show_window()
    app.hide_to_tray()  # сразу ещё раз — без второго уведомления
    assert len(app.tray.notes) == 1
    app._notice_at -= 60
    app.show_window()
    root.iconify()
    pump(root, 0.4)
    assert len(app.tray.notes) == 2
    root.deiconify()
    pump(root, 0.2)

    settings.put("just_updated", "2.4.0")
    app._greet_update()
    pump(root, 0.4)
    dialogs = [w for w in root.winfo_children() if isinstance(w, window.WhatsNewDialog)]
    assert dialogs and settings.get("just_updated") is None
    text = " ".join(
        str(w.cget("text")) for w in dialogs[0].winfo_children()[0].winfo_children()
        if isinstance(w, tk.Label)
    )  # fmt: skip
    assert "Что нового в версии" in text
    dialogs[0].close()
    assert root.errors == []
    app.close()


class QuietTray:
    """Значок возле часов, который только запоминает уведомления."""

    def __init__(self):
        self.notes = []

    def notify(self, title, text, warning=False, on_click=None):
        self.notes.append(title)

    def set_status(self, *args):
        pass

    def stop(self):
        pass


def test_maximized_window_is_as_alive_as_a_normal_one(root, tmp_path):
    """На весь экран показания замирали, а «Что нового» не открывалось."""
    from pulsr import settings
    from pulsr.gui import window

    db = tmp_path / "h.db"
    fill_history(db, time.time())
    app = window.App(root, db_path=db, live_factory=FakeSampler, observe=False, tray=False)
    app.tray = QuietTray()
    root.deiconify()
    pump(root, 0.2)
    root.state("zoomed")
    pump(root, 0.4)
    assert not app.live.paused
    settings.put("just_updated", "3.0.0")
    app._greet_update()
    pump(root, 0.3)
    dialogs = [w for w in root.winfo_children() if isinstance(w, window.WhatsNewDialog)]
    assert dialogs
    dialogs[0].close()

    # спрятали в значок или свернули — вернётся таким же большим
    app.hide_to_tray()
    assert app.live.paused
    app.show_window()
    pump(root, 0.3)
    assert root.state() == "zoomed" and not app.live.paused
    root.iconify()
    pump(root, 0.3)
    app.show_window()
    pump(root, 0.3)
    assert root.state() == "zoomed" and not app.live.paused
    # обычное окно от этого большим не становится
    root.state("normal")
    pump(root, 0.3)
    app.hide_to_tray()
    app.show_window()
    pump(root, 0.3)
    assert root.state() == "normal"
    assert root.errors == []
    app.close()


def test_start_in_tray_stays_hidden_after_maximized(root, tmp_path, monkeypatch):
    """В прошлый раз окно было на весь экран, а сегодня Windows запустила программу тихо."""
    from pulsr import settings
    from pulsr.gui import window

    settings.put("lang", "ru")
    settings.put("window", [1000, 700, 60, 50, True])
    monkeypatch.setattr(window.App, "_start_tray", lambda self: setattr(self, "tray", QuietTray()))
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=True, start_hidden=True)  # fmt: skip
    pump(root, 0.5)
    assert app.hidden and root.state() == "withdrawn"
    app.show_window()
    pump(root, 0.3)
    assert root.state() == "zoomed"
    assert root.errors == []
    app.close()


def test_quiet_update_waits_from_the_moment_the_window_is_hidden(root, tmp_path, monkeypatch):
    from pulsr.gui import window
    from pulsr.update import UpdateInfo

    monkeypatch.setattr(window.App, "UPDATE_FALLBACK_MS", 400)
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    app.tray = QuietTray()
    applied: list = []
    monkeypatch.setattr(app, "_apply_update", applied.append)
    root.deiconify()
    pump(root, 0.2)
    app._update_ready(UpdateInfo("9.2", "https://x.vercel.app/", {}), tmp_path)
    pump(root, 0.7)
    assert applied == []  # окно открыто — человек решает сам
    app.hide_to_tray()
    pump(root, 0.15)
    app.show_window()
    pump(root, 0.6)
    assert applied == []  # открыли раньше срока — отсчёт сброшен
    app.hide_to_tray()
    pump(root, 0.7)
    assert applied == ["tray"]  # раньше здесь не происходило ничего и никогда
    assert root.errors == []
    app.update_ready = None
    app.close()


def test_journal_shows_local_time(root, tmp_path):
    from datetime import UTC, datetime

    from pulsr.events import SHUTDOWN_SUBJECTS, UNEXPECTED, EventGroup, EventsReport
    from pulsr.events_text import to_json_dict
    from pulsr.gui import window

    when = datetime.now(UTC).replace(microsecond=0)
    group = EventGroup(UNEXPECTED, SHUTDOWN_SUBJECTS["overheat"], 1, when, when, [], "")
    db = tmp_path / "h.db"
    fill_history(db, time.time())
    h = History(db)
    h.set_state("events", int(time.time()), to_json_dict(EventsReport(7, when, [group], {})))
    h.close()
    app = window.App(root, db_path=db, live_factory=FakeSampler, observe=False, tray=False)
    root.deiconify()
    app.show_page("journal")
    pump(root, 0.4)

    def boxes(widget):
        for child in widget.winfo_children():
            if isinstance(child, window.EventBox):
                yield child
            yield from boxes(child)

    box = next(b for b in boxes(root) if "Неожиданные выключения" in texts_on(b))
    if "перегрева" not in texts_on(box):  # раскрыть карточку
        app.expanded_events.add(UNEXPECTED)
        app._render_journal()
        pump(root, 0.2)
        box = next(b for b in boxes(root) if "Неожиданные выключения" in texts_on(b))
    text = texts_on(box)
    assert "выключился из-за перегрева" in text
    assert datetime.fromtimestamp(when.timestamp()).strftime("%Y-%m-%d %H:%M") in text
    assert window.event_time("мусор") == "" and window.event_time(None) == ""
    assert root.errors == []
    app.close()


@pytest.mark.parametrize(
    ("found", "head"),
    [
        (["Healthy", "Unknown"], "В порядке"),  # флешка, о которой Windows ничего не знает
        (["Healthy", "Warning"], "Есть предупреждения"),
        (["Warning", "Unhealthy", "Healthy"], "Неисправен"),
        (["Unknown"], "Неизвестно"),
    ],
)
def test_disks_headline_is_the_worst_known(root, tmp_path, found, head):
    from dataclasses import asdict

    from pulsr.gui import window
    from pulsr.sources.base import DiskHealth

    db = tmp_path / "h.db"
    fill_history(db, time.time())
    h = History(db)
    disks = [asdict(DiskHealth(f"Диск {i}", "SSD", health)) for i, health in enumerate(found)]
    h.set_state("disk_health", int(time.time()), disks)
    h.close()
    app = window.App(root, db_path=db, live_factory=FakeSampler, observe=False, tray=False)
    pump(root, 0.4)
    assert app.card_health.headline == head
    assert root.errors == []
    app.close()


def test_shortcuts_and_window_memory(root, tmp_path):
    from pulsr import settings
    from pulsr.gui import window

    db = tmp_path / "h.db"
    fill_history(db, time.time())
    app = window.App(root, db_path=db, live_factory=FakeSampler, observe=False, tray=False)
    root.deiconify()
    root.geometry("1000x700+60+50")
    pump(root, 0.3)

    def key(seq):  # синтетические клавиши доходят только до окна в фокусе
        root.focus_force()
        pump(root, 0.05)
        (root.focus_get() or root).event_generate(seq)

    key("<Control-Key-2>")
    pump(root, 0.3)
    assert app.page == "history"
    first = next(iter(app.charts))
    app._chart_toggle(first)
    wait_anim(root, app)
    assert app.chart_big == first
    key("<Escape>")
    pump(root, 0.05)
    wait_anim(root, app)
    assert app.chart_big is None
    key("<F5>")
    pump(root, 0.2)
    key("<Control-Key-6>")
    pump(root, 0.2)
    assert app.page == "help"
    app._remember_window()
    w, h, x, y, zoomed = settings.get("window")
    assert (w, h, zoomed) == (1000, 700, False) and settings.get("page") == "help"
    assert root.errors == []
    app.close()


def test_update_toast_and_clickable_notification(root, tmp_path, monkeypatch):
    from pulsr import update
    from pulsr.gui import window
    from pulsr.update import UpdateInfo

    launched: list = []
    monkeypatch.setattr(update, "launch_apply", lambda path, start: launched.append(start))

    class Tray:
        def __init__(self):
            self.notes = []

        def notify(self, title, text, warning=False, on_click=None):
            self.notes.append((title, on_click))

        def stop(self):
            pass

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    app.tray = Tray()
    root.deiconify()
    root.geometry("1000x700")
    pump(root, 0.3)
    info = UpdateInfo("9.1", "https://x.vercel.app/", {})
    app._update_ready(info, tmp_path)
    pump(root, 0.5)
    toast = app.update_toast
    assert toast.winfo_ismapped()
    # справа внизу окна
    assert toast.winfo_rootx() + toast.winfo_width() > root.winfo_rootx() + root.winfo_width() - 60
    assert (
        toast.winfo_rooty() + toast.winfo_height() > root.winfo_rooty() + root.winfo_height() - 60
    )
    assert "9.1" in " ".join(
        str(w.cget("text")) for w in toast.winfo_children()[0].winfo_children()[0].winfo_children()
    )
    assert launched == [] and app.tray.notes == []  # окно открыто — само не обновляется
    app._dismiss_toast()
    pump(root, 0.5)
    assert not toast.winfo_exists()

    # окно спрятано: уведомление, по нажатию — обновление
    app.update_ready = None
    app.hide_to_tray()
    app._update_ready(info, tmp_path)
    titles = [t for t, _ in app.tray.notes]
    assert any("9.1" in t for t in titles)
    on_click = [c for t, c in app.tray.notes if c][-1]
    on_click()
    pump(root, 0.3)
    assert launched == ["app"]
    assert root.errors == []


def test_language_dropdown_and_uzbek(root, tmp_path):
    from pulsr import i18n
    from pulsr.gui import window
    from pulsr.gui.widgets import Dropdown

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    root.deiconify()
    root.geometry("1100x700")
    pump(root, 0.3)
    dd = app.lang_switch
    assert isinstance(dd, Dropdown) and dd.label() == "Русский"
    dd.open()
    pump(root, 0.2)
    assert [r.key for r in dd.rows] == list(i18n.LANGS)
    assert [r.text for r in dd.rows] == [i18n.NAMES[c] for c in i18n.LANGS]
    dd._row_hover(dd.rows[2], True)  # подсветка строки под мышью не падает
    pump(root, 0.05)
    dd._pick("uz")
    pump(root, 0.8)
    assert app.t.lang == "uz"
    assert app.lang_switch.label() == "O‘zbekcha" and app.lang_switch.popup is None
    assert app.t("app.tabs.history") == "Tarix"
    assert app.t.plural("days", 3) == "3 kun"
    assert root.errors == []
    app.close()


def test_uzbek_report_language_line():
    from pulsr.report import LANGUAGE_LINE

    assert "O‘zbek" in LANGUAGE_LINE["uz"]


def test_smooth_shapes_have_soft_edges(root):
    from pulsr.gui import aa

    pill = aa.rounded_rect(0.5, 0.5, 39.5, 15.5, 7.5)
    img = aa.image(root, 40, 16, "#000000", [(pill, "#ffffff")], ("t",))
    corner = {img.get(x, y) for x in range(3) for y in range(3)}
    assert (0, 0, 0) in corner and any(0 < c[0] < 255 for c in corner)  # полутона на скруглении
    assert img.get(20, 8) == (255, 255, 255)
    assert aa.image(root, 40, 16, "#000000", [(pill, "#ffffff")], ("t",)) is img  # из кеша


def test_update_check_timing(root, tmp_path, monkeypatch):
    import time as _time

    from pulsr import settings, update
    from pulsr.gui import window

    runs: list = []
    monkeypatch.setattr(window, "_update_worker", lambda calls, manual=False: runs.append(1))
    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    now = _time.time()
    # срок почти вышел (не хватает минуты) — всё равно проверяем, а не ждём ещё тик
    settings.put("update_checked", now - update.CHECK_EVERY + 60)
    app._update_check(reschedule=False)
    pump(root, 0.3)
    assert len(runs) == 1
    # только что проверяли — ни по тику, ни при открытии окна
    app._update_check(reschedule=False)
    app.show_window()
    pump(root, 0.3)
    assert len(runs) == 1
    # открыли окно через 6 минут после проверки — проверяем сразу
    settings.put("update_checked", now - 6 * 60)
    app.show_window()
    pump(root, 0.3)
    assert len(runs) == 2
    assert root.errors == []
    app.close()


def test_settings_page_holds_all_options(root, tmp_path, monkeypatch):
    """Вкладка «Настройки»: язык, тема, крупный текст, фон, обновления, сводка, о программе."""
    from pulsr import settings, update
    from pulsr.gui import window

    app = window.App(root, db_path=tmp_path / "h.db", live_factory=FakeSampler, observe=False,
                     tray=False)  # fmt: skip
    root.deiconify()
    root.geometry("1100x700")
    app.show_page("settings")
    pump(root, 0.3)
    assert app.tabs and app.page == "settings"
    assert [name for name, _ in app.pc_card.rows][:2] == ["Процессор", "Видеокарта"]
    copied: list = []
    monkeypatch.setattr("pulsr.clipboard.copy_text", copied.append)
    app._copy_pc()
    assert copied and copied[0].startswith("Процессор: ") and "\ufeff" not in copied[0]
    assert [len(c.rows) for c in (app.lang_switch.master, app.background_card, app.about_card)] == [
        3,
        3,
        2,
    ]
    # «Оставить чаевые»: кнопка открывает только страницу доната
    opened: list = []
    monkeypatch.setattr(window.webbrowser, "open", opened.append)
    app.tip_btn.command()
    assert opened == ["https://boosty.to/grazox/donate"]
    # «Наблюдение в фоне»: переключатель показывает то, что узнали о системе
    app._background_known(True)
    assert app.background_switch.value is True
    assert app.background_card.rows[0][1] == app.t("app.background.on")
    # «Проверить сейчас»: нет новой версии — так и пишем
    monkeypatch.setattr(update, "check", lambda *a, **k: None)
    monkeypatch.setattr(update, "last_failed", False)
    app._check_now()
    pump(root, 0.5)
    assert app.about_card.rows[0][1] == app.t("app.settings.up_to_date")
    # каждый язык строит окно без ошибок, для иероглифов — свой шрифт
    for code in ("es", "zh", "ko", "ja", "hi"):
        app._set_lang(code)
        pump(root, 0.2)
        assert app.t.lang == code and app.page == "settings"
    assert settings.get("lang") == "hi"
    assert root.errors == []
    app.close()
