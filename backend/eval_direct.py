"""直接实测 LLM 侧准确率（纯标准库，无需 fastapi / httpx）。

绕过本地服务，用 urllib 直连 OpenAI 兼容接口，与 eval_rule.js 共用 cases.json 和 core.py 白名单。
固定日期 2026-11-21，保证与规则基线可比。

用法：python eval_direct.py
结果写入 eval_llm_result.json。缺 Key 时直接退出，不产出数字。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from core import SYSTEM_PROMPT, build_tools, sanitize

HERE = Path(__file__).parent
TODAY = "2026-11-21"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    p = HERE / ".env"
    if not p.exists():
        return env
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


ENV = load_env()
API_KEY = ENV.get("LLM_API_KEY", "")
BASE_URL = ENV.get("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
MODEL = ENV.get("LLM_MODEL", "deepseek-chat")


def chat(messages: list[dict], tools: list[dict] | None = None) -> dict:
    payload: dict = {"model": MODEL, "messages": messages, "temperature": 0, "max_tokens": 500}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]


def parse_one(text: str) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(today=TODAY)},
        {"role": "user", "content": text},
    ]
    # 评测走单轮：工具参数已包含分类与全部字段，无需第二轮拿自然语言说明
    first = chat(messages, build_tools(False))
    calls = first.get("tool_calls") or []
    if not calls:
        raise RuntimeError("模型未发起工具调用")
    call = calls[0]
    name = call.get("function", {}).get("name", "")
    if not name.startswith("record_"):
        raise RuntimeError(f"未知工具 {name}")
    kind = name[len("record_"):]
    args = json.loads(call.get("function", {}).get("arguments") or "{}")
    fields, warnings, conf = sanitize(kind, args)
    return {"kind": kind, "fields": fields, "confidence": conf, "warnings": warnings,
            "note": str(args.get("_note") or "").strip()[:120]}


def eq(a, b) -> bool:
    if a == b:
        return True
    if a is None or b is None:
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 0.01
    return str(a).strip() == str(b).strip()


def main() -> int:
    if not API_KEY or API_KEY.startswith("sk-replace"):
        print("LLM_API_KEY 未配置，拒绝产出任何数字。", file=sys.stderr)
        return 2
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    print(f"模型: {MODEL} | 样本: {len(cases)} | 固定日期: {TODAY}")
    try:
        probe = chat([{"role": "user", "content": "ping"}])
        print("连通性: OK" if probe is not None else "连通性: 异常")
    except Exception as exc:
        print(f"连通性失败: {exc}", file=sys.stderr)
        return 2

    kind_ok = field_ok = field_total = full_ok = fallback = 0
    latencies: list[float] = []
    by_group: dict[str, dict[str, int]] = {}
    misses = []

    for i, c in enumerate(cases, 1):
        t0 = time.perf_counter()
        try:
            d = parse_one(c["text"])
        except (urllib.error.HTTPError, urllib.error.URLError, RuntimeError, ValueError, KeyError) as exc:
            fallback += 1
            misses.append({"id": c["id"], "text": c["text"], "error": str(exc)[:160]})
            print(f"[{i:02d}/{len(cases)}] 失败: {str(exc)[:60]}")
            continue
        latencies.append((time.perf_counter() - t0) * 1000)

        k_ok = d["kind"] == c["expected_kind"]
        kind_ok += int(k_ok)
        f_ok = 0
        for k, v in (c.get("expected_fields") or {}).items():
            field_total += 1
            if eq(d["fields"].get(k), v):
                f_ok += 1
                field_ok += 1
        ok = k_ok and f_ok == len(c.get("expected_fields") or {})
        full_ok += int(ok)
        g = by_group.setdefault(c["group"], {"n": 0, "kind": 0, "full": 0})
        g["n"] += 1
        g["kind"] += int(k_ok)
        g["full"] += int(ok)
        if not ok:
            misses.append({"id": c["id"], "text": c["text"], "want": c["expected_kind"],
                           "got": d["kind"], "wantF": c["expected_fields"], "gotF": d["fields"],
                           "confidence": d["confidence"], "note": d["note"]})
        print(f"[{i:02d}/{len(cases)}] {'OK ' if ok else 'MISS'} {c['text'][:28]}")

    n = len(cases)
    s = sorted(latencies)
    print("\n===== LLM 侧实测结果 =====")
    print(f"样本数: {n}")
    print(f"板块分类准确率: {kind_ok / n * 100:.1f}% ({kind_ok}/{n})")
    print(f"字段准确率: {field_ok / field_total * 100:.1f}% ({field_ok}/{field_total})")
    print(f"整条完全正确率: {full_ok / n * 100:.1f}% ({full_ok}/{n})")
    if s:
        print(f"P50 延迟: {s[len(s) // 2]:.0f} ms | P95 延迟: {s[int(len(s) * 0.95) - 1]:.0f} ms | 均值: {sum(s) / len(s):.0f} ms")
    print(f"服务异常/需回退: {fallback}")
    print("分组:")
    for g, v in by_group.items():
        print(f"  {g:<10} n={v['n']:>2}  分类={v['kind'] / v['n'] * 100:.0f}%  全对={v['full'] / v['n'] * 100:.0f}%")

    out = {"model": MODEL, "total": n, "kind_ok": kind_ok, "field_ok": field_ok,
           "field_total": field_total, "full_ok": full_ok, "fallback": fallback,
           "p50_ms": s[len(s) // 2] if s else None,
           "p95_ms": s[int(len(s) * 0.95) - 1] if s else None,
           "by_group": by_group, "misses": misses}
    (HERE / "eval_llm_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("明细已写入 eval_llm_result.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
