"""混合路由评测：规则引擎做守门（拒识无意义输入），LLM 只做字段抽取。

策略：
  - 规则判不出板块（kind=null）→ 直接用规则结果，不调用 LLM（省延迟、避免幻觉）。
  - 规则判出板块 → 调 LLM 抽取字段。

复用 eval_direct.parse_one 与 eval_rule.js 导出的 rule_results.json，保证口径一致。
用法：先跑 node eval_rule.js，再跑 python eval_hybrid.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from eval_direct import parse_one, eq

HERE = Path(__file__).parent
cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
rules = {r["id"]: r for r in json.loads((HERE / "rule_results.json").read_text(encoding="utf-8"))}

kind_ok = field_ok = field_total = full_ok = fallback = llm_calls = 0
latencies: list[float] = []
by_group: dict[str, dict[str, int]] = {}
misses = []

for c in cases:
    rule = rules[c["id"]]
    t0 = time.perf_counter()
    if not rule["kind"]:
        d = {"kind": None, "fields": {}, "source": "rule_gate"}
    else:
        llm_calls += 1
        try:
            d = parse_one(c["text"])
        except Exception as exc:
            fallback += 1
            d = {"kind": rule["kind"], "fields": rule["fields"], "source": "fallback"}
            misses.append({"id": c["id"], "text": c["text"], "error": str(exc)[:120]})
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
                       "source": d.get("source")})

n = len(cases)
s = sorted(latencies)
print("===== 混合路由实测结果 =====")
print(f"样本数: {n} | 实际调用 LLM: {llm_calls} | 规则守门拦截: {n - llm_calls}")
print(f"板块分类准确率: {kind_ok / n * 100:.1f}% ({kind_ok}/{n})")
print(f"字段准确率: {field_ok / field_total * 100:.1f}% ({field_ok}/{field_total})")
print(f"整条完全正确率: {full_ok / n * 100:.1f}% ({full_ok}/{n})")
print(f"P50 延迟: {s[len(s) // 2]:.0f} ms | P95 延迟: {s[int(len(s) * 0.95) - 1]:.0f} ms")
print(f"服务异常/需回退: {fallback}")
print("分组:")
for g, v in by_group.items():
    print(f"  {g:<10} n={v['n']:>2}  分类={v['kind'] / v['n'] * 100:.0f}%  全对={v['full'] / v['n'] * 100:.0f}%")
if misses:
    print("\n失败样本:")
    for m in misses:
        print(f"  #{m['id']} {m.get('text')} 期望={m.get('want')} 实得={m.get('got')} source={m.get('source', 'llm')}")

out = {"strategy": "rule_gate_then_llm", "total": n, "llm_calls": llm_calls,
       "gated": n - llm_calls, "kind_ok": kind_ok, "field_ok": field_ok,
       "field_total": field_total, "full_ok": full_ok, "fallback": fallback,
       "p50_ms": s[len(s) // 2], "p95_ms": s[int(len(s) * 0.95) - 1],
       "by_group": by_group, "misses": misses}
(HERE / "eval_hybrid_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("明细已写入 eval_hybrid_result.json")
