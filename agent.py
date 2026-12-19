# -*- coding: utf-8 -*-
"""competitor-monitor M0：竞品监控 Agent（模式迁移自台账Agent）

四层迁移：工具四原则 / 错误转消息 / 防线二对账 / eval 可断言。
M0 范围：JSON 事件库 + 4 工具 + 命令行对话；周报=编排层职责（模型组合工具产出）。
跑法：python agent.py
"""
import json
import os
import re
from datetime import datetime, timedelta
from functools import wraps
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_ollama import ChatOllama
EVENT_TYPES = ("产品发布", "价格调整", "融资", "合作", "舆情", "其他")

# ---------- 事件库（M1：SQLite，见 store.py；换 PostgreSQL 只改 store 层） ----------
import store

# ---------- 错误转消息：工具层异常不向上抛，转成消息让模型自适应 ----------
def _err(fn):
    @wraps(fn)                    # 继承 docstring：@tool 靠它生成 schema
    def wrap(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            return f"错误：工具执行失败（{type(e).__name__}: {e}）。请如实告知用户数据暂不可用。"
    return wrap

# ---------- 四个工具：单一职责 + 口径自描述 + 来源强制 ----------
@tool
@_err
def add_event(competitor: str, event_type: str, content: str, source: str, date: str = "") -> str:
    """录入竞品事件。event_type 只能是：产品发布/价格调整/融资/合作/舆情/其他。
    source 必填（来源链接或出处说明）——无来源事件不入库，防止污染事件库。
    date 格式 YYYY-MM-DD，不传默认今天"""
    if not source.strip():
        return "错误：source 必填（来源链接或出处说明）。无来源事件不入库。"
    if event_type not in EVENT_TYPES:
        return f"错误：event_type 只能是 {'/'.join(EVENT_TYPES)}，收到'{event_type}'"
    eid = store.add_event(competitor.strip(), event_type, content.strip(), source.strip(),
                          date or datetime.now().strftime("%Y-%m-%d"))
    return json.dumps({"口径": "事件已入库", "事件ID": eid,
                       "竞品": competitor.strip(), "类型": event_type}, ensure_ascii=False)

@tool
@_err
def list_events(competitor: str = "", event_type: str = "", days: int = 30) -> str:
    """查询竞品事件清单（瘦身返回：ID+日期+竞品+类型+摘要50字，详情用 event_detail 惰性取）。
    三个过滤参数可组合；不传竞品/类型则全部，days 默认最近30天"""
    rows = store.list_events(competitor=competitor, event_type=event_type, days=days)
    return json.dumps({"口径": f"最近{days}天 / 竞品={competitor or '全部'} / 类型={event_type or '全部'}",
                       "事件总数": len(rows),
                       "清单": [{"ID": e["id"], "日期": e["date"], "竞品": e["competitor"],
                                 "类型": e["event_type"], "摘要": e["content"][:50]}
                                for e in rows[:20]]}, ensure_ascii=False)

@tool
@_err
def event_detail(event_id: int) -> str:
    """按 ID 查单条事件完整详情（含完整内容与来源链接）——惰性加载，配合 list_events 的瘦身清单使用"""
    e = store.get_event(event_id)
    if not e:
        return f"错误：事件ID {event_id} 不存在。"
    return json.dumps(e, ensure_ascii=False)

@tool
@_err
def delete_event(event_id: int, confirm: bool = False) -> str:
    """删除竞品事件（危险操作，两段式确认）。第一段不传 confirm 只返回删除预览；
    向用户复述事件内容并取得确认后，第二段传 confirm=true 才真正删除。删除不可恢复"""
    e = store.get_event(event_id)
    if not e:
        return f"错误：事件ID {event_id} 不存在。"
    if not confirm:
        return json.dumps({"口径": "删除预览（未执行）——请向用户复述并取得确认后传 confirm=true",
                           "待删事件": e}, ensure_ascii=False)
    deleted = store.delete_event(event_id)
    return json.dumps({"口径": "事件已删除" if deleted else "删除失败（不存在）",
                       "事件ID": event_id, "竞品": e["competitor"]}, ensure_ascii=False)

@tool
@_err
def event_stats(competitor: str = "", days: int = 30) -> str:
    """统计事件分布，同时给出【按竞品】与【按类型】两个维度。
    事件总数以'去重事件数'为准（每条只计一次）；两份分布各自汇总，键的维度已在字段名中标明"""
    rows, by_c, by_t = store.stats(competitor=competitor, days=days)
    total = len(rows) or 1
    return json.dumps({"口径": f"最近{days}天 / 竞品过滤={competitor or '全部'}（每条事件只计一次）",
                       "去重事件数": len(rows),
                       "按竞品": by_c,
                       "按类型": {k: f"{v}次（占{round(v/total*100)}%）" for k, v in by_t.items()}}, ensure_ascii=False)

# ---------- 防线二：出处校验（回答中的数字必须能在工具结果或问题里找到出处） ----------
def _strip_think(text: str) -> str:
    """qwen3:4b 偶发把 <think> 思考文本漏进正文——展示与断言前先剥掉"""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()

def audit_numbers(answer: str, tool_texts: list, goal: str = "") -> str | None:
    if not tool_texts:
        return None
    allowed = set(re.findall(r"\d+", " ".join(tool_texts) + " " + goal))
    bad = [c for c in re.findall(r"\d+", answer) if c not in allowed]
    if bad:
        return f"回答中的数字{bad}在工具结果与问题中均无出处"
    return None

# ---------- Agent + 对话 ----------
MODEL = "qwen3:4b"   # 模型选型：4b 整体进显存，绕开 0.40.22 的 CPU_REPACK 加载问题
model = ChatOllama(model=MODEL, temperature=0, num_ctx=4096, reasoning=False,
                   base_url=os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
# 模型选型记录：qwen3:8b 在 0.40.22 的 CPU_REPACK 分层加载需要 3.3GB 连续内存导致加载失败，
# 4b（~2.6GB）可整体进 6GB 显存绕开该问题，且 M0 查询类任务 4b 够用——小模型换大显存冗余
agent = create_agent(model, tools=[add_event, list_events, event_detail, event_stats, delete_event])

def chat(state: dict, goal: str, retries: int = 1) -> dict:
    """单轮对话（M0 无跨会话记忆，M1 加）。返回 {answer, tool_texts, intercepted, warned}"""
    print(f"\n{'='*8} 用户：{goal}")
    info = {"goal": goal, "answer": "", "tool_texts": [], "intercepted": False, "warned": False}
    msgs = state["messages"] + [{"role": "user", "content": goal}]
    result = agent.invoke({"messages": msgs})
    new = list(result["messages"][len(msgs):])
    for m in new:
        if m.type == "ai" and m.tool_calls:
            for tc in m.tool_calls:
                print(f"[工具调用] {tc['name']}({tc['args']})")
        elif m.type == "tool":
            print(f"[工具结果] {str(m.content)[:100]}...")
        elif m.type == "ai" and m.content:
            print(f"[最终回答] {m.content}")
    tool_texts = [str(m.content) for m in new if m.type == "tool"]
    info["tool_texts"] = tool_texts
    final = next((m for m in reversed(new) if m.type == "ai" and getattr(m, "content", None)), None)
    if final is None:
        state["messages"] = state["messages"] + new
        return info
    info["answer"] = _strip_think(final.content)
    problem = audit_numbers(info["answer"], tool_texts, goal)
    fix_content = ""
    if not problem and not tool_texts and re.search(r"\d+\s*个", final.content):
        info["warned"] = True
        print("[防线二] ⚠️ 回答含数量断言但本轮无工具取数——无权威来源，仅警告不拦截")
    if problem and retries > 0:
        info["intercepted"] = True
        print(f"[对账闸门] ⚠️ 拦截：{problem} → 强制重答")
        fix_content = ("你的回答中有数字在工具结果里找不到出处（" + problem +
                       "）。请只使用工具返回的数据重新回答。")
        fix = {"role": "user", "content": fix_content}
        result2 = agent.invoke({"messages": list(result["messages"]) + [fix]})
        new2 = list(result2["messages"][len(result["messages"]):])
        for m in new2:
            if m.type == "ai" and m.content:
                print(f"[重答] {m.content[:200]}")
        final2 = next((m for m in reversed(new2) if m.type == "ai" and getattr(m, "content", None)), None)
        if final2 is not None:
            info["answer"] = _strip_think(final2.content)
        new = new + new2
    state["messages"] = state["messages"] + new
    # 终答审计：纠错消息引用的坏数字视为有出处（闸门不该抓到自己喂回去的回声）
    audit_texts = tool_texts + ([fix_content] if fix_content else [])
    info["final_clean"] = audit_numbers(info["answer"], audit_texts, goal) is None
    return info
    return info

# ---------- 种子数据（示例：正式使用请替换为真实事件+真实来源链接） ----------
def seed_sample():
    """写入 12 条示例种子事件。来源标注为示例——正式启用前请逐条替换为真实链接"""
    today = datetime.now()
    samples = [
        ("来也科技", "产品发布", "发布UiBot社区版新版本，新增AI Agent编排能力", "产品官网News"),
        ("来也科技", "合作", "与某头部制造集团签署自动化平台合作协议", "行业媒体报道"),
        ("影刀RPA", "产品发布", "上线电商自动化场景模板库，覆盖主流平台", "产品官网"),
        ("影刀RPA", "融资", "完成新一轮战略融资，加大AI方向投入", "IT桔子收录"),
        ("实在智能", "产品发布", "发布智能体（Agent）新产品线，主打业务自动化", "产品发布会"),
        ("实在智能", "价格调整", "调整代理商合作政策与订阅价格体系", "渠道通知"),
        ("来也科技", "舆情", "行业媒体讨论RPA厂商向Agent平台转型路径", "行业专栏"),
        ("影刀RPA", "合作", "与电商平台达成生态合作，开放插件市场", "生态公告"),
        ("实在智能", "融资", "获产业资本投资，估值与团队规模扩张", "融资媒体报道"),
        ("来也科技", "其他", "举办年度用户大会，公布客户案例与生态数据", "大会公开资料"),
        ("影刀RPA", "其他", "发布企业客户成功案例白皮书", "官网资源中心"),
        ("实在智能", "产品发布", "迭代Intelligent Automation套件的稳定版", "版本发布说明"),
    ]
    for i, (c, t, content, src) in enumerate(samples):
        store.add_event(c, t, content, f"【示例种子，正式启用前替换为真实链接】{src}",
                        (today - timedelta(days=3 * (i + 1))).strftime("%Y-%m-%d"))
    print(f"[种子入库] {len(samples)} 条示例事件 -> {store.DB_PATH}")

if __name__ == "__main__":
    print("[存储迁移] " + store.migrate_from_json())
    print(f"[事件库] {store.DB_PATH}")
    state = {"messages": []}
    chat(state, "最近30天三家竞品各发生了什么事？哪类事件最多？")
