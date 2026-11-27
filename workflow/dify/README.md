# 资讯追踪工作流（Dify）

对应 `workbench_build/工作台优化方案.md` 第 10.4 节，已在本地 Dify 1.9.2 完成部署与真实运行验证。

## 交付文件

| 文件 | 用途 |
|---|---|
| `life_desk_news.yml` | 手工编写的 DSL 源文件，9 节点（开始 / 去重 / 打分 / 阈值过滤 / 条件分支 / 摘要 / 输出治理 / 结束），可直接导入 Dify |
| `life_desk_news_exported.yml` | 从已部署 Dify 应用导出的 DSL（不含密钥），与线上版本完全一致，可直接复现 |
| `run_workflow.py` | 在 Dify api 容器内真实运行工作流的脚本（含示例输入） |
| `redeploy.py` | 重新导入 + 发布 + 修正 `app.workflow_id` 的脚本，改 DSL 后可复用 |

## 线上状态

- 应用名：`life_desk_news`；App ID：`5a40a89e-5223-4094-94af-7d5a4ba3f0d6`
- 当前已发布工作流：`684c901e-c160-4803-93cf-d4c0d8c91c8e`
- 运行脚本不硬编码个人邮箱 / 租户 ID，通过环境变量注入：`DIFY_ADMIN_EMAIL`、`DIFY_TENANT_ID`、`DIFY_APP_ID`。在你的环境里 export 后再执行即可。
- 访问：`http://localhost/apps`，登录后进入应用「life_desk_news」
- 模型供应商：**DeepSeek 官方插件** `langgenius/deepseek:0.0.28`，凭证名「DeepSeek 主账号」，已加密落库
- 实际模型：`deepseek-v4-flash`（插件 0.0.28 不再提供 `deepseek-chat`）

## 节点链路

```
开始(资讯批次 JSON)
  → 2 去重（URL/标题 MD5 哈希，过滤空标题）
  → 3 打分（LLM，0-10 分，strict JSON，temperature=0）
  → 4 阈值过滤（输出治理 + JSON 解析 + 阈值 + top 3）
  → 5 条件分支（有新增才推送）
  → 6 摘要（LLM，每条最多 2 句 + 链接）
  → 7 输出治理（剥离 <think> 思考段）
  → 8 结束（简报 + 批次统计）
```

## 关键设计：输出治理

DeepSeek v4 会在正文前输出 `<think>...</think>` 推理段，直接 `json.loads` 会失败。因此两个 LLM 节点之后都做了治理：

- **节点 4**：先剥离 `<think>` / `<!-- -->` / 代码块围栏，再解析 JSON；失败时截取首个 `{` 到末个 `}` 重试；仍失败则安全降级为空数组，绝不把脏数据写进简报。
- **节点 7**：剥离简报中的思考段，保证推送内容干净。

这正是 JD 里反复出现的「模型输出治理 / 幻觉抑制」——面试可以直接讲这个坑和解法。

## 真实运行验证（2026-11-27）

输入 3 条（其中 1 条重复），结果：

| 指标 | 值 |
|---|---|
| 状态 | `succeeded` |
| 去重 | 3 条 → 2 条 |
| 入简报 | 2 条 |
| 总步数 | 8 |
| 耗时 | 4.92 秒 |
| Tokens | 1402 |
| Run ID | `9bdad725-cc93-4cd2-ac86-85b5c609eb77` |

简报输出（已剥离思考段）：

```
1. 【DeepSeek 发布新一代推理模型，Agent 工具调用能力提升】新一代推理模型强化了 Agent 工具调用能力。技术栈随之更新，求职者应检查项目中的工具调用链，并补充适配经验。
   链接：https://example.com/news/deepseek-reasoning

2. 【Dify 1.9 工作流支持结构化输出，RAG 知识库可直接引用】Dify 1.9 工作流新增结构化输出，RAG 知识库可直接引用。门槛较低、便于落地，适合做成 RAG 与工作流作品。
   链接：https://example.com/news/dify-19
```

## 复现步骤

1. 打开 `http://localhost/apps` → 导入 DSL（`life_desk_news_exported.yml`）
2. 在「模型供应商」确认 DeepSeek 凭证存在
3. 在应用里点「运行」，输入 `news_batch`：
   ```json
   [{"title":"DeepSeek 发布新一代推理模型","url":"https://example.com/a","source":"示例","published_at":"2026-11-27"}]
   ```
4. 查看输出 `brief` / `input_count` / `unique_count` / `kept_count`

若需要改 DSL 后重新部署：

```bash
docker cp life_desk_news.yml docker-api-1:/tmp/life_desk_news.yml
docker cp redeploy.py docker-api-1:/tmp/redeploy.py
docker exec docker-api-1 sh -c 'cd /app/api && PYTHONPATH=/app/api python /tmp/redeploy.py'
```

## 环境配置说明

插件沙箱原用 `pypi.org` 装依赖，国内网络超时导致 DeepSeek 插件安装失败。已在 `dify-1.9.2/docker/.env` 中启用清华源并增大超时：

```
PIP_MIRROR_URL=https://pypi.tuna.tsinghua.edu.cn/simple
PLUGIN_PYTHON_ENV_INIT_TIMEOUT=600
```

换机器部署时务必保留这两行。

## 面试讲法

不要说「我搭了个 Dify 工作流」。按这个顺序讲：

1. **场景**：求职期间要持续跟踪 AI 行业动态，手动刷太慢。
2. **问题**：资讯重复、质量参差、模型还会把思考过程混进输出。
3. **解法**：9 节点工作流，规则去重 + LLM 打分 + 阈值过滤 + 输出治理；模型输出一律不可信，两处都做了兜底。
4. **数据**：3→2 去重、8 步、4.92 秒、1402 tokens，全部实测。
5. **边界**：回写数据表这一步还没接（DSL 里留了位置），下一步用 HTTP 节点接工作台 API。
