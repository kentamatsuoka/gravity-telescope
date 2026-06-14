"""Telegram digest notification. Standard library only.

token/chat_id are loaded from .env via config (no secrets in code).
Splits messages to stay under the 4096-char limit. Never blocks the main flow on failure.
"""
import json
import time
import urllib.request
import urllib.parse

import config

API = "https://api.telegram.org/bot{token}/sendMessage"


def _send_chunk(text):
    if not config.TELEGRAM_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("[telegram] token/chat_id 未設定。通知スキップ。")
        return False
    data = urllib.parse.urlencode({
        "chat_id": config.TELEGRAM_CHAT_ID,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(API.format(token=config.TELEGRAM_TOKEN), data=data)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("ok", False)
    except Exception as e:
        print(f"[telegram] 送信失敗: {e}")
        return False


def send(text):
    ok = True
    for i in range(0, len(text), 3800):
        if not _send_chunk(text[i:i + 3800]):
            ok = False
        time.sleep(0.3)
    return ok


def format_migrations(migrations, candidates, run_ts):
    """移住検知サマリ（Telegram用・短く）。"""
    lines = [f"🔭 Gravity Telescope — {run_ts}", "人を追うな、移動を追え。", ""]

    if migrations:
        lines.append("🚀 新規移住検知（前回以降に動いた優秀dev）")
        for c in migrations[:8]:
            b = c["b"]
            mark = "⚡重力異常" if b["anomaly"] else ""
            newd = ", ".join(b["new_devs"][:4])
            lines.append(f"• {c['repo']}  (G={c['gravity']}) {mark}")
            lines.append(f"   →移住: {newd}" + (" …" if len(b["new_devs"]) > 4 else ""))
        lines.append("")
    else:
        lines.append("（今回は新規移住イベントなし。基準点を記録。）")
        lines.append("")

    lines.append("🌌 重力ランキング TOP5")
    for i, c in enumerate(candidates[:5], 1):
        b = c["b"]
        delta = f" Δ{b['delta']:+}" if b.get("delta") is not None else " (新規観測)"
        lines.append(f"{i}. {c['repo']}  G={c['gravity']}{delta}")
        lines.append(f"    収束{b['distinct_devs']}人 / events{b['events']}")
    return "\n".join(lines)
