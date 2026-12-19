# competitor-monitor · 竞品监控周报 Agent（M2 已上线）

> 把竞品动态的「采集 → 存储 → 分析 → 周报」做成一条自动化的 Agent 流水线，人只做判断。
> 当前：采集/存储/分析/周报/飞书推送全链路已通，eval 9 用例全绿，Windows 定时任务每周一 09:00 自动出报。

## 为什么做

竞品与市场信息散在多个渠道，靠人工每天翻、抄、拼周报，重复、易漏，也很难沉淀成长期可追踪的对比。想做的事很简单：把重复劳动交给一条流水线，人只看变化和结论。

我是 RPA 工程师，日常维护 43 个自动化机器人。旧流程是每周人工扫新闻 → 手工汇总 Word → 发群里——**花 30~60 分钟，数字没有出处校验，错了没人知道**。这个项目把采集压缩到 10 分钟/天，周报由 Agent 从事件库生成、数字全部带出处、每周一自动推送到飞书。

## 功能与现状

- [x] 事件采集：`add_event` 录入竞品事件，来源链接必填——无来源不入库（源头防污染）
- [x] 智能问答：`/chat` 全链路问答（"最近30天影刀有什么动作"自动查库作答）
- [x] 防幻觉防线：回答中每个数字必须能在工具结果里找到出处（对账闸门，累计拦截 3 类错误并修正自身 2 次假阳性）
- [x] 周报自动化：`report.py` 生成带口径的 Markdown 周报 → 飞书 bot DM 推送 → Windows 定时任务每周一 09:00
- [x] 危险操作两段式：删除事件先预览再确认，API/工具层都拦截一步到位的误删
- [x] eval 回归：9 用例（工具级 6 + Agent 级 2 + API 冒烟 1）一条命令跑分，当前 9/9
- [ ] PostgreSQL 容器实测（docker-compose 已就绪）
- [ ] 云端部署

## 技术方案

```
用户采集(10分钟/天) → 事件库(SQLite/PostgreSQL 双后端) → 4工具+Agent循环(LangChain 1.0 + Qwen3:4b 本地)
    → 防线二出处校验 → FastAPI 端点 → 周报编排(report.py) → 飞书 bot DM
```

- **技术栈**：LangChain 1.0 + Qwen3:4b（Ollama 本地推理）+ FastAPI + SQLite/PostgreSQL 双后端 + Docker + lark-cli
- **关键取舍**：
  - 采集手动而非爬虫——合规零风险；Agent 的价值在采集后的结构化与防幻觉，不在抓取
  - Qwen3:4b 而非 8b——4b 整体进 6GB 显存，绕开 Ollama 0.40.22 的 CPU 分层加载缺陷；查询类任务 4b 够用
  - SQLite→PostgreSQL 双后端——工具层零改动，`DB_BACKEND` 环境变量一键切换
  - bigram 检索记忆（零依赖）——当前规模够用，数据量上来再上向量库
- **防线设计**（对概率模型的三道围栏）：代码级静默重试（瞬时故障自愈）→ 错误转消息（持续故障自适应降级）→ 出处校验闸门（无出处数字出不了门）

## 快速开始

```bash
git clone https://github.com/huangdong2002/competitor-monitor.git
cd competitor-monitor
pip install -r requirements.txt
ollama pull qwen3:4b

python agent.py            # 命令行对话（SQLite）
uvicorn api:app --port 8000   # API 服务
python report.py --days 7 --push   # 周报生成并推送飞书
python eval_harness.py     # eval 回归（9 用例）
docker-compose up          # Docker（含 PostgreSQL）
```

## 项目结构

```
├── agent.py          # 5 工具（含两段式删除）+ Agent 循环 + 防线二对账闸门
├── store.py          # 存储层（SQLite/PostgreSQL 双后端，env 切换）
├── api.py            # FastAPI 端点（/health /events CRUD /stats /chat）
├── report.py         # 周报编排（生成/自检/推送）
├── eval_harness.py   # 9 用例自动化回归
├── data/             # 事件库（SQLite + JSON 种子）
├── reports/          # 周报归档
└── docs/migration-plan.md   # 模式迁移与里程碑记录（M0~M2 验收细节）
```

## 关于我

**黄栋** · 企业 AI 落地架构师（RPA / 自动化工程背景）

- 主页：https://huangdong2002.github.io
- 邮箱：2518290110@qq.com
