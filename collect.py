"""データ収集: テーマrepo → 優秀dev集合 → 各devの最近イベント → repo×dev観測。

思想の実装: repo を起点にしつつ、最終的に追うのは「dev がいまどこへ動いたか」。
dev のイベント先には、こちらが検索していない未知の repo も現れる。
複数の優秀dev が未知の小repo に収束していたら、それが重力異常。
"""
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta

import config
import db
import github_api as gh

# 移住シグナルとして数えるイベント種別の重み
TYPE_WEIGHT = {
    "CreateEvent": 4.0,        # repo/branch 新設（特にrepo新規=birth）
    "PushEvent": 3.0,          # コードを書いている＝本気の移動
    "PullRequestEvent": 2.5,
    "IssuesEvent": 1.0,
    "ForkEvent": 1.2,
    "WatchEvent": 0.5,         # star＝弱い興味
    "PullRequestReviewEvent": 0.8,
}


def _within_window(created_at, cutoff):
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return dt >= cutoff
    except Exception:
        return False


def build_developer_universe(con):
    """テーマキーワード→repo検索→contributorを集めて優秀dev集合を作る。"""
    since = (datetime.now(timezone.utc) - timedelta(days=config.DAYS_BACK)).date().isoformat()
    strong = defaultdict(float)        # login -> strong_score（テーマ横断で加算）
    source = {}                        # login -> 最初に見つけた repo
    seed_repos = {}

    for kw in config.KEYWORDS:
        print(f"search: {kw}")
        try:
            repos = gh.search_repos(kw, since, config.MAX_REPOS_PER_KEYWORD)
        except Exception as e:
            print(f"  skip keyword {kw}: {e}")
            continue
        for r in repos:
            fn = r.get("full_name")
            if not fn:
                continue
            seed_repos[fn] = r
            db.upsert_repo(con, r)
            try:
                contribs = gh.repo_contributors(fn, config.CONTRIBUTORS_PER_REPO)
            except Exception as e:
                print(f"  skip contributors {fn}: {e}")
                continue
            for c in contribs:
                login = c.get("login")
                if not login or c.get("type") == "Bot" or login.endswith("[bot]"):
                    continue
                # contributions を対数で圧縮（飛び抜けた1人に支配されない）
                strong[login] += 1.0 + math.log1p(c.get("contributions", 0))
                source.setdefault(login, fn)

    # 上限でカット（API予算の保険）。強い順に残す。
    ranked = sorted(strong.items(), key=lambda kv: kv[1], reverse=True)
    ranked = ranked[: config.MAX_DEVELOPERS]
    for login, score in ranked:
        db.upsert_developer(con, login, source.get(login, ""), round(score, 3))
    con.commit()
    print(f"developer universe: {len(ranked)} devs / seed repos: {len(seed_repos)}")
    return dict(ranked), seed_repos


def collect_movements(con, dev_scores, run_ts):
    """各devの最近イベントを舐め、repo毎に収束・移住を集計する。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.EVENT_WINDOW_DAYS)
    agg = defaultdict(lambda: {
        "devs": {},            # login -> dev_weight*type_weight 合計
        "events": 0,
        "types": Counter(),
        "birth_devs": set(),
        "new_devs": set(),     # この run で初観測（＝移住イベント）
        "last_event_at": "",
    })
    new_events = 0

    devs = list(dev_scores.items())
    for idx, (login, dscore) in enumerate(devs, 1):
        if idx % 25 == 0:
            print(f"  events {idx}/{len(devs)} …")
        try:
            evs = gh.user_events(login, config.EVENTS_PAGES)
        except Exception as e:
            print(f"  skip events {login}: {e}")
            continue
        for e in evs:
            etype = e.get("type")
            if etype not in TYPE_WEIGHT:
                continue
            created = e.get("created_at", "")
            if not _within_window(created, cutoff):
                continue
            repo = (e.get("repo") or {}).get("name")  # "owner/name"
            if not repo:
                continue
            eid = str(e.get("id"))
            if db.record_event(con, eid, login, repo, etype, created):
                new_events += 1

            a = agg[repo]
            a["devs"][login] = a["devs"].get(login, 0) + dscore * TYPE_WEIGHT[etype]
            a["events"] += 1
            a["types"][etype] += 1
            if created > a["last_event_at"]:
                a["last_event_at"] = created
            # repo新規作成（birth）
            if etype == "CreateEvent" and (e.get("payload") or {}).get("ref_type") == "repository":
                a["birth_devs"].add(login)
            # 移住検知: この repo×dev を初めて観測したか
            if db.observe_repo_dev(con, repo, login, created, run_ts):
                a["new_devs"].add(login)
    con.commit()
    print(f"collected: {len(agg)} repos touched / {new_events} new events")
    return agg
