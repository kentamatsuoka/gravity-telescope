"""Gravity Telescope — config & .env loader.

Philosophy: don't chase people, chase the movement; don't chase orgs, chase gravity.
No secrets in code. Loaded at runtime from a local .env (and any extra files
listed in the GRAVITY_ENV_FILE env var, path-separator separated).
  - GITHUB_TOKEN                : required (read-only public scope is enough)
  - GRAVITY_TELEGRAM_TOKEN/_CHAT_ID : optional (for Telegram digest)
"""
import os
from pathlib import Path

# --- env loader (does not overwrite already-set values) ---
ENV_FILES = [Path(__file__).resolve().parent / ".env"]
# Optional: extra env files via GRAVITY_ENV_FILE (e.g. "/path/a.env:/path/b.env")
_extra = os.environ.get("GRAVITY_ENV_FILE", "")
if _extra:
    ENV_FILES += [Path(p) for p in _extra.split(os.pathsep) if p.strip()]


def _load_env():
    for f in ENV_FILES:
        try:
            if not f.exists():
                continue
            for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, _, v = s.partition("=")
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        except Exception:
            pass


_load_env()


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


# --- 認証 ---
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
TELEGRAM_TOKEN = (os.environ.get("GRAVITY_TELEGRAM_TOKEN")
                  or os.environ.get("TELEGRAM_TOKEN", ""))
TELEGRAM_CHAT_ID = str(os.environ.get("GRAVITY_TELEGRAM_CHAT_ID")
                       or os.environ.get("TELEGRAM_CHAT_ID", ""))

# --- 観測対象テーマ（重力源を探すキーワード） ---
KEYWORDS = [k.strip() for k in os.environ.get(
    "GRAVITY_KEYWORDS",
    "agent wallet,autonomous payment,AI payment,MCP wallet,x402,paymaster,"
    "intent wallet,machine payment,agentic commerce,onchain agent",
).split(",") if k.strip()]

# --- 収集ノブ（API予算を制御。token付きcore=5000/h） ---
DAYS_BACK = _int("GRAVITY_DAYS_BACK", 90)             # repo新規性の窓
EVENT_WINDOW_DAYS = _int("GRAVITY_EVENT_WINDOW_DAYS", 30)  # 移住検知のイベント窓
MAX_REPOS_PER_KEYWORD = _int("GRAVITY_MAX_REPOS_PER_KEYWORD", 12)
CONTRIBUTORS_PER_REPO = _int("GRAVITY_CONTRIBUTORS_PER_REPO", 20)
MAX_DEVELOPERS = _int("GRAVITY_MAX_DEVELOPERS", 400)   # devユニバース上限（API予算の保険）
EVENTS_PAGES = _int("GRAVITY_EVENTS_PAGES", 1)         # 1ページ=最大100イベント/dev
THROTTLE_SEC = _float("GRAVITY_THROTTLE_SEC", 0.4)     # 各APIコール間スリープ

# --- 移住/重力スコアの重み ---
W_CONVERGENCE = _float("GRAVITY_W_CONVERGENCE", 1.0)   # 何人の優秀devが収束したか（主役）
W_NOVELTY = _float("GRAVITY_W_NOVELTY", 0.6)           # repoの若さ・小ささ
W_VELOCITY = _float("GRAVITY_W_VELOCITY", 0.4)         # 窓内イベント密度
BIRTH_BONUS = _float("GRAVITY_BIRTH_BONUS", 8.0)       # 優秀devがrepoを新規作成
MIN_CONVERGENCE = _int("GRAVITY_MIN_CONVERGENCE", 2)   # 重力異常と呼ぶ最小収束人数

# --- 保存先 ---
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("GRAVITY_DB", str(BASE_DIR / "gravity.db")))
REPORT_DIR = BASE_DIR / "reports"
REPORT_DIR.mkdir(exist_ok=True)


def missing_secrets():
    """起動前チェック。欠けてる秘匿情報名のリストを返す。"""
    miss = []
    if not GITHUB_TOKEN:
        miss.append("GITHUB_TOKEN")
    return miss
