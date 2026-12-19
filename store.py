# -*- coding: utf-8 -*-
"""存储层：SQLite（M1）。JSON 库保留为迁移源——migrate_from_json() 幂等导入。

设计要点：agent.py 的工具只调本模块函数，不直接碰 SQL——
换 PostgreSQL 时只改这一层，工具与 eval 零改动（这也是分层的意义）。
"""
import json
import os
import sqlite3
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite")     # sqlite | postgres（docker-compose 启用）
PG_DSN = os.environ.get("PG_DSN", "dbname=competitor user=cm password=cm host=localhost")
DB_PATH = os.path.join(BASE, "data", "events.db")
JSON_PATH = os.path.join(BASE, "data", "events.json")   # 旧 JSON 库（迁移源）

def _pg():
    import psycopg2, psycopg2.extras
    conn = psycopg2.connect(PG_DSN)
    conn.cursor_factory = psycopg2.extras.RealDictCursor
    conn.autocommit = True
    return conn

def get_conn():
    """按 DB_BACKEND 返回 sqlite3 或 psycopg2 连接（两者都是 row-dict 风格）"""
    if DB_BACKEND == "postgres":
        conn = _pg()
        conn.cursor().execute("""CREATE TABLE IF NOT EXISTS events (
            id SERIAL PRIMARY KEY, competitor TEXT NOT NULL, event_type TEXT NOT NULL,
            content TEXT NOT NULL, source TEXT NOT NULL, date TEXT NOT NULL)""")
        return conn
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    competitor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    date TEXT NOT NULL
);
"""

def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn

def count() -> int:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM events")
    n = list(cur.fetchone().values())[0] if DB_BACKEND == "postgres" else cur.fetchone()[0]
    conn.close()
    return n

PH = lambda: "%s" if DB_BACKEND == "postgres" else "?"

def add_event(competitor: str, event_type: str, content: str, source: str, date: str) -> int:
    ph = PH()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        f"INSERT INTO events (competitor, event_type, content, source, date) VALUES ({ph},{ph},{ph},{ph},{ph})",
        (competitor, event_type, content, source, date))
    eid = cur.lastrowid if DB_BACKEND == "sqlite" else None
    if DB_BACKEND == "postgres":
        cur.execute("SELECT currval(pg_get_serial_sequence('events','id'))")
        eid = cur.fetchone()["currval"]
    conn.commit() if DB_BACKEND == "sqlite" else None
    conn.close()
    return eid

def list_events(competitor: str = "", event_type: str = "", days: int = 30) -> list:
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    ph = PH()
    q, args = f"SELECT * FROM events WHERE date >= {ph}", [cutoff]
    if competitor:
        q += f" AND competitor LIKE {ph}"
        args.append(f"%{competitor}%")
    if event_type:
        q += f" AND event_type = {ph}"
        args.append(event_type)
    q += " ORDER BY date DESC, id DESC"
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(q, args)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

def get_event(eid: int):
    ph = PH()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(f"SELECT * FROM events WHERE id={ph}", (eid,))
    r = cur.fetchone()
    conn.close()
    return dict(r) if r else None

def delete_event(eid: int) -> bool:
    """删除事件（供 delete_event 工具调用，confirm 已在工具层校验）"""
    ph = PH()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(f"DELETE FROM events WHERE id={ph}", (eid,))
    deleted = cur.rowcount > 0
    conn.commit() if DB_BACKEND == "sqlite" else None
    conn.close()
    return deleted

def stats(competitor: str = "", days: int = 30):
    """返回 (明细行, 按竞品分布, 按类型分布)——分布已按数量降序"""
    rows = list_events(competitor=competitor, days=days)
    by_c, by_t = {}, {}
    for e in rows:
        by_c[e["competitor"]] = by_c.get(e["competitor"], 0) + 1
        by_t[e["event_type"]] = by_t.get(e["event_type"], 0) + 1
    return (rows,
            dict(sorted(by_c.items(), key=lambda x: -x[1])),
            dict(sorted(by_t.items(), key=lambda x: -x[1])))

def migrate_from_json() -> str:
    """一次性迁移：JSON 事件导入当前后端（幂等：已有数据则跳过）"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM events")
    n = list(cur.fetchone().values())[0] if DB_BACKEND == "postgres" else cur.fetchone()[0]
    conn.close()
    if n > 0:
        return f"SQLite 已有 {n} 条事件，跳过迁移"
    if not os.path.exists(JSON_PATH):
        return "无 JSON 源文件，跳过迁移"
    data = json.load(open(JSON_PATH, encoding="utf-8"))
    for e in data["events"]:
        add_event(e["competitor"], e["event_type"], e["content"], e["source"], e["date"])
    return f"已从 JSON 迁移 {len(data['events'])} 条事件（注意：ID 已按 SQLite 重新编号）"
