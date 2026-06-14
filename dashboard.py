#!/usr/bin/env python3
"""Gravity Telescope — ブラウザGUI（依存ゼロ・標準ライブラリのみ）。

  python3 dashboard.py            # http://localhost:8770 を開く
  python3 dashboard.py --port 9000

gravity.db を読んで観測結果を表示。ボタン1つで観測(run.py)を起動できる。
WSL2 で起動すれば Windows のブラウザから localhost で開ける。
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config

WEB_DIR = config.BASE_DIR / "web"
SCAN_LOG = config.REPORT_DIR / "dashboard_scan.log"

# 観測ジョブの状態（1本だけ走らせる）
_scan = {"proc": None, "started": None}
_lock = threading.Lock()


# ---------- DB → JSON ----------
def _db():
    con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def build_state():
    if not config.DB_PATH.exists():
        return {"empty": True, "msg": "まだ観測データがありません。「今すぐ観測」を押してください。"}
    con = _db()
    try:
        row = con.execute("SELECT MAX(run_ts) AS t FROM repo_score").fetchone()
        latest = row["t"] if row else None
        if not latest:
            return {"empty": True, "msg": "観測データが空です。「今すぐ観測」を押してください。"}

        meta = {r["full_name"]: dict(r) for r in con.execute(
            "SELECT full_name, description, stars, html_url, created_at FROM repos")}

        scores = con.execute(
            "SELECT repo, gravity, distinct_devs, breakdown FROM repo_score "
            "WHERE run_ts=? ORDER BY gravity DESC", (latest,)).fetchall()

        candidates, migrations = [], []
        for s in scores:
            b = json.loads(s["breakdown"])
            m = meta.get(s["repo"], {})
            item = {
                "repo": s["repo"],
                "gravity": s["gravity"],
                "distinct": s["distinct_devs"],
                "anomaly": b.get("anomaly", False),
                "new_devs": b.get("new_devs", []),
                "top_devs": b.get("top_devs", []),
                "birth_devs": b.get("birth_devs", []),
                "events": b.get("events", 0),
                "quiet": b.get("quiet"),
                "mass": b.get("mass"),
                "context": b.get("context"),
                "birth": b.get("birth", 0),
                "delta": b.get("delta"),
                "types": b.get("types", {}),
                "url": m.get("html_url") or f"https://github.com/{s['repo']}",
                "desc": m.get("description"),
                "stars": m.get("stars"),
                "created_at": m.get("created_at"),
            }
            candidates.append(item)
            if item["new_devs"]:
                migrations.append(item)
        migrations.sort(key=lambda c: (c["anomaly"], c["gravity"]), reverse=True)

        runs = [dict(r) for r in con.execute(
            "SELECT run_ts, devs, repos, events FROM runs ORDER BY run_ts DESC LIMIT 20")]

        # 上位repoのスコア履歴（スパークライン用）
        history = {}
        for c in candidates[:12]:
            rows = con.execute(
                "SELECT gravity FROM repo_score WHERE repo=? ORDER BY run_ts", (c["repo"],)
            ).fetchall()
            history[c["repo"]] = [r["gravity"] for r in rows][-20:]

        totals = {
            "candidates": len(candidates),
            "migrations": len(migrations),
            "anomalies": sum(1 for c in candidates if c["anomaly"]),
            "devs": runs[0]["devs"] if runs else 0,
            "events": runs[0]["events"] if runs else 0,
        }
        return {
            "empty": False, "latest": latest, "totals": totals,
            "migrations": migrations[:30], "candidates": candidates[:50],
            "runs": runs, "history": history,
        }
    finally:
        con.close()


# ---------- 観測ジョブ ----------
def scan_status():
    with _lock:
        p = _scan["proc"]
        running = p is not None and p.poll() is None
        tail = ""
        if SCAN_LOG.exists():
            try:
                tail = "\n".join(SCAN_LOG.read_text(encoding="utf-8", errors="ignore")
                                 .splitlines()[-12:])
            except Exception:
                pass
        return {"running": running, "started": _scan["started"], "log": tail}


def start_scan(notify=False):
    with _lock:
        p = _scan["proc"]
        if p is not None and p.poll() is None:
            return {"ok": False, "msg": "すでに観測中です"}
        args = [sys.executable, str(config.BASE_DIR / "run.py")]
        if not notify:
            args.append("--no-notify")
        logf = open(SCAN_LOG, "w", encoding="utf-8")
        _scan["proc"] = subprocess.Popen(
            args, cwd=str(config.BASE_DIR), stdout=logf, stderr=subprocess.STDOUT)
        _scan["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return {"ok": True, "msg": "観測を開始しました"}


# ---------- HTTP ----------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            return self._send(200, html, "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(200, json.dumps(build_state(), ensure_ascii=False))
        if self.path == "/api/scan/status":
            return self._send(200, json.dumps(scan_status(), ensure_ascii=False))
        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if self.path == "/api/scan":
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                opts = json.loads(raw or b"{}")
            except Exception:
                opts = {}
            return self._send(200, json.dumps(start_scan(notify=bool(opts.get("notify")))))
        return self._send(404, json.dumps({"error": "not found"}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int,
                    default=int(__import__("os").environ.get("GRAVITY_DASH_PORT", 8770)))
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"🔭 Gravity Telescope GUI → http://localhost:{args.port}")
    print("   Ctrl+C で停止")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
