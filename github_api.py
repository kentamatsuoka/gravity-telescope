"""GitHub REST クライアント。標準ライブラリのみ（requests不要）。

レート制限を尊重する: X-RateLimit-Remaining が枯渇したら reset まで待つ。
secondary limit(403) は指数バックオフ。ETag は将来のキャッシュ用にフックだけ用意。
"""
import json
import time
import urllib.request
import urllib.parse
import urllib.error

import config

API = "https://api.github.com"


class RateLimited(Exception):
    pass


def _headers():
    h = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "gravity-telescope",
    }
    if config.GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {config.GITHUB_TOKEN}"
    return h


def _get(path, params=None, _retry=0):
    url = path if path.startswith("http") else API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            remaining = r.headers.get("X-RateLimit-Remaining")
            reset = r.headers.get("X-RateLimit-Reset")
            data = json.load(r)
            # core予算が残り少なければ次コールの前に休む
            if remaining is not None and reset is not None and int(remaining) <= 2:
                wait = max(0, int(reset) - int(time.time())) + 2
                print(f"  [rate] core枯渇。{wait}s 待機…")
                time.sleep(min(wait, 900))
            return data
    except urllib.error.HTTPError as e:
        if e.code == 403:
            body = e.read().decode("utf-8", "ignore")
            reset = e.headers.get("X-RateLimit-Reset")
            if "secondary rate limit" in body.lower() or "abuse" in body.lower():
                if _retry < 5:
                    wait = 2 ** _retry * 5
                    print(f"  [rate] secondary limit。{wait}s バックオフ…")
                    time.sleep(wait)
                    return _get(path, params, _retry + 1)
            if reset:
                wait = max(0, int(reset) - int(time.time())) + 2
                if wait <= 900 and _retry < 2:
                    print(f"  [rate] primary limit。{wait}s 待機…")
                    time.sleep(wait)
                    return _get(path, params, _retry + 1)
            raise RateLimited(f"GitHub 403: {body[:200]}")
        if e.code == 404:
            return None  # 消えたrepo/userなどは静かにスキップ
        if e.code in (502, 503) and _retry < 3:
            time.sleep(2 ** _retry)
            return _get(path, params, _retry + 1)
        raise


def search_repos(keyword, since_date, per_page):
    q = f"{keyword} created:>{since_date} archived:false"
    data = _get("/search/repositories", {
        "q": q, "sort": "updated", "order": "desc", "per_page": min(per_page, 100),
    })
    time.sleep(config.THROTTLE_SEC)
    return (data or {}).get("items", [])


def repo_contributors(full_name, per_page):
    data = _get(f"/repos/{full_name}/contributors", {
        "per_page": min(per_page, 100), "anon": "false",
    })
    time.sleep(config.THROTTLE_SEC)
    return data or []


def repo_meta(full_name):
    """単一repoのメタ情報。未知repo（収束先）の若さ・人気を測るのに使う。"""
    data = _get(f"/repos/{full_name}")
    time.sleep(config.THROTTLE_SEC)
    return data


def user_events(login, pages):
    """ユーザーの public events（新しい順）。最大 pages*100 件。"""
    out = []
    for p in range(1, pages + 1):
        data = _get(f"/users/{login}/events/public", {"per_page": 100, "page": p})
        time.sleep(config.THROTTLE_SEC)
        if not data:
            break
        out.extend(data)
        if len(data) < 100:
            break
    return out


def rate_status():
    data = _get("/rate_limit")
    return (data or {}).get("resources", {}).get("core", {})
