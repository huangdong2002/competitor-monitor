# -*- coding: utf-8 -*-
"""competitor-monitor M2：周报生成 + 飞书推送

周报 = 编排层职责：store 取数 → Markdown 组装（数字全部来自 store，出处可对账）→ 自检 → lark-cli 推送。
跑法：
  python report.py                    # 生成最近7天周报，打印并存 reports/
  python report.py --days 14 --push   # 生成并推送飞书
定时任务（每周一 09:00）见 register_task.bat / schtasks 注册命令。
"""
import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timedelta

import store

BASE = os.path.dirname(os.path.abspath(__file__))
REPORTS_DIR = os.path.join(BASE, "reports")
LARK_USER_ID = "ou_e820c79664c05389eec843fda2bdc4d3"   # 黄栋（bot DM 实测可达）

def build_weekly_report(days: int = 7) -> str:
    """从 store 取数组装 Markdown 周报。所有数字都来自 store 返回值——出处单一"""
    rows, by_c, by_t = store.stats(days=days)
    total = len(rows)
    pct = lambda n: f"{round(n / total * 100)}%" if total else "0%"
    today = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

    lines = [f"# 竞品监控周报（{start} ~ {today}）", "",
             f"**数据口径**：最近 {days} 天，共 {total} 条事件（每条只计一次），来源均为已登记出处", ""]
    if total == 0:
        lines += ["本周无登记事件。采集提醒：每天 10 分钟扫行业新闻并用 add_event 录入。"]
        return "\n".join(lines)

    lines += ["## 一、按竞品分布", ""]
    for k, v in by_c.items():
        lines.append(f"- **{k}**：{v} 条（占 {pct(v)}）")
    lines += ["", "## 二、按事件类型分布", ""]
    for k, v in by_t.items():
        lines.append(f"- **{k}**：{v} 条（占 {pct(v)}）")

    lines += ["", "## 三、事件明细（按日期倒序）", ""]
    for e in rows[:15]:
        lines.append(f"- `{e['date']}` **{e['competitor']}**｜{e['event_type']}｜{e['content'][:60]}")
    if total > 15:
        lines.append(f"- …另有 {total - 15} 条，见事件库")

    lines += ["", "## 四、数据口径说明", "",
              f"- 统计窗口：{start} 起 {days} 天内", "- 总数为去重事件数（每条只计一次）",
              "- 明细与来源链接见事件库 `data/events.db`",
              f"- 本报告由 competitor-monitor 自动生成于 {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    return "\n".join(lines)

def audit_report(md: str, days: int) -> str | None:
    """周报自检：报告里的数字必须都能在数据源或报告模板中找到出处。
    白名单三类：①store 原始数据（含日期分量）②占比派生值 ③模板常数（显示上限等）"""
    rows, by_c, by_t = store.stats(days=days)
    total = len(rows)
    allowed = set(re.findall(r"\d+", json.dumps(rows, ensure_ascii=False)))
    for e in rows:                                   # 日期分量：明细里写的是 12-03 拆开的样子
        y, m, d = e["date"].split("-")
        allowed |= {y, m, d, str(int(m)), str(int(d))}
    allowed |= {str(days), str(total), "15", str(max(0, total - 15))}          # 模板常数
    allowed |= {str(round(v / total * 100)) for v in by_c.values()} if total else set()
    allowed |= {str(round(v / total * 100)) for v in by_t.values()} if total else set()
    now = datetime.now()
    allowed |= {now.strftime("%Y"), now.strftime("%m"), now.strftime("%d"),
                now.strftime("%H"), now.strftime("%M")}          # 落款时间的年月日时分分量
    bad = [c for c in re.findall(r"\d+", md) if c not in allowed]
    return f"报告中的数字{bad}在数据源中无出处" if bad else None

def send_report(md: str) -> str:
    """lark-cli 推送 Markdown 到飞书（bot DM）。
    Windows 注意：npm 的 lark-cli 是 shim，subprocess 必须用 lark-cli.cmd"""
    import shutil
    lark = shutil.which("lark-cli.cmd") or shutil.which("lark-cli.exe") or shutil.which("lark-cli")
    if not lark:
        return "推送失败：找不到 lark-cli（请确认已 npm 全局安装）"
    r = subprocess.run([lark, "im", "+messages-send", "--as", "bot",
                        "--user-id", LARK_USER_ID, "--markdown", md],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    out = r.stdout + r.stderr
    return "已推送飞书" if '"ok": true' in out else f"推送失败：{out[:200]}"

def main():
    ap = argparse.ArgumentParser(description="competitor-monitor 周报")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--push", action="store_true", help="生成后推送飞书")
    args = ap.parse_args()

    md = build_weekly_report(args.days)
    problem = audit_report(md, args.days)
    if problem:
        print(f"[周报自检] ❌ {problem}——已中止推送（防线二应用于报告层）")
        return

    os.makedirs(REPORTS_DIR, exist_ok=True)
    path = os.path.join(REPORTS_DIR, f"weekly_{datetime.now().strftime('%Y%m%d_%H%M')}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"[周报生成] {path}")
    if args.push:
        print("[飞书推送]", send_report(md))
    else:
        print("[提示] 加 --push 推送飞书")

if __name__ == "__main__":
    main()
