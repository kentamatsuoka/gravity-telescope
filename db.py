"""SQLite 永続化。これが「移住＝時間差分」を可能にする核。

重要テーブル:
  repo_devs  … ある dev を ある repo で「初めて観測した時刻」を1行で記録。
               run をまたいで増える新規行 = 本物の移住イベント（移動の軌跡）。
  repo_score … run毎の重力スコア履歴（時系列ダッシュボードの元データ）。
"""
import json
import sqlite3
import time
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS developers (
    login        TEXT PRIMARY KEY,
    source_repo  TEXT,
    strong_score REAL DEFAULT 0,
    first_seen   TEXT
);
CREATE TABLE IF NOT EXISTS repos (
    full_name   TEXT PRIMARY KEY,
    description TEXT,
    stars       INTEGER,
    forks       INTEGER,
    open_issues INTEGER,
    created_at  TEXT,
    pushed_at   TEXT,
    html_url    TEXT,
    last_seen   TEXT
);
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,
    dev        TEXT,
    repo       TEXT,
    type       TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS repo_devs (
    repo          TEXT,
    dev           TEXT,
    first_seen_at TEXT,   -- このdevをこのrepoで最初に観測したrun時刻
    last_event_at TEXT,
    PRIMARY KEY (repo, dev)
);
CREATE TABLE IF NOT EXISTS repo_score (
    repo         TEXT,
    run_ts       TEXT,
    gravity      REAL,
    distinct_devs INTEGER,
    breakdown    TEXT,
    PRIMARY KEY (repo, run_ts)
);
CREATE TABLE IF NOT EXISTS runs (
    run_ts   TEXT PRIMARY KEY,
    devs     INTEGER,
    repos    INTEGER,
    events   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_events_repo ON events(repo);
CREATE INDEX IF NOT EXISTS idx_score_run  ON repo_score(run_ts);
"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    con = sqlite3.connect(str(config.DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def upsert_developer(con, login, source_repo, strong_score):
    con.execute(
        "INSERT INTO developers(login, source_repo, strong_score, first_seen) "
        "VALUES(?,?,?,?) ON CONFLICT(login) DO UPDATE SET "
        "strong_score=MAX(developers.strong_score, excluded.strong_score)",
        (login, source_repo, strong_score, now_iso()),
    )


def upsert_repo(con, r):
    con.execute(
        "INSERT INTO repos(full_name,description,stars,forks,open_issues,created_at,"
        "pushed_at,html_url,last_seen) VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(full_name) DO UPDATE SET description=excluded.description,"
        "stars=excluded.stars,forks=excluded.forks,open_issues=excluded.open_issues,"
        "pushed_at=excluded.pushed_at,last_seen=excluded.last_seen",
        (r.get("full_name"), r.get("description"), r.get("stargazers_count"),
         r.get("forks_count"), r.get("open_issues_count"), r.get("created_at"),
         r.get("pushed_at"), r.get("html_url"), now_iso()),
    )


def record_event(con, event_id, dev, repo, etype, created_at):
    """新規イベントなら True。dedupは event_id で。"""
    cur = con.execute(
        "INSERT OR IGNORE INTO events(event_id,dev,repo,type,created_at) VALUES(?,?,?,?,?)",
        (event_id, dev, repo, etype, created_at),
    )
    return cur.rowcount > 0


def observe_repo_dev(con, repo, dev, last_event_at, run_ts):
    """repo×dev の観測を記録。初観測なら (True=新規移住) を返す。"""
    cur = con.execute("SELECT 1 FROM repo_devs WHERE repo=? AND dev=?", (repo, dev))
    is_new = cur.fetchone() is None
    if is_new:
        con.execute(
            "INSERT INTO repo_devs(repo,dev,first_seen_at,last_event_at) VALUES(?,?,?,?)",
            (repo, dev, run_ts, last_event_at),
        )
    else:
        con.execute(
            "UPDATE repo_devs SET last_event_at=? WHERE repo=? AND dev=?",
            (last_event_at, repo, dev),
        )
    return is_new


def save_score(con, repo, run_ts, gravity, distinct_devs, breakdown):
    con.execute(
        "INSERT OR REPLACE INTO repo_score(repo,run_ts,gravity,distinct_devs,breakdown) "
        "VALUES(?,?,?,?,?)",
        (repo, run_ts, gravity, distinct_devs, json.dumps(breakdown, ensure_ascii=False)),
    )


def previous_score(con, repo, before_ts):
    row = con.execute(
        "SELECT gravity FROM repo_score WHERE repo=? AND run_ts<? "
        "ORDER BY run_ts DESC LIMIT 1", (repo, before_ts),
    ).fetchone()
    return row[0] if row else None


def save_run(con, run_ts, devs, repos, events):
    con.execute("INSERT OR REPLACE INTO runs(run_ts,devs,repos,events) VALUES(?,?,?,?)",
                (run_ts, devs, repos, events))
