"""我的生活台 · 随手记智能解析后端

路线 B：OpenAI 兼容协议 + Function Calling（工具调用）+ 字段白名单校验。
设计约束：
  1. 只做「理解」，不做「写库」——写库仍走前端 chatConfirm() -> saveRecord()。
  2. 任何异常都返回非 2xx，前端 chatParseSmart() 自动回退本地规则引擎。
  3. 密钥只从环境变量读取，前端不接触任何凭证。

启动：
  cp .env.example .env  # 填 LLM_API_KEY
  uvicorn app:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from typing import Any, Optional

import certifi
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core import FIELD_DEFS, SYSTEM_PROMPT, build_tools, sanitize

load_dotenv()

BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
STRICT_URL = os.getenv("LLM_STRICT_BASE_URL", "").strip().rstrip("/")
STRICT = bool(STRICT_URL)
API_KEY = os.getenv("LLM_API_KEY", "")
MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "6"))
ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]


class ParseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    kind_hint: Optional[str] = Field(default=None, description="用户在确认卡手动切换的板块")


class ParseResponse(BaseModel):
    kind: str
    fields: dict[str, Any]
    confidence: float
    note: str
    warnings: list[str]
    source: str = "llm"
    latency_ms: int


app = FastAPI(title="我的生活台 · 智能解析 API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type"],
)


async def _chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    url = (STRICT_URL or f"{BASE_URL}/chat/completions")
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 500,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    # 证书校验：默认用 certifi 严格校验；仅当部署沙箱的 HTTPS 代理证书不在 CA 包中时，
    # 才通过 INSECURE_SKIP_VERIFY=1 放宽（该环境无法注入自有 CA）。生产自部署请勿开启。
    verify_mode = False if os.getenv("INSECURE_SKIP_VERIFY", "") == "1" else certifi.where()
    async with httpx.AsyncClient(timeout=TIMEOUT, verify=verify_mode) as client:
        resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code != 200:
        raise RuntimeError(f"模型服务返回 {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    try:
        return data["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError("模型响应结构异常") from exc


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "model_configured": bool(API_KEY and not API_KEY.startswith("sk-replace")),
        "model": MODEL,
        "strict": STRICT,
        "kinds": list(FIELD_DEFS),
    }


@app.post("/api/parse", response_model=ParseResponse)
async def parse(req: ParseRequest) -> ParseResponse:
    started = time.perf_counter()
    if not API_KEY or API_KEY.startswith("sk-replace"):
        raise HTTPException(status_code=503, detail="LLM_API_KEY 未配置，前端应回退规则引擎")

    hint = req.kind_hint if req.kind_hint in FIELD_DEFS else None
    tools = build_tools(STRICT)
    if hint:
        # 锁定到单个工具，用户在确认卡手动切换板块后按新板块重解析
        tools = [t for t in tools if t["function"]["name"] == f"record_{hint}"]

    system = SYSTEM_PROMPT.format(today=datetime.now().strftime("%Y-%m-%d"))
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": req.text},
    ]

    try:
        first = await _chat(messages, tools)
        calls = first.get("tool_calls") or []
        if not calls:
            raise RuntimeError("模型没有发起工具调用")
        call = calls[0]
        fn_name = call.get("function", {}).get("name", "")
        if not fn_name.startswith("record_"):
            raise RuntimeError(f"未知工具 {fn_name}")
        kind = fn_name[len("record_"):]
        if kind not in FIELD_DEFS:
            raise RuntimeError(f"未知板块 {kind}")
        try:
            args = json.loads(call.get("function", {}).get("arguments") or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError("工具参数不是合法 JSON") from exc
        if not isinstance(args, dict):
            raise RuntimeError("工具参数不是对象")

        fields, warnings, conf = sanitize(kind, args)

        # 第二轮：把工具执行结果回传，完成 Function Calling 闭环，拿到一句话说明
        messages.append(first)
        messages.append({
            "role": "tool",
            "tool_call_id": call.get("id"),
            "content": json.dumps(fields or {"状态": "无可用字段"}, ensure_ascii=False),
        })
        try:
            second = await _chat(messages)
            note = str(second.get("content") or "").strip()[:120]
        except RuntimeError:
            note = str(args.get("_note") or "").strip()[:120]

        return ParseResponse(
            kind=kind,
            fields=fields,
            confidence=conf,
            note=note,
            warnings=warnings,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="模型请求超时") from exc
    except Exception as exc:
        # 兜底：任何未预期异常都返回结构化错误，前端可据此回退规则引擎，避免裸 500
        raise HTTPException(status_code=502, detail=f"解析异常：{type(exc).__name__}: {str(exc)[:180]}") from exc


@app.post("/api/rag")
async def rag_placeholder() -> dict[str, Any]:
    """阶段 3 的知识库问答入口。当前明确返回未实现，不假装可用。"""
    raise HTTPException(status_code=501, detail="RAG 能力将在阶段 3 实现；当前请先看 /api/parse")

# 平台部署入口：python app.py 时直接启动，监听 PORT 并绑定 0.0.0.0
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "3000")))
