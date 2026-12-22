"""История замеров в SQLite.

Сырые замеры (раз в минуту) хранятся 30 дней, потом сворачиваются в часовые агрегаты
(среднее, максимум, минимум), которые хранятся год. Схема обновляется миграциями.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from pulsr.config import app_dir

RAW_DAYS = 30
HOURLY_DAYS = 365

# Каждый элемент — один шаг миграции. Номер текущей схемы хранится в PRAGMA user_version.
# Новые шаги только добавляются в конец, старые не меняются.
MIGRATIONS: list[str] = [
    # 1: замеры и часовые агрегаты
    """
    CREATE TABLE samples (
        metric TEXT NOT NULL, ts INTEGER NOT NULL, value REAL NOT NULL,
        PRIMARY KEY (metric, ts)
    ) WITHOUT ROWID;
    CREATE INDEX samples_ts ON samples (ts);
    CREATE TABLE hourly (
        metric TEXT NOT NULL, hour INTEGER NOT NULL,
        avg REAL NOT NULL, max REAL NOT NULL, min REAL NOT NULL, n INTEGER NOT NULL,
        PRIMARY KEY (metric, hour)
    ) WITHOUT ROWID;
    """,
    # 2: журнал находок (появилась / сменила цвет / прошла)
    """
    CREATE TABLE findings_log (
        ts INTEGER NOT NULL, rule_id TEXT NOT NULL, severity TEXT NOT NULL,
        title TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX findings_log_ts ON findings_log (ts);
    """,
    # 3: последнее состояние фонового наблюдения (находки, события) — для панели
    """
    CREATE TABLE state (key TEXT PRIMARY KEY, ts INTEGER NOT NULL, value TEXT NOT NULL);
    """,
]


class HistoryError(Exception):
    pass


def default_path() -> Path:
    return app_dir() / "history.db"


def migrate(conn: sqlite3.Connection, migrations: list[str] = MIGRATIONS) -> int:
    """Довести схему до последней версии. Возвращает итоговую версию."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise HistoryError(f"База истории создана более новой версией программы (схема {version})")
    for number in range(version, len(migrations)):
        try:
            conn.execute("BEGIN")
            for statement in migrations[number].split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number + 1}")
            conn.execute("COMMIT")
        except sqlite3.Error as e:
            conn.execute("ROLLBACK")
            raise HistoryError(
                f"Не удалось обновить базу истории до версии {number + 1}: {e}"
            ) from e
    return len(migrations)


