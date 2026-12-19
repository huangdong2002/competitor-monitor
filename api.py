# -*- coding: utf-8 -*-
"""competitor-monitor M1：FastAPI 端点

MVP 端点集：/health /events(CRUD子集) /stats /chat（Agent全链路，含防线二）。
跑法：uvicorn api:app --reload --port 8000
"""
import json
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import agent as cm
import store

app = FastAPI(title="competitor-monitor API", version="M1")

@app.on_event("startup")
def startup():
    print("[API 启动] " + store.migrate_from_json())

class EventIn(BaseModel):
    competitor: str
    event_type: str
    content: str
    source: str
    date: str = ""

class ChatIn(BaseModel):
    goal: str

@app.get("/health")
def health():
    return {"status": "ok", "events": store.count(), "model": cm.MODEL}

@app.post("/events")
def add_event(ev: EventIn):
    """录入竞品事件——校验规则与工具层完全一致（单一口径）"""
    if not ev.source.strip():
        raise HTTPException(status_code=400, detail="source 必填（来源链接或出处说明）。无来源事件不入库。")
    if ev.event_type not in cm.EVENT_TYPES:
        raise HTTPException(status_code=400,
                            detail=f"event_type 只能是 {'/'.join(cm.EVENT_TYPES)}，收到'{ev.event_type}'")
    eid = store.add_event(ev.competitor.strip(), ev.event_type, ev.content.strip(),
                          ev.source.strip(),
                          ev.date or __import__("datetime").datetime.now().strftime("%Y-%m-%d"))
    return {"口径": "事件已入库", "事件ID": eid}

@app.get("/events")
def list_events(competitor: str = "", event_type: str = "", days: int = 30):
    """瘦身清单（与工具层同口径：ID+日期+竞品+类型+摘要）"""
    return json.loads(cm.list_events.invoke(
        {"competitor": competitor, "event_type": event_type, "days": days}))

@app.get("/events/{event_id}")
def event_detail(event_id: int):
    r = cm.event_detail.invoke({"event_id": event_id})
    if r.startswith("错误"):
        raise HTTPException(status_code=404, detail=r)
    return json.loads(r)

@app.delete("/events/{event_id}")
def delete_event(event_id: int, confirm: bool = False):
    """两段式删除：无 confirm 返回预览（200），confirm=true 才真删——危险操作不一步到位"""
    r = cm.delete_event.invoke({"event_id": event_id, "confirm": confirm})
    if r.startswith("错误"):
        raise HTTPException(status_code=404, detail=r)
    return json.loads(r)

@app.get("/stats")
def event_stats(competitor: str = "", days: int = 30):
    """统计分布（含去重事件数与占比——派生值由后端预计算）"""
    return json.loads(cm.event_stats.invoke({"competitor": competitor, "days": days}))

@app.post("/chat")
def chat(req: ChatIn):
    """Agent 全链路问答（含防线二对账）——M1 每次请求独立会话"""
    state = {"messages": []}
    info = cm.chat(state, req.goal)
    return {"answer": info["answer"], "intercepted": info["intercepted"],
            "warned": info["warned"], "tool_used": bool(info["tool_texts"])}
