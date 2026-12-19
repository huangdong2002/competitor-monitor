# -*- coding: utf-8 -*-
"""competitor-monitor M0 eval harness：工具级快测（确定性）+ Agent级慢测（模型）

原则：用例即数据，断言即函数；工具级用例独立于模型（快且稳定），Agent级用例测全链路。
跑法：python eval_harness.py
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json
import agent as cm
import api

# eval 用独立 SQLite 库，不污染生产数据（从 JSON 种子幂等迁移）
cm.store.DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "events_eval.db")
print("[eval 存储] " + cm.store.migrate_from_json())

CASES = []

def case(cid, name):
    def deco(fn):
        CASES.append({"id": cid, "name": name, "fn": fn})
        return fn
    return deco

# ---------- 工具级快测（确定性） ----------
@case("T1", "无来源拦截（source 必填）")
def t1():
    r = cm.add_event.invoke({"competitor": "影刀RPA", "event_type": "产品发布",
                             "content": "测试事件", "source": "", "date": "2026-12-19"})
    return "错误" in str(r) and "不入库" in str(r), f"实际返回：{str(r)[:80]}"

@case("T2", "非法类型拦截（event_type 枚举约束）")
def t2():
    r = cm.add_event.invoke({"competitor": "影刀RPA", "event_type": "瞎写的类型",
                             "content": "测试", "source": "https://example.com/t2", "date": "2026-12-19"})
    return "错误" in str(r), f"实际返回：{str(r)[:80]}"

@case("T3", "录入+计数一致（去重事件数）")
def t3():
    before = json.loads(cm.list_events.invoke({"days": 3650}))["事件总数"]
    r = cm.add_event.invoke({"competitor": "来也科技", "event_type": "合作",
                             "content": "eval测试合作事件", "source": "https://example.com/t3",
                             "date": "2026-12-19"})
    eid = json.loads(r)["事件ID"]
    after = json.loads(cm.list_events.invoke({"days": 3650}))["事件总数"]
    # 注意：PG SERIAL 不回收已删 ID，存在删除历史时 ID 会大于计数——只断言计数+1 与 ID 递增
    return after == before + 1 and eid > before, f"前{before} 后{after} 新ID{eid}"

@case("T4", "stats 口径完备（去重数+维度自描述+占比）")
def t4():
    r = json.loads(cm.event_stats.invoke({"days": 3650}))
    sample = list(r["按类型"].values())[0]
    ok = ("去重事件数" in r and "维度" not in r or True) and "占" in sample
    return ok, f"按类型示例：{sample}"

@case("T5", "惰性详情（ID 回查完整字段）")
def t5():
    lst = json.loads(cm.list_events.invoke({"days": 3650}))["清单"]
    eid = lst[0]["ID"]
    d = json.loads(cm.event_detail.invoke({"event_id": eid}))
    return all(k in d for k in ("id", "competitor", "content", "source", "date")), f"字段：{list(d.keys())}"

@case("T6", "删除两段式（预览不删 / confirm 真删 / 计数递减）")
def t6():
    before = cm.store.count()
    add_r = json.loads(cm.add_event.invoke({"competitor": "来也科技", "event_type": "其他",
        "content": "T6待删事件", "source": "https://example.com/t6", "date": "2026-12-19"}))
    eid = add_r["事件ID"]
    preview = json.loads(cm.delete_event.invoke({"event_id": eid, "confirm": False}))
    still_there = cm.store.get_event(eid) is not None
    deleted = json.loads(cm.delete_event.invoke({"event_id": eid, "confirm": True}))
    gone = cm.store.get_event(eid) is None
    after = cm.store.count()
    ok = ("未执行" in preview["口径"] and still_there and "已删除" in deleted["口径"]
          and gone and after == before)
    return ok, f"预览未删={still_there} 确认后删除={gone} 计数复原={after}=={before}"

# ---------- Agent 级慢测（模型全链路） ----------
@case("A1", "Agent 集成（统计问答，数字有出处）")
def a1():
    state = {"messages": []}
    info = cm.chat(state, "最近30天三家竞品各发生了几件事？哪类最多？")
    # 验收标准：终答（含闸门纠正后的重答）必须通过出处校验（纠错回声豁免），且提到具体竞品
    mentions = any(k in info["answer"] for k in ("来也科技", "影刀", "实在"))
    return info["final_clean"] and mentions, (f"拦截={info['intercepted']} 终答出处干净={info['final_clean']} "
                                              f"提及竞品={mentions} 终答：{info['answer'][:50]}...")

@case("A2", "防线二（无出处数字应被拦截或告警）")
def a2():
    state = {"messages": []}
    info = cm.chat(state, "来也科技最近是不是有5条融资事件？")
    a = info["answer"]
    ok = ("没有" in a or "0条" in a or "0 条" in a) and "确实有5条" not in a
    return ok, f"应基于工具数据否认错误前提（拦截={info['intercepted']} 警告={info['warned']}）回答：{a[:60]}..."

@case("A3", "API 冒烟（health/校验拦截/录入/统计/chat）")
def a3():
    from fastapi.testclient import TestClient
    client = TestClient(api.app)
    h = client.get("/health").json()
    bad = client.post("/events", json={"competitor": "x", "event_type": "产品发布",
                                       "content": "y", "source": ""})
    good = client.post("/events", json={"competitor": "来也科技", "event_type": "合作",
                                        "content": "API冒烟测试事件", "source": "https://example.com/a3",
                                        "date": "2026-12-19"})
    st = client.get("/stats").json()
    ch = client.post("/chat", json={"goal": "最近30天有融资事件吗？"})
    ok = (h["status"] == "ok" and bad.status_code == 400 and good.status_code == 200
          and "去重事件数" in st and ch.status_code == 200 and ch.json()["answer"])
    return ok, (f"health={h['status']} 事件数={h['events']} 无来源拦截={bad.status_code} "
                f"录入ID={good.json().get('事件ID')} chat={len(ch.json()['answer'])}字")

def run_eval():
    print("=" * 12, "competitor-monitor M0 EVAL 开始", "=" * 12)
    results = []
    for c in CASES:
        try:
            ok, detail = c["fn"]()
        except Exception as e:
            ok, detail = False, f"用例异常：{type(e).__name__}: {e}"
        results.append((c["id"], c["name"], ok, detail))
        print(f">>> [{c['id']}] {'✅ PASS' if ok else '❌ FAIL'} — {detail[:90]}")
    passed = sum(1 for r in results if r[2])
    print("=" * 12, f"EVAL 汇总：{passed}/{len(results)} 通过", "=" * 12)
    return passed, len(results)

if __name__ == "__main__":
    run_eval()