class History:
    def __init__(self, path: Path | None = None, any_thread: bool = False) -> None:
        """any_thread: соединение используют несколько потоков (панель); порядок — на вызывающем."""
        self.path = path or default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: транзакциями управляем сами.
        self.conn = sqlite3.connect(
            self.path, timeout=10, isolation_level=None, check_same_thread=not any_thread
        )
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        migrate(self.conn)

    def close(self) -> None:
        self.conn.close()

    # ---------- запись ----------

    def add(self, ts: int, metrics: dict[str, float]) -> None:
        rows = [(m, int(ts), float(v)) for m, v in metrics.items() if v is not None]
        if not rows:
            return
        with self._tx():
            self.conn.executemany(
                "INSERT OR REPLACE INTO samples (metric, ts, value) VALUES (?, ?, ?)", rows
            )

    def log_finding(self, ts: int, rule_id: str, severity: str, title: str, evidence: str) -> None:
        with self._tx():
            self.conn.execute(
                "INSERT INTO findings_log (ts, rule_id, severity, title, evidence) "
                "VALUES (?, ?, ?, ?, ?)",
                (int(ts), rule_id, severity, title, evidence),
            )

    def set_state(self, key: str, ts: int, value: object) -> None:
        with self._tx():
            self.conn.execute(
                "INSERT OR REPLACE INTO state (key, ts, value) VALUES (?, ?, ?)",
                (key, int(ts), json.dumps(value, ensure_ascii=False)),
            )

    # ---------- чтение ----------

    def get_state(self, key: str) -> tuple[int, object] | None:
        row = self.conn.execute("SELECT ts, value FROM state WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        try:
            return row[0], json.loads(row[1])
        except ValueError:
            return None

    def latest_tick(self) -> tuple[int, dict[str, float]] | None:
        """Последний замер целиком: (время, {метрика: значение})."""
        row = self.conn.execute("SELECT MAX(ts) FROM samples").fetchone()
        if not row or row[0] is None:
            return None
        rows = self.conn.execute("SELECT metric, value FROM samples WHERE ts = ?", (row[0],))
        return row[0], dict(rows.fetchall())

    def series(self, metric: str, since_ts: float, bucket: int) -> list[tuple[int, float, float]]:
        """Точки для графика: (начало интервала, среднее, максимум) по интервалам bucket секунд."""
        rows = self.conn.execute(
            "SELECT ts / ? * ? AS b, AVG(value), MAX(value) FROM samples "
            "WHERE metric = ? AND ts >= ? GROUP BY b ORDER BY b",
            (bucket, bucket, metric, int(since_ts)),
        )
        return list(rows)

    def window(self, metric: str, since_ts: float) -> list[float]:
        rows = self.conn.execute(
            "SELECT value FROM samples WHERE metric = ? AND ts >= ? ORDER BY ts",
            (metric, int(since_ts)),
        )
        return [r[0] for r in rows]

    def latest(self, metric: str) -> float | None:
        row = self.conn.execute(
            "SELECT value FROM samples WHERE metric = ? ORDER BY ts DESC LIMIT 1", (metric,)
        ).fetchone()
        return row[0] if row else None

    def metrics(self, prefix: str, since_ts: float) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT metric FROM samples WHERE metric LIKE ? ESCAPE '\\' AND ts >= ?",
            (_like_prefix(prefix), int(since_ts)),
        )
        return sorted(r[0] for r in rows)

    def stats(self, metric: str, since_ts: float) -> tuple[float, float, float, int] | None:
        """(мин, среднее, макс, число замеров) с момента since_ts."""
        row = self.conn.execute(
            "SELECT MIN(value), AVG(value), MAX(value), COUNT(*) FROM samples "
            "WHERE metric = ? AND ts >= ?",
            (metric, int(since_ts)),
        ).fetchone()
        return row if row and row[3] else None

    def minutes_below(self, metric: str, since_ts: float, threshold: float) -> int:
        """Сколько разных минут значение было ниже порога. Не число замеров: после перезапуска
        программы или пробуждения компьютера в одну минуту их может попасть несколько."""
        row = self.conn.execute(
            "SELECT COUNT(DISTINCT ts / 60) FROM samples "
            "WHERE metric = ? AND ts >= ? AND value < ?",
            (metric, int(since_ts), threshold),
        ).fetchone()
        return row[0]

    def findings_since(self, since_ts: float) -> list[tuple[int, str, str, str, str]]:
        """(ts, rule_id, severity, title, evidence) по порядку."""
        rows = self.conn.execute(
            "SELECT ts, rule_id, severity, title, evidence FROM findings_log "
            "WHERE ts >= ? ORDER BY ts, rowid",
            (int(since_ts),),
        )
        return list(rows)

    def open_findings(self) -> dict[str, tuple[int, str]]:
        """Находки, о которых ещё не записано «прошло»: rule_id -> (ts, severity)."""
        rows = self.conn.execute(
            "SELECT rule_id, ts, severity FROM findings_log WHERE severity != 'ok' "
            "AND rowid IN (SELECT MAX(rowid) FROM findings_log GROUP BY rule_id)"
        )
        return {rule_id: (ts, severity) for rule_id, ts, severity in rows}

    def finding_before(self, rule_id: str, ts: float) -> tuple[int, str, str] | None:
        """Последняя запись о находке до момента ts: (ts, severity, title)."""
        return self.conn.execute(
            "SELECT ts, severity, title FROM findings_log WHERE rule_id = ? AND ts < ? "
            "ORDER BY ts DESC, rowid DESC LIMIT 1",
            (rule_id, int(ts)),
        ).fetchone()

    def hourly(self, metric: str) -> list[tuple[int, float, float, float, int]]:
        rows = self.conn.execute(
            "SELECT hour, avg, max, min, n FROM hourly WHERE metric = ? ORDER BY hour", (metric,)
        )
        return list(rows)

    # ---------- обслуживание ----------

    def maintain(
        self, now: float | None = None, raw_days: int = RAW_DAYS, hourly_days: int = HOURLY_DAYS
    ) -> None:
        """Свернуть замеры старше raw_days в часовые агрегаты и удалить устаревшее."""
        now = time.time() if now is None else now
        # Граница по целому часу: в агрегат попадают только полные часы.
        cutoff = int(now - raw_days * 86400) // 3600 * 3600
        with self._tx():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO hourly (metric, hour, avg, max, min, n)
                SELECT metric, (ts / 3600) * 3600 AS hour, AVG(value), MAX(value), MIN(value),
                       COUNT(*)
                FROM samples WHERE ts < ? GROUP BY metric, hour
                """,
                (cutoff,),
            )
            self.conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
            self.conn.execute(
                "DELETE FROM hourly WHERE hour < ?", (int(now - hourly_days * 86400),)
            )
            self.conn.execute(
                "DELETE FROM findings_log WHERE ts < ?", (int(now - hourly_days * 86400),)
            )

    def _tx(self):
        return _Transaction(self.conn)


class _Transaction:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN")

    def __exit__(self, exc_type, exc, tb):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"
