<div align="center">

# Pulsr

**PC health in plain words.**

[![Version](https://img.shields.io/badge/version-3.1.2-2ea44f)](https://pulsr-delta.vercel.app)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)](https://pulsr-delta.vercel.app)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org)
[![9 languages](https://img.shields.io/badge/languages-9-8A2BE2)](#what-it-does)
[![Boosty](https://img.shields.io/badge/Boosty-tip%20jar-F15F2C)](https://boosty.to/grazox/donate)

**[⬇ Download](https://pulsr-delta.vercel.app)** · [Features](#what-it-does) · [Install](#install) · [Support](#support-the-project) · [Русский](README.ru.md)

</div>

![Pulsr: problem found](docs/screenshots/app-problem.png)

**Pulsr** is a small Windows app that watches the health of a PC and explains it in plain
words. It is built for people who do not know computers.

- 🟢 **One big status:** all good, needs attention or problem, and what to check first.
- 🔍 **Read only.** It never changes settings, cleans, deletes or "optimizes" anything.
- 🔒 **Sends nothing:** no telemetry, no accounts. No admin rights needed.
- 🌍 **Nine languages**, an explanation for every term, dark theme, larger text.
- 🔄 **Install once**; new versions arrive by themselves.

> Until version 3.0 the app was called pcdoctor. Installed copies move to the new name by
> themselves, keeping history and settings.

## What it does

- **Its own window**, like Telegram or Obsidian: no browser. Six tabs:
  - *Overview* — live readings every second, the status and what was found;
  - *History* — charts for 24 hours and 7 days;
  - *Log* — Windows crashes in plain words;
  - *Tidy up* — where the disk space went and what starts with Windows;
  - *Settings* — every option in one place;
  - *Help* — common questions and a glossary.
- **Nine interface languages:** Ukrainian, Russian, English, Uzbek, Spanish, Chinese
  (Simplified), Korean, Japanese and Hindi. Chosen at first start, changed any time in
  *Settings*, no restart needed.
- **Plain words everywhere.** Every term (CPU, RAM, throttling, blue screen…) has an «i» icon:
  hover to read the explanation, click to keep it open.
- **Live monitoring.** CPU, memory and GPU load update every second while the window is
  visible, with a two-minute mini chart. On a laptop: **battery** charge, time left, health
  (capacity vs. new, read from the battery itself) and charge cycles.
- **Internet**: whether there is a connection, as Windows itself sees it, and what to do when
  Wi‑Fi works but the internet does not.
- **Tidy up tab**: how much space *Downloads*, the Recycle Bin and temporary files take (with
  an *Open* button each), and which programs start with Windows (read only; changed in
  Windows Settings).
- **What is slowing the PC down right now**: the five heaviest programs by CPU and memory,
  with friendly names (system parts of Windows are hidden), and a Task Manager button.
- **Why the PC turned off by itself.** For every unexpected shutdown Pulsr reads the
  Windows record and says which it was: power was lost, it froze and was turned off with the
  power button, overheating, a sleep or wake failure, a blue screen, or hardware errors. The
  advice matches the cause. A normal shutdown that Windows logged as a failure by mistake (for
  example, the plug was pulled right after it) is not counted.
- **Lives next to the clock.** The window's X button hides Pulsr to the notification area
  (like Telegram). The icon gets a yellow or red dot when something needs attention, and a
  notification pops up if a problem appears while the window is hidden.
- **History in the background.** Once a minute it records CPU load and temperature, memory,
  free disk space, GPU load and throttling to a local SQLite file: raw samples for 30 days,
  then hourly averages for a year.
- **Finds problems with rules**: overheating at idle vs. under load, throttling, low memory,
  disk running out of space, disk health and wear, worn laptop battery, long uptime, blue
  screens, unexpected shutdowns, hardware errors (WHEA), GPU driver resets, disk errors,
  frequently crashing apps. Advice differs for a laptop and a desktop. Some findings have
  buttons that open the right Windows page (Storage, Windows Update, Task Manager).
- **Report for an AI assistant.** The *Report for AI* button copies a Markdown report with
  personal data removed and a ready-made instruction, including which language to answer in.
  Buttons open ChatGPT, Claude or Gemini; you paste the report yourself.
- **Updates itself.** When a new version is out, a card slides in at the bottom right:
  *Update* or *Later*. After the update a short «What's new» window appears.

## Settings

Everything lives on the *Settings* tab, in four cards:

| Card | Option | What it does |
|---|---|---|
| Appearance | Language | Nine languages; the window, the report and the tips switch at once |
| | Dark theme | Dark background; the Windows title bar follows |
| | Larger text | All text about a fifth larger |
| How the program works | Background watching | Start hidden next to the clock at Windows sign-in (asks first) |
| | Update automatically | Check the website for a new version and install it |
| | Weekly summary | Once a week a short message next to the clock |
| This computer | Processor, graphics card, memory, Windows | Model names in plain view; *Copy* puts them on the clipboard |
| About | Version · author | *Check now* — look for an update right away |
| | Leave a tip | Opens the Boosty page to buy the author a coffee |

Settings are stored only on this computer, in `%LOCALAPPDATA%\Pulsr\settings.json`.

## Screenshots

| This PC, real data | History (demo data) | Installer |
|---|---|---|
| ![](docs/screenshots/app-overview.png) | ![](docs/screenshots/app-history.png) | ![](docs/screenshots/app-setup.png) |
| ![](docs/screenshots/app-apps.png) | ![](docs/screenshots/app-care.png) | ![](docs/screenshots/app-help.png) |

The large picture at the top uses synthetic demo data (overheating, almost full disk C:).

## Install

**The simple way:** download **`pulsr-setup.exe`** (about 60 KB) from the download page.
It downloads the program and opens the installer. If Windows shows «Windows protected your
PC», click *More info* → *Run anyway* (the file is not code-signed).

**From the zip:**

1. Download **`pulsr.zip`**.
2. Open it (double-click) and double-click **`Встановити Pulsr (Установить, Install).cmd`**.
   The launcher finds the zip in *Downloads*, *Downloads\Telegram Desktop*, the Desktop or
   *Documents* and extracts it by itself; elsewhere it explains how to extract it.
3. Choose the language, whether you want a desktop shortcut and background watching, and
   press **Install**, then **Open Pulsr**.

Pulsr is installed for the current user only, to `%LOCALAPPDATA%\Programs\Pulsr`, **no
admin rights**. It appears in the Start menu and in *Settings → Apps*. Installing a new
version over an old one closes the running copy first. You install it once: new versions
arrive by themselves.

To try it without installing: extract the zip and double-click **`Открыть без установки.cmd`**
in the `Pulsr` folder.

The zip carries its own copy of Python (signed by the Python Software Foundation) and Tk for
the window, so nothing else is downloaded and Smart App Control does not block it.

## Uninstall

*Settings → Apps → Installed apps → Pulsr → Uninstall*. The window removes the app, its
shortcuts and background watching. Your history is kept unless you tick the box to delete it
too.

## Support the project

Pulsr is free: no ads, no subscriptions, no paid features. If it helped you, you can leave
the author a tip for a coffee or tea:

<p align="center"><a href="https://boosty.to/grazox/donate"><b>☕ Leave a tip on Boosty</b></a></p>

The same button is in the app: *Settings* → *About* → *Buy a coffee*. Thank you! 💛

## For developers

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\pythonw.exe -m pulsr
```

- Checks: `.venv\Scripts\python.exe -m pytest` and `.venv\Scripts\ruff.exe check .`
- Build the zip: `.venv\Scripts\python.exe tools\build.py portable` (→ `dist\pulsr.zip`).
- Icon: `tools\make_icon.py`.
- Translations: `src\pulsr\web\i18n\<code>.json`. Russian (`ru.json`) is the reference: every
  other file must have the same keys and the same `{placeholders}`, which the tests check. A
  new language also needs its code in `i18n.LANGS`, a name in `i18n.NAMES` and a line in
  `report.LANGUAGE_LINE`.

**Releasing a new version** (site: https://pulsr-delta.vercel.app, Vercel project
`pcdoctor`):

1. Raise `__version__` in `src\pulsr\__init__.py`.
2. Add the changes to `src\pulsr\whatsnew.py` (shown in a window after the update and on
   the site).
3. Run `.venv\Scripts\python.exe tools\build.py site` (fresh `pulsr.zip`, `pulsr-setup.exe`
   and `pulsr.json` with SHA-256 in `site\`).
4. Run `vercel deploy --prod` from `site\`.

Installed copies check every 15 minutes, and right away when the window is opened, so the
update usually arrives within about 20 minutes.

### Commands

| Command | What it does |
|---|---|
| *(none)* or `app` | Opens the app window (`--tray`: start hidden next to the clock) |
| `setup` / `uninstall` | Installer / uninstaller window |
| `run` | Background watching only: a sample every minute |
| `report --copy` | Copies the AI report to the clipboard (`--out file.md` saves it) |
| `snapshot` | Prints current readings |
| `events` | Prints important Windows events for 7 days (`--days N`, `--json`) |
| `autostart on` / `off` / `status` | Background watching at Windows sign-in (asks first) |
| `panel` | The old browser panel at `http://127.0.0.1:8765` (version 1) |

In the zip: `pulsr.cmd <command>`.

**Background watching** (installer checkbox, the switch on the *Settings* tab, or
`autostart on`) is turned on only after you confirm. It puts a `Pulsr` shortcut in the
current user's Startup folder, with no admin rights: at sign-in Pulsr starts hidden next
to the clock. It is listed in Task Manager → Startup apps and can be switched off there too.
Turning it off deletes the shortcut. Versions before 2.6 used a Task Scheduler task; it is
moved to the shortcut automatically.

For a reproducible demo use synthetic data: `pythonw -m pulsr app --db demo.db` (the
hidden `--db` flag reads a separate history file and does not start background watching).

## What Pulsr reads

| Source | What | Admin rights |
|---|---|---|
| `psutil` | CPU load, memory and swap, free disk space, uptime | no |
| Windows performance counters (PDH) | GPU load and video memory, ACPI thermal zone (approximate temperature), throttling | no |
| DXGI, `cfgmgr32` | List of GPUs and whether the GPU is asleep | no |
| `GetSystemPowerStatus` | Whether there is a battery (laptop or desktop), charge, time left | no |
| Battery driver (`IOCTL_BATTERY_QUERY_INFORMATION`, read only) | Battery capacity when new and now, charge cycles | no |
| Network List Manager (COM, `GetConnectivity`) | Whether there is internet, as Windows reports it; Pulsr sends nothing | no |
| Registry `...\CurrentVersion\Run`, Startup folders, `StartupApproved` (read) | Programs that start with Windows and whether they are turned off | no |
| `os.scandir`, `SHQueryRecycleBinW` | Size of Downloads, temporary files and the Recycle Bin (sizes only, time-limited) | no |
| `pulsr.json` and `pulsr.zip` on https://pulsr-delta.vercel.app (HTTPS, every 15 min, can be turned off) | New version; self-update checked by size and SHA-256 | no |
| `NtQuerySystemInformation` (process list) | Which programs use the most CPU and memory; program names from the file's own description | no |
| NVIDIA NVML (driver) | NVIDIA temperature, load and limits, only while the GPU is awake | no |
| LibreHardwareMonitor web server on `127.0.0.1:8085` | Exact CPU/GPU temperatures, **only if you run it yourself** | LHM needs it |
| PowerShell `Get-PhysicalDisk`, `Get-StorageReliabilityCounter` | Disk health; temperature, wear and errors | wear and errors need it |
| PowerShell `Get-WinEvent` | System and Application logs: crashes, blue screens, shutdown causes (Kernel-Power 41), hardware and disk errors; the times of normal shutdowns, starts and sleep (without names or record text) | no |
| PowerShell `Get-CimInstance` | PC model, CPU, RAM, Windows version; serial numbers, MAC and IP **only to remove them from the report** | no |
| Crash-dump folders | Number of dump files only, never their contents | no |
| Registry (read) | CPU name, Windows light/dark theme | no |

**What it writes:** `%LOCALAPPDATA%\Pulsr\` (`history.db`, `logs\` 1 MB × 3, `run.lock`,
`settings.json` with your settings, optionally your own `config.toml` and `rules.toml`). The
installer additionally writes the program folder, two shortcuts and the *Apps* entry
(`HKCU\...\Uninstall\Pulsr`); the uninstaller removes them. The clipboard changes only when
you press the button. The Startup shortcut is created only after you confirm background
watching.

- Your own thresholds: `%LOCALAPPDATA%\Pulsr\rules.toml`, on top of the built-in ones.
- Other options: `%LOCALAPPDATA%\Pulsr\config.toml` (`[general] language`, `[logging]`,
  `[ai] enabled = false`).
- Log: `%LOCALAPPDATA%\Pulsr\logs\pulsr.log`.

## What Pulsr does NOT do

- Does not fix, clean, delete, optimize, update drivers or change settings.
- Does not send anything anywhere: no telemetry, no accounts. It goes online by itself only to
  update: every 15 minutes it reads a small `pulsr.json` from
  https://pulsr-delta.vercel.app. If a newer version is out, an installed copy downloads
  `pulsr.zip` from the same site, checks its size and SHA-256 and offers to install it,
  keeping history and settings. *Settings → Update automatically* turns it off. The app window
  opens no network port.
- Does not call an AI by itself. You copy the report and decide where to paste it.
- Does not wake a sleeping NVIDIA GPU to read it.
- Does not need or ask for admin rights.

The full list of checks is in [AUDIT.md](AUDIT.md).

## Resource use (measured on the developer's laptop, 8 logical cores)

| Mode | CPU | RAM |
|---|---|---|
| Window open, *Overview* (live every second, incl. top programs and battery) | ≈1.4 % of one core | ≈62 MB |
| Window minimized (history still recorded once a minute) | ≈0.8 % of one core | ≈65 MB |
| Hidden next to the clock (after X or at sign-in) | ≈0.2 % of one core | ≈57 MB |
| Command-line watching only (`run`) | ≈0.01 % of one core | ≈46 MB |

The goal "under 100 MB and under one core" holds with a wide margin. For a few seconds after
start and once an hour, Windows event and disk checks run in a separate PowerShell process
(briefly +15–80 MB).

## Known limitations

- **Real hardware it has run on is limited.** Other hardware is covered by tests that feed
  it what Windows reports there: AMD Ryzen with Radeon and no sensors, laptops with integrated
  graphics only, a desktop where NVIDIA is the only GPU, hybrid NVIDIA laptops, no GPU info at
  all.
- **The installers are not code-signed.** Windows may ask "Do you want to run this file?" or
  show «Windows protected your PC»; Microsoft Defender sometimes flags the small
  `pulsr-setup.exe` by mistake. The zip with the `.cmd` launcher is the fallback. A signed
  installer needs a code signing certificate.
- **Background watching runs only from the installed copy.** In the "without installing"
  mode history is collected only while Pulsr is open or next to the clock.
- **Windows 11 hides new tray icons** under the `^` arrow. To keep Pulsr always visible,
  drag its icon onto the taskbar or turn it on in *Settings → Personalization → Taskbar →
  Other system tray icons*.
- **CPU temperature needs LibreHardwareMonitor.** Without it there is only an approximate
  motherboard (ACPI) temperature, and on some PCs not even that. Overheating rules then rely
  on throttling only.
- **CPU temperature limits (Tjmax)**: exact for a few models, otherwise a cautious family
  value: Intel Core / Core Ultra / Pentium / Celeron / N-series 100 °C, AMD Ryzen 90 °C (real
  models range 89–105 °C), Athlon 95 °C. LibreHardwareMonitor's own value wins when it runs.
  Unknown CPUs (e.g. AMD FX) get no temperature verdict.
- **Fake motherboard sensors.** Many desktop boards report a fixed value (often 27.8 °C). If
  it has not changed for a day, the app hides it instead of showing a wrong number.
- **Disk wear, temperature and error counters need admin rights.** Without them Pulsr
  only sees the disk's own "healthy / warning / unhealthy" status.
- **AMD and Intel GPU temperatures** come only from LibreHardwareMonitor.
- **GPU load is what Windows reports.** At low clock speeds a short burst of work can show
  as a high percentage for a second, as in Task Manager.
- **Some thresholds are our choice**, not a vendor spec: idle temperature margins, RAM
  85/95 %, free space 15/5 %, uptime 7 days. Each is marked in `rules.toml`.
- **Event classification** uses provider and event ID lists. Some IDs are confirmed by
  Microsoft docs, others are based on common practice.
- **Personal-data removal is best effort.** Known values (user name, PC name, serials, MAC,
  IP) and patterns (paths, e-mail, SID, GUID) are replaced. A very generic user name such as
  "User" is not replaced as a word. Read the report before sharing it.
- **Translations.** The Spanish, Chinese, Korean, Japanese and Hindi texts were written without
  a native-speaker review. Windows event names are translated by templates; a rare unknown
  event keeps its Russian name.
- **Hindi in Tk.** Tk on Windows draws long lines in pieces of about 200 bytes, which can cut
  a Devanagari syllable in two. Pulsr puts an invisible marker after each space in Hindi
  text so the pieces always break between words. It is used only on screen, never in the
  report or the clipboard.
- **Battery health** is what the battery itself reports. Some laptops report no capacity:
  then only charge and time left are shown.
- **Chart lines are drawn by Tk without smoothing**, so they are slightly jagged at 100 %
  scaling. Cards, buttons, switches and dots are drawn smooth.
- **History grows** to about 25–30 MB per month of raw data; older data is compacted.
  Sleep and hibernation show up as gaps in the charts.
- Windows 10/11 x64 with Windows PowerShell 5.1 only.

<details>
<summary><b>Demo video script (about 90 seconds)</b></summary>

1. **(0–10 s)** Desktop. "My PC is slow and hot. Let's ask Pulsr." Double-click the
   Pulsr icon on the desktop. The app window opens in a second.
2. **(10–25 s)** A big red banner "There is a problem". Point out that the status is shown
   three ways: icon, word and colour. Point at the live mini charts moving.
3. **(25–45 s)** Scroll to the first finding, "The processor is hot although the computer is
   doing almost nothing". Click *more*: the plain explanation and the numbered steps appear.
   Cleaning dust is marked as a job for a service centre.
4. **(45–60 s)** Tab *History*: switch 24 hours → 7 days, hover over the temperature line:
   a tooltip with time and value. Dashed lines are "attention", "problem" and "limit".
5. **(60–75 s)** Press **Report for AI**. After about 10 s: "Copied ✓". Open any AI chat,
   Ctrl+V, show that the user name and PC name were replaced with placeholders.
6. **(75–90 s)** "Pulsr only reads. It changes nothing and sends nothing." Open *Settings*,
   switch the language and the dark theme. Press X: Pulsr hides next to the clock and keeps
   watching. Show *Settings → Apps → Pulsr*: removable like any app.

</details>
