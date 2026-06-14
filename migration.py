"""重力スコアリングと移住検知。

重力 = 質量(優秀devの収束) × 若さ(repoの新しさ・小ささ) × 速度(活動密度)。
重力異常 = 複数の独立した優秀devが、同じ小さなrepoに短期間で収束している状態。
移住イベント = run をまたいで repo_devs に新しく現れた (repo, dev)（＝移動の軌跡）。
"""
import math
from datetime import datetime, timezone

import config
import db
import github_api as gh

# メタ取得を行う上位候補数（API予算を抑えるため収束順に絞る）
META_FETCH_TOP = 80


def _age_days(created_at):
    if not created_at:
        return 365.0
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return max(1.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
    except Exception:
        return 365.0


def _quiet(meta):
    """静けさ係数 (0,1]。無名・低star ほど 1 に近い。有名repo を強く割り引く。

    話題になる前を探すのが目的なので、人気repoの収束はノイズとして減衰させる。
    メタ不明＝検索網に載らない無名repo＝静か、とみなし 1.0 寄り。
    """
    stars = (meta or {}).get("stargazers_count")
    if stars is None:
        stars = 5  # 未知repoは小規模とみなす
    return 1.0 / math.log10(stars + 10)       # stars 0→1.0, 100→0.49, 40k→0.22


def _youth(meta):
    """若さ。新しいrepoほど高い。"""
    if not meta:
        return 22.0
    return 100.0 / math.sqrt(_age_days(meta.get("created_at")))


def _ensure_meta(con, repo):
    """repos テーブルにあればそれを、無ければAPIで取得して保存。"""
    row = con.execute(
        "SELECT full_name,description,stars,forks,open_issues,created_at,pushed_at,html_url "
        "FROM repos WHERE full_name=?", (repo,),
    ).fetchone()
    if row and row[5]:  # created_at がある＝実メタを持っている
        return {
            "full_name": row[0], "description": row[1], "stargazers_count": row[2],
            "forks_count": row[3], "open_issues_count": row[4], "created_at": row[5],
            "pushed_at": row[6], "html_url": row[7],
        }
    try:
        meta = gh.repo_meta(repo)
    except Exception:
        meta = None
    if meta:
        db.upsert_repo(con, meta)
    return meta


def score(con, agg, run_ts):
    """agg（repo→収束情報）を重力スコア化し、候補と移住イベントを返す。"""
    # まず収束の強い順に粗ランク（メタ取得を上位だけに絞るため）
    pre = sorted(
        agg.items(),
        key=lambda kv: (len(kv[1]["devs"]), sum(kv[1]["devs"].values())),
        reverse=True,
    )

    candidates = []
    for i, (repo, a) in enumerate(pre):
        distinct = len(a["devs"])
        if distinct < 1:
            continue
        meta = _ensure_meta(con, repo) if i < META_FETCH_TOP else None

        weight_sum = sum(a["devs"].values())
        quiet = _quiet(meta)   # 有名repoほど 0 に近く、収束を割り引く

        # --- 収束を主軸（乗算）に。1人セルフクラスタが本物の収束を食わないように ---
        # 質量 = 何人の独立devが、どれだけ強く集まったか。distinct を超線形に効かせる。
        mass = (distinct ** 1.5) * (1.0 + math.log1p(weight_sum))
        # 文脈修正子 = 静けさ × (若さ + 活動密度)。0〜1.5程度。質量を増減させるだけ。
        youth_n = _youth(meta) / 100.0                       # 新しいほど →1
        vel_n = math.log1p(a["events"]) / 5.0                # 活動密度を圧縮
        context = quiet * (0.5 + config.W_NOVELTY * youth_n + config.W_VELOCITY * vel_n)
        convergence = round(config.W_CONVERGENCE * mass * context, 2)
        # 新規repo作成(birth)は創業者シグナル。収束1人でも加算で拾う（ただし主役の下）。
        birth = config.BIRTH_BONUS if a["birth_devs"] else 0.0
        gravity = round(convergence + birth, 2)

        breakdown = {
            "distinct_devs": distinct,
            "weight_sum": round(weight_sum, 2),
            "events": a["events"],
            "quiet": round(quiet, 3),
            "mass": round(mass, 2),
            "context": round(context, 3),
            "convergence": convergence,
            "youth_n": round(youth_n, 3),
            "birth": birth,
            "birth_devs": sorted(a["birth_devs"]),
            "new_devs": sorted(a["new_devs"]),
            "top_devs": sorted(a["devs"], key=a["devs"].get, reverse=True)[:6],
            "types": dict(a["types"]),
            "anomaly": distinct >= config.MIN_CONVERGENCE,
        }

        prev = db.previous_score(con, repo, run_ts)
        breakdown["prev_gravity"] = prev
        breakdown["delta"] = round(gravity - prev, 2) if prev is not None else None

        db.save_score(con, repo, run_ts, gravity, distinct, breakdown)
        candidates.append({"repo": repo, "gravity": gravity, "meta": meta, "b": breakdown})

    con.commit()
    candidates.sort(key=lambda c: c["gravity"], reverse=True)

    # 移住イベント = この run で初観測の (repo, dev)。
    # 重力（静けさ込み）優先 → 有名repoのノイズより無名repoの収束を上に。
    migrations = [c for c in candidates if c["b"]["new_devs"]]
    migrations.sort(
        key=lambda c: (c["b"]["anomaly"], c["gravity"]), reverse=True,
    )
    return candidates, migrations
