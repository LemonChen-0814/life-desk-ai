"""随手记智能解析的纯逻辑：字段定义、工具 schema、校验。

无第三方依赖，FastAPI 服务与离线评测脚本共用同一份白名单，避免两处漂移。
与前端 CHAT_KIND_ORDER / CHAT_FIELD_DEFS 严格对齐（当前启用 3 个板块）。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

FIELD_DEFS: dict[str, dict[str, dict[str, Any]]] = {
    "expense": {
        "日期": {"t": "date"},
        "项目": {"t": "text", "req": True},
        "分类": {"t": "select", "o": ["吃饭", "买东西", "交通", "居住", "娱乐", "医疗", "其他"]},
        "收支": {"t": "select", "o": ["支出", "收入"]},
        "金额": {"t": "number", "req": True},
        "备注": {"t": "text"},
    },
    "job": {
        "公司": {"t": "text", "req": True},
        "岗位": {"t": "text"},
        "投递日期": {"t": "date"},
        "状态": {"t": "select", "o": ["待投递", "已投递", "笔试中", "面试中", "已offer", "已结束"]},
        "关键日期": {"t": "date"},
        "下一步": {"t": "text"},
        "待办截止日": {"t": "date"},
        "待办完成": {"t": "bool"},
        "备注": {"t": "text"},
    },
    "workout": {
        "日期": {"t": "date"},
        "类别": {"t": "select", "o": ["运动", "喝水"]},
        "项目": {"t": "select", "o": ["跑步", "力量训练", "骑行", "游泳", "瑜伽", "球类", "步行", "其他"]},
        "时长分钟": {"t": "number"},
        "杯数": {"t": "number"},
        "强度": {"t": "select", "o": ["轻松", "适中", "高强度"]},
        "完成": {"t": "bool"},
        "备注": {"t": "text"},
    },
}

KIND_LABEL = {"expense": "开支", "job": "求职", "workout": "健康"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SYSTEM_PROMPT = """你是「我的生活台」的记录理解器。用户会用一句口语描述要记的事，你要调用最合适的工具把信息填进字段。

规则：
1. 只从原话抽取，不要编造用户没说的信息；不确定的字段留空字符串 ""，布尔值不确定时填 false。
2. 日期统一 YYYY-MM-DD。用户说「今天」用 {today}；「明天」「下周一」按日历推算；只说月日则补今年。
3. 金额只填数字，不要带 ¥ 或「元」。时长只填数字（分钟）。
4. 求职记录里的「关键日期」是事件日期（面试/笔试日），只记录、不代表待办；只有用户明确说了「截止」「要跟进」才填「待办截止日」。
5. _confidence 表示你对这次归类和字段抽取的把握，0 到 1 之间；有一处以上拿不准就降到 0.7 以下。
6. _note 用一句中文说明你抓到了什么、哪里不确定。不要输出工具调用以外的内容。

今天是 {today}。"""


def _schema_for(spec: dict[str, Any]) -> dict[str, Any]:
    t = spec["t"]
    if t == "date":
        return {"type": "string", "description": "YYYY-MM-DD"}
    if t == "number":
        return {"type": "number"}
    if t == "bool":
        return {"type": "boolean"}
    if t == "select":
        return {"type": "string", "enum": spec["o"]}
    return {"type": "string"}


def build_tools(strict: bool = False) -> list[dict[str, Any]]:
    tools = []
    for kind, fields in FIELD_DEFS.items():
        props: dict[str, Any] = {}
        required: list[str] = []
        for name, spec in fields.items():
            props[name] = _schema_for(spec)
            if spec.get("req") or strict:
                required.append(name)
        props["_confidence"] = {"type": "number", "description": "0 到 1 的把握程度"}
        props["_note"] = {"type": "string", "description": "一句话说明"}
        required += ["_confidence", "_note"]
        tools.append({
            "type": "function",
            "function": {
                "name": f"record_{kind}",
                "description": f"把用户这句话记入「{KIND_LABEL[kind]}」板块。属于哪个板块就把信息填进对应的工具。",
                **({"strict": True} if strict else {}),
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        })
    return tools


def sanitize(kind: str, raw: dict[str, Any]) -> tuple[dict[str, Any], list[str], float]:
    """字段白名单 + 类型/枚举校验。返回 (干净字段, 告警, 模型自评分)。"""
    warnings: list[str] = []
    clean: dict[str, Any] = {}
    conf = raw.get("_confidence")
    try:
        conf = float(conf) if conf is not None else 0.8
    except (TypeError, ValueError):
        conf = 0.8
    conf = max(0.0, min(1.0, conf))

    for name, spec in FIELD_DEFS[kind].items():
        val = raw.get(name)
        if val is None or val == "" or val is False:
            if spec.get("req"):
                warnings.append(f"{name} 缺失")
            continue
        t = spec["t"]
        if t == "date":
            s = str(val).strip()
            if DATE_RE.match(s):
                try:
                    datetime.strptime(s, "%Y-%m-%d")
                    clean[name] = s
                except ValueError:
                    warnings.append(f"{name} 日期无效")
            else:
                warnings.append(f"{name} 日期格式不对")
        elif t == "number":
            try:
                n = float(val)
                if n < 0 or n > 1_000_000:
                    warnings.append(f"{name} 数值越界")
                elif name == "金额":
                    clean[name] = round(n, 2)
                else:
                    clean[name] = int(round(n))
            except (TypeError, ValueError):
                warnings.append(f"{name} 不是数字")
        elif t == "bool":
            if isinstance(val, bool):
                clean[name] = val
            elif str(val).lower() in ("yes", "true", "1"):
                clean[name] = True
            elif str(val).lower() in ("no", "false", "0"):
                clean[name] = False
            else:
                warnings.append(f"{name} 不是布尔值")
        elif t == "select":
            s = str(val).strip()
            if s in spec["o"]:
                clean[name] = s
            else:
                warnings.append(f"{name} 不在候选值内")
        else:
            s = str(val).strip()
            if len(s) > 200:
                s = s[:200]
                warnings.append(f"{name} 过长已截断")
            clean[name] = s

    conf = round(max(0.1, conf - 0.08 * len(warnings)), 2)
    return clean, warnings, conf
