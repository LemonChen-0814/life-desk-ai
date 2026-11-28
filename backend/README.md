# 随手记智能解析后端（路线 B）

把工作台的「随手记」从本地关键词规则升级为 **LLM + Function Calling（工具调用）** 的结构化抽取服务。

设计边界：**只负责理解，不负责写库**。写库仍走前端 `chatConfirm() → saveRecord()`，因此 22 期数据和 126 项回归测试不受影响。

## 快速启动

### 方式一：Docker（推荐，一键启动）

```bash
cd backend
cp .env.example .env        # 填入你自己的 LLM_API_KEY
docker compose up -d --build
curl http://localhost:8000/api/health
```

`Dockerfile` 配国内 pip 源，`docker-compose.yml` 带健康检查与自动重启。实测 `/api/parse` 可正常返回结构化字段。

### 方式二：本地 Python

```bash
cd backend
python -m venv .venv
# Windows
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000

# macOS / Linux
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

配置：复制 `.env.example` 为 `.env`，填入 `LLM_API_KEY`。默认走 DeepSeek 的 OpenAI 兼容接口；换 `LLM_BASE_URL` + `LLM_MODEL` 即可切到通义 / 智谱。

前端默认指向已部署的公网 HTTPS 端点；本地开发时把 `LIFE_DESK_LLM_ENDPOINT` 改回 `http://127.0.0.1:8000/api/parse` 即可连本机服务。

**证书策略**：默认用 `certifi` 严格校验；仅当部署环境的 HTTPS 代理证书不在 CA 包中时，设 `INSECURE_SKIP_VERIFY=1` 放宽（本项目云端沙箱即此情况）。本地和生产自部署请保持留空。

## 接口

| 端点 | 说明 |
|---|---|
| `GET /api/health` | 健康检查：模型是否配置、启用的板块、是否 strict 模式 |
| `POST /api/parse` | 输入 `{text, kind_hint?}`，输出 `{kind, fields, confidence, note, warnings, latency_ms}` |
| `POST /api/rag` | 阶段 3 的知识库问答入口，当前返回 501，**不假装可用** |

## Function Calling 链路

1. 三个工具 `record_expense` / `record_job` / `record_workout`，参数 schema 与前端 `CHAT_FIELD_DEFS` 逐字段对齐。
2. 第一次请求带 `tools`，让模型做**板块分类 + 字段抽取**（一次调用完成两件事）。
3. 后端 `sanitize()` 做字段白名单 + 日期 / 枚举 / 数值 / 布尔校验，越界字段剔除并记录 warnings，按 warning 数量降置信度。
4. 第二次请求把工具执行结果回传，完成工具调用闭环，拿到一句话说明。
5. 任何异常返回非 2xx，前端 `chatParseSmart()` 自动回退本地规则引擎，本次会话停用后端避免反复等待。

关键设计：`_confidence` 与 `_note` 是模型自评字段，在 `sanitize()` 里被剔除，**不会写进数据表**。

`core.py` 存放字段定义、工具 schema 和校验逻辑，无第三方依赖；`app.py`（FastAPI 服务）与评测脚本共用同一份白名单，避免两处漂移。

## 最终架构：混合路由（规则守门 + LLM 抽取）

实测发现纯 LLM 对「2000」「gh」「花了3小时准备面试」这类无意义输入会硬猜板块，分类准确率反而从规则的 98% 掉到 92%。因此最终采用混合路由：

- 规则引擎 `kind=null`（判不出板块）→ **不调模型**，直接让用户选板块；
- 规则引擎判出板块 → 调 LLM 抽取字段。

前端 `chatParseSmart(text, forced, ruleResult)` 已实现守门。

## 实测结果（DeepSeek deepseek-chat，50 条，固定日期 2026-11-21）

| 方案 | 分类 | 字段 | 整条全对 | P95 | 回退 |
|---|---|---|---|---|---|
| 纯规则 | 98% | 80.6% | 70% | — | 0 |
| 纯 LLM | 92% | 97.8% | 88% | 1389ms | 1 |
| **混合路由** | **98%** | **97.8%** | **94%** | **1274ms** | **0** |

求职场景整条全对：规则 30% → 混合路由 100%。

评测脚本（按顺序跑）：

```bash
node eval_rule.js          # 规则基线，导出 rule_results.json
python eval_direct.py      # 纯 LLM 直连实测，导出 eval_llm_result.json
python eval_hybrid.py      # 混合路由实测，导出 eval_hybrid_result.json
```

`eval_direct.py` 用标准库 `urllib` 直连接口，不依赖 fastapi/httpx，适合本地装不上依赖时先验证核心链路。

## 前端如何接入

`frontend/index.html` 中：

- `chatParseSmart()`：新增在 `chatCardHtml()` 之前，900ms 超时，失败静默回退。
- `chatSend()` / `chatSwitchKind()`：同步规则结果先出（保证原有测试与即时体验），LLM 回来后由 `chatApplyLLM()` 覆盖草稿和确认卡。
- `chatConfirm()`：**未改动**。

测试断言有 3 处随架构更新（原断言为「零 fetch / 零外链」，路线 B 需要调用本地后端）：

- `_runtime_check.js`：「零外部依赖无 API 密钥」→「无硬编码密钥与外链依赖」，仍禁止外部服务与密钥。
- `_check19.py`、`_check20.py`：外链白名单加入 `http://127.0.0.1:8000`（本地回环，非外链）。

## 评测

```bash
# 规则引擎基线（不需要 Key，可复现）
node eval_rule.js

# LLM 侧（需 .env 配好 Key 且服务已启动）
python eval_llm.py
```

`cases.json` 共 50 条：30 条正例、8 条歧义、6 条长句、6 条边界，固定日期 2026-11-21 保证可复现。

规则基线实测：板块分类 **98%**、字段准确率 **80.6%**、整条完全正确 **70%**；其中求职场景整条全对仅 **30%**（公司名抽不出来），这正是 LLM 要补的短板。

LLM 侧数字必须在你填好 Key 后由 `eval_llm.py` 实测产出，脚本在 Key 缺失时直接退出，不生成任何数字。
