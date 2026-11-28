# 我的生活台 · Life Desk AI

> 一个从「个人效率工具」演进为「AI 应用工程实践」的作品集。**30 期真实使用反馈迭代**、8 个板块、10 张绑定表，包含 **LLM 混合路由随手记** 与 **Dify 资讯追踪工作流**。
>
> 面向岗位：AI 应用开发 / AI 全栈 / AI 产品。

---

## 在线体验与界面截图

| 入口 | 说明 |
|---|---|
| **[工作台前端](https://workbuddy.link/p/fQw5RZ2BEeHz4DrhzUh1Fe)** | 打开即可用；随手记说一句话 → AI 自动归类并抽取字段 → 确认后写入。读写数据需登录 WorkBuddy 账号。 |
| **智能解析 API** | `POST https://life-desk-llm.app.workbuddy.host/api/parse?sharecode=FCJM2R3WOU`，Body `{"text":"昨天在美团点外卖花了38块5"}`。公网 HTTPS，Function Calling + 字段白名单，可直接 curl 验证。 |
| **[界面截图导览](docs/screenshots/)** | 8 张主要界面截图，数据全部为示例，替代演示视频，1 分钟看完产品结构。 |

**首页预览：**

![首页总览](docs/screenshots/01-home.png)

**随手记（技术核心）：**

![随手记面板](docs/screenshots/02-chat.png)

> 截图中的公司、金额、面试题均为示例数据，不含真实个人信息。

### 本地一键启动后端（Docker）

```bash
cd backend
cp .env.example .env        # 填入你自己的 LLM_API_KEY
docker compose up -d --build
curl http://localhost:8000/api/health
```

- `Dockerfile` 用国内 pip 源，`docker-compose.yml` 带健康检查，`restart: unless-stopped`。
- 实测：`/api/health` 正常，`/api/parse` 经 DeepSeek 返回结构化字段（开支 / 求职 / 健康三板块）。
- 证书策略：默认严格校验（certifi）；仅云端沙箱代理环境通过 `INSECURE_SKIP_VERIFY=1` 放宽，见 `backend/README.md`。

---

## 1. 问题

求职期间信息散在多个地方：开支、投递、健康打卡、行业动态、待办、计划、面试准备各用一个工具，切换成本高；想「说一句话就记下」又只能靠关键词规则，长句和歧义句经常理解错；行业资讯靠手动刷，重复且跟不上。

三个具体问题：

1. **记录慢**：随手记是本地关键词打分 + 正则抽字段，公司名和长句抽不出来（求职场景整条全对只有 30%）。
2. **资讯乱**：每 4 小时抓一次 AI 动态，重复、质量参差，且模型会把 `<think>` 思考段混进简报。
3. **能力不可见**：纯前端 SDK 的实现，面试官看不到 LLM 调用、Prompt、工作流编排这些 JD 高频能力。

## 2. 方案

按「不推翻已有数据、不破坏回归测试、不把密钥写进前端」三条硬约束改造：

| 模块 | 做法 | 解决什么 |
|---|---|---|
| **随手记混合路由** | 规则引擎先守门，判不出板块就不调模型；判得出才用 LLM + Function Calling 抽字段，失败静默回退规则 | 公司名 / 长句抽取，同时抑制模型对无意义输入硬猜板块 |
| **Dify 资讯工作流** | 9 节点：开始 → 去重 → 打分 → 阈值过滤 → 条件分支 → 摘要 → 输出治理 → 结束 | 去重、打分、推送闭环，模型输出治理 |
| **工程化** | FastAPI 后端 + 字段白名单 + 50 条评测集 | 把 LLM 调用、Prompt、校验、评测变成可展示的工程证据 |

设计边界：**后端只负责理解，不负责写库**。写库仍走前端 `chatConfirm() → saveRecord()`，所以原有数据和回归测试零风险。

## 3. 架构

### 现状（已上线）

```
浏览器（单文件 HTML，零构建）
  ├─ 8 个板块 UI ──────────────→ WorkBuddy 资料库 SDK ─→ 10 张绑定表
  ├─ 随手记 ─→ 规则守门 ─→ 公网 HTTPS FastAPI ─→ DeepSeek API
  │              │                    │
  │              └─ 判不出板块：让用户选，不调模型
  │                                   └─ 超时/异常：静默回退规则引擎
  └─ 定时自动化 ─→ 资讯表 + 每日简报 + 面试演练分析
```

### 目标（阶段 3–4，部分已落地）

```
浏览器 → FastAPI → LLM / 向量库(FAISS) / 资料库表
              │
              └─ Dify 工作流：采集 → 去重 → 打分 → 摘要 → 推送 → 回写
```

两张架构图见 [`docs/architecture-current.svg`](docs/architecture-current.svg) 与 [`docs/architecture-target.svg`](docs/architecture-target.svg)，工作台配置脱敏版见 [`docs/工作台档案.md`](docs/工作台档案.md)。

## 4. 技术栈

| 层 | 技术 | 说明 |
|---|---|---|
| 前端 | 原生 HTML / CSS / JavaScript | 单文件、零依赖、零构建；双主题 + 移动端适配 + PWA 添加到主屏幕 |
| 数据 | WorkBuddy 资料库 SDK | 10 张表 CRUD，乐观写入（点击 1–2 秒延迟 → 即时） |
| 后端 | Python FastAPI | OpenAI 兼容协议、Function Calling 两轮调用、字段白名单校验 |
| 模型 | DeepSeek | `deepseek-chat`（评测）、`deepseek-v4-flash`（Dify 工作流） |
| 工作流 | Dify 1.9.2 社区版 | Docker Compose 自部署，DSL 可导出复现 |
| 评测 | 50 条测试集 + Node/Python 双脚本 | 分类 / 字段 / 整条全对准确率、P50 / P95 延迟、回退率 |

仓库不含任何密钥：`.env` 被 `.gitignore` 排除，仅提供 `.env.example` 模板。前端源码中的 `data-sp-database-id` 是 WorkBuddy 平台内部表标识（需页面所有者登录才可访问），不是密钥；对外文档已用占位符表示。

## 5. 数据（全部实测，非估算）

### 随手记解析：50 条测试集

| 方案 | 板块分类 | 字段准确率 | 整条全对 | P50 | P95 | 回退 |
|---|---|---|---|---|---|---|
| 纯规则 | 98%（49/50） | 80.6%（75/93） | 70%（35/50） | ~0 | — | 0 |
| 纯 LLM | 92%（46/50） | 97.8%（91/93） | 88%（44/50） | 928ms | 1389ms | 1 |
| **混合路由（采用）** | **98%（49/50）** | **97.8%（91/93）** | **94%（47/50）** | **913ms** | **1274ms** | **0** |

- 分组：开支 100%、求职 100%、健康 80%、歧义 88%、长句 100%、边界 100%。
- **求职场景整条全对：规则 30% → 混合路由 100%**（公司名抽不出来是规则引擎的短板）。
- 纯 LLM 分类反而更差：对「2000」「gh」「花了3小时准备面试」这类无意义输入会硬猜板块，98% → 92%。混合路由用规则守门拦下 3 条，把分类拉回 98%。

### Dify 资讯工作流：端到端真实运行

| 指标 | 值 |
|---|---|
| 状态 | `succeeded` |
| 去重 | 3 条 → 2 条 |
| 入简报 | 2 条 |
| 步数 / 耗时 / tokens | 8 步 / 4.92 秒 / 1402 tokens |

调试中发现 DeepSeek v4 会在正文前输出 `<think>...</think>`，直接 `json.loads` 静默失败、产出空简报但状态仍是 `succeeded`。在打分解析和简报出口两处加了输出治理（剥离思考段 / 注释 / 代码围栏，失败时截取 `{...}` 重试，仍失败安全降级）。这正是 JD 反复出现的「模型输出治理 / 幻觉抑制」。

### 产品迭代

- 30 期迭代，每期由真实使用反馈驱动（摘要见 [`docs/工作台档案.md`](docs/工作台档案.md)）。
- UI 回归 + 专项检查全部通过，发布态逐项核验。
- 乐观写入把点击延迟从 1–2 秒降到即时。

## 6. 怎么跑

```bash
# 1. 前端：直接用浏览器打开
#    frontend/index.html（无构建步骤）

# 2. 后端（可选，不启动则自动降级为规则引擎）
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt      # Windows
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000

# 3. 配置密钥：复制 .env.example 为 .env，填入 LLM_API_KEY
#    .env 已被 git 忽略，不会上传

# 4. 评测
node eval_rule.js          # 规则基线，无需 Key
python eval_direct.py      # 纯 LLM 直连实测
python eval_hybrid.py      # 混合路由实测

# 5. Dify 工作流
#    导入 workflow/dify/life_desk_news_exported.yml，步骤见该目录 README
```

运行脚本会导出 `*_result.json`，所有数字可复现。完整实现说明见 [`backend/README.md`](backend/README.md) 与 [`workflow/dify/README.md`](workflow/dify/README.md)。

## 7. 已知限制（如实写）

1. **FastAPI 服务未做运行时验证**：环境 pip 无法获取 PyPI 索引，核心 LLM 链路已用标准库直连实测通过；服务层需在本机装好依赖后按上面命令启动。
2. **HTTPS 页面会拦截本地 `http://127.0.0.1:8000`**：线上演示走公网 HTTPS 后端，本地打开则可用 LLM 解析。
3. **公开链接需 WorkBuddy 账号登录**才能读写数据，因此[界面截图](docs/screenshots/)是无需登录的展示入口。
4. **iOS 无 Service Worker**，无法完全离线；弱网 / 首屏有缓存兜底。
5. **Dify 工作流第 8 步「回写数据表」未接 HTTP 节点**，DSL 里留了位置，是明确的下一步。
6. **评测集 50 条**，样本量小，只用于方案对比，不代表生产环境效果。
7. **无用户系统 / 无数据库 / 无并发设计**：定位是个人效率工具，不是多租户产品。
8. **后台分析受每小时调度粒度限制**：分钟级结果需引入常驻服务，当前用乐观更新 + 轮询改善感知速度。

---

## 面试速查

- **为什么引入 AI**：求职场景整条全对 30% → 100%，公司名抽取是规则引擎硬伤。
- **为什么不用纯 LLM**：无意义输入会硬猜板块，分类 98% → 92%；用规则守门把分类拉回 98%。
- **怎么证明不是玩具**：50 条评测集、三方案对比、P95 延迟、回退率、Dify DSL 可导出复现、8 张真实界面截图。
- **最值得讲的坑**：`<think>` 导致 `json.loads` 静默失败、工作流状态却是 `succeeded`——两处输出治理解决。
- **边界要坦诚**：回写节点未接、服务未运行时验证、评测样本小。诚实 + 有路线图比装懂稳。
- **可视化也讲工程**：进度条语义从「截止紧迫度」纠正为「真实完成度」，逾期改由颜色表达，避免数值撞车。
