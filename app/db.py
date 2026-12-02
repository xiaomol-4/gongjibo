"""SQLite 数据访问层。

设计取向：单文件数据库 + 手写 SQL，不引 ORM。
原因：本系统表结构稳定、查询简单，ORM 带来的间接层反而增加调试成本，
且迁移到 PostgreSQL 时 SQL 可直接复用（注意 TEXT 存 JSON 即可）。
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.getenv("GONGJIBO_DB", DATA_DIR / "gongjibo.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    gender      TEXT NOT NULL DEFAULT '未知',
    birth_date  TEXT,
    phone       TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS encounters (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id    INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    visit_at      TEXT NOT NULL,
    chief         TEXT,
    four_dx       TEXT NOT NULL DEFAULT '{}',
    syndrome      TEXT,
    principle     TEXT,
    note          TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prescriptions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    encounter_id INTEGER NOT NULL REFERENCES encounters(id) ON DELETE CASCADE,
    formula_name TEXT,
    herbs        TEXT NOT NULL DEFAULT '[]',
    dose_note    TEXT,
    warnings     TEXT NOT NULL DEFAULT '[]',
    acknowledged INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tongue_images (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    encounter_id INTEGER REFERENCES encounters(id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    features     TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS herbs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    nature   TEXT,
    meridian TEXT,
    category TEXT,
    effect   TEXT
);

CREATE TABLE IF NOT EXISTS formulas (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    source      TEXT,
    composition TEXT NOT NULL DEFAULT '[]',
    function    TEXT,
    indication  TEXT,
    key_points  TEXT
);

CREATE TABLE IF NOT EXISTS knowledge (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT,
    source   TEXT,
    title    TEXT,
    content  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_enc_patient ON encounters(patient_id);
CREATE INDEX IF NOT EXISTS idx_rx_enc ON prescriptions(encounter_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S")


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(seed: bool = True) -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
    if seed:
        _seed(conn_ok=True)


def _seed(conn_ok: bool = True) -> None:
    import json

    from app.domain.seed import FORMULAS, HERBS, KNOWLEDGE

    with get_conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM herbs").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO herbs(name, nature, meridian, category, effect) VALUES (?,?,?,?,?)",
                HERBS,
            )
        if conn.execute("SELECT COUNT(*) FROM formulas").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO formulas(name, source, composition, function, indication, key_points)"
                " VALUES (?,?,?,?,?,?)",
                [
                    (n, s, json.dumps([{"name": h, "grams": g} for h, g in comp],
                                      ensure_ascii=False),
                     fn, ind, kp)
                    for n, s, comp, fn, ind, kp in FORMULAS
                ],
            )
        if conn.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO knowledge(category, source, title, content) VALUES (?,?,?,?)",
                KNOWLEDGE,
            )
