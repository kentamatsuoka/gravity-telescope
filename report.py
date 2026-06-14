"""Markdown レポート生成。reports/latest.md と日付スナップショットを書く。

各候補にAI分析プロンプトを添える（AI要約フェーズで実際にLLMへ渡す土台）。
"""
from datetime import datetime

import config


def _ai_prompt(c):
    b = c["b"]
    meta = c.get("meta") or {}
    return f"""あなたはWeb3 × AI Payment領域のリサーチエージェントです。
このGitHub repoが「未来の重要インフラ候補」か、開発者の移住現象として評価してください。

Repo: {c['repo']}
URL: {meta.get('html_url', 'https://github.com/' + c['repo'])}
Description: {meta.get('description')}
Stars: {meta.get('stargazers_count')}
Created: {meta.get('created_at')}
重力スコア: {c['gravity']}（収束{b['distinct_devs']}人 / events{b['events']} / 異常={b['anomaly']}）
収束している主要dev: {', '.join(b['top_devs'])}
今回新たに移住してきたdev: {', '.join(b['new_devs']) or 'なし'}
新規repo作成者(birth): {', '.join(b['birth_devs']) or 'なし'}

出力:
1. 何を作っているrepoか
2. AI × Payment × Wallet との関連度
3. 重力異常の解釈（なぜ優秀devが集まっている／いないか）
4. 次に読むべきIssue/PR/dev
5. 人間が取るべき安全な次アクション""".strip()


def write(candidates, migrations, run_ts, summaries=None):
    summaries = summaries or {}
    lines = [
        f"# 🔭 GRAVITY TELESCOPE — {run_ts}",
        "",
        "> 人を追うな、移動を追え。組織を追うな、重力を追え。",
        "",
        f"観測候補 {len(candidates)} 件 / 新規移住イベント {len(migrations)} 件",
        "",
        "---",
        "",
        "## 🚀 新規移住イベント（前回観測以降に動いた優秀dev）",
        "",
    ]
    if migrations:
        for c in migrations[:15]:
            b = c["b"]
            mark = " ⚡**重力異常**" if b["anomaly"] else ""
            lines.append(f"- **{c['repo']}** — G={c['gravity']}{mark}")
            lines.append(f"  - 移住dev: {', '.join(b['new_devs'])}")
            lines.append(f"  - 収束{b['distinct_devs']}人 / events{b['events']} / 種別{b['types']}")
    else:
        lines.append("（今回は新規移住なし。これを基準点として次回から差分を観測する。）")

    lines += ["", "---", "", "## 🌌 重力ランキング TOP20", ""]
    for rank, c in enumerate(candidates[:20], 1):
        b = c["b"]
        meta = c.get("meta") or {}
        delta = f"Δ{b['delta']:+}" if b.get("delta") is not None else "(新規観測)"
        lines += [
            f"### {rank}. {c['repo']} — Gravity {c['gravity']} {delta}",
            "",
            f"- URL: {meta.get('html_url', 'https://github.com/' + c['repo'])}",
            f"- Description: {meta.get('description')}",
            f"- Stars: {meta.get('stargazers_count')} / Created: {meta.get('created_at')}",
            f"- 収束dev {b['distinct_devs']}人: {', '.join(b['top_devs'])}",
            f"- 内訳: convergence={b['convergence']} (mass={b['mass']} "
            f"×context={b['context']} quiet={b['quiet']}) birth={b['birth']}",
            f"- 異常判定: {'⚡YES' if b['anomaly'] else 'no'}",
            "",
        ]
        if c["repo"] in summaries:
            lines += ["**AI要約**", "", summaries[c["repo"]], ""]
        lines += ["<details><summary>AI分析プロンプト</summary>", "", "```text",
                  _ai_prompt(c), "```", "", "</details>", ""]

    body = "\n".join(lines)
    (config.REPORT_DIR / "latest.md").write_text(body, encoding="utf-8")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    (config.REPORT_DIR / f"report_{stamp}.md").write_text(body, encoding="utf-8")
    return config.REPORT_DIR / "latest.md"


def ai_prompt(c):
    return _ai_prompt(c)
