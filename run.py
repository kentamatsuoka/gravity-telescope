#!/usr/bin/env python3
"""Gravity Telescope — オーケストレータ。

  python3 run.py            # 1サイクル実行（収集→移住検知→レポート→Telegram）
  python3 run.py --no-notify  # 通知なし
  python3 run.py --dry        # API予算を絞った小規模テスト
  python3 run.py --rate       # GitHub レート残量だけ確認

毎日 cron で回せば、run をまたいだ repo_devs の差分＝本物の移住の軌跡が貯まる。
"""
import argparse
import sys

import config
import db
import collect
import migration
import report
import notify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--dry", action="store_true", help="小規模テスト（dev/repo数を絞る）")
    ap.add_argument("--rate", action="store_true", help="レート残量を表示して終了")
    args = ap.parse_args()

    import github_api as gh
    if args.rate:
        print("core rate:", gh.rate_status())
        return

    miss = config.missing_secrets()
    if miss:
        print(f"❌ Missing required secret(s): {', '.join(miss)}")
        print("   Put GITHUB_TOKEN in a local .env (copy .env.example to .env).")
        sys.exit(1)

    if args.dry:
        config.MAX_REPOS_PER_KEYWORD = 2
        config.CONTRIBUTORS_PER_REPO = 5
        config.MAX_DEVELOPERS = 20
        config.KEYWORDS = config.KEYWORDS[:3]
        print("【DRY】小規模モード: keywords=3 repos=2/kw contribs=5 devs<=20")

    con = db.connect()
    run_ts = db.now_iso()
    print(f"=== Gravity Telescope run {run_ts} ===")

    dev_scores, seed_repos = collect.build_developer_universe(con)
    if not dev_scores:
        print("dev集合が空。キーワードかレート制限を確認。")
        sys.exit(1)

    agg = collect.collect_movements(con, dev_scores, run_ts)
    candidates, migrations = migration.score(con, agg, run_ts)

    total_events = sum(a["events"] for a in agg.values())
    db.save_run(con, run_ts, len(dev_scores), len(agg), total_events)
    con.commit()

    path = report.write(candidates, migrations, run_ts)
    print(f"📄 レポート: {path}")
    print(f"   候補 {len(candidates)} / 新規移住 {len(migrations)}")
    for c in candidates[:5]:
        b = c["b"]
        print(f"   ⭐ {c['repo']}  G={c['gravity']}  収束{b['distinct_devs']}人"
              + ("  ⚡異常" if b["anomaly"] else ""))

    if not args.no_notify:
        msg = notify.format_migrations(migrations, candidates, run_ts)
        notify.send(msg)
        print("📱 Telegram 送信完了")

    con.close()


if __name__ == "__main__":
    main()
