"""对外MCP公开契约：版本化能力清单、正式参考、JSON Schema与官方示例。

这些资源只依赖业务契约，不读取源码或数据库；任何有效MCP令牌均可通过 resources/list/read 发现。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CONTRACT_VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[2]
REFERENCE_PATH = ROOT / "docs" / "mcp-reference.md"
SCHEMA_DIR = ROOT / "docs" / "mcp" / "schemas"
EXAMPLE_DIR = ROOT / "docs" / "mcp" / "examples"

CAPABILITY = {
    "contractVersion": CONTRACT_VERSION,
    "protocols": ["2025-06-18", "2025-03-26", "2024-11-05"],
    "transport": "MCP Streamable HTTP; stateless JSON response",
    "auth": "Authorization: Bearer <personal access token>",
    "scopes": {
        "read": "目录、Skills、草稿结构",
        "propose": "只读试算与创建待审批提案；不能确认、不能直接改草稿",
        "write": "显式授权的直接数据写入工具；默认不授予，不包含固定表样格式/公式修订",
    },
    "guidedNewTemplate": {
        "tool": "propose_guided_fixed_template",
        "limit": "只创建待审批新建固定表样提案；不接受AI手写原生公式文本或SQL",
        "sourceKinds": ["bal", "pl", "fund", "collect", "manual", "project_input", "variable", "dataset_query", "constant"],
        "transforms": ["none", "wan", "yuan", "abs"],
        "condition": {"operators": ["gt", "gte", "lt", "lte", "eq", "ne"], "trueModes": ["value", "fixed"], "thresholdAndFixedValues": "numeric strings, no code execution"},
        "calculations": {"operations": ["add", "subtract", "multiply", "divide"], "references": "left/right must be previously defined value/calculation cell addresses", "divide": "safe DIVIDE"},
        "datasetQuery": {"aggregations": ["sum", "avg", "min", "max", "count"], "periodModes": ["currentPeriod", "yearToDate", "upToPeriod", "all"], "filterOps": ["eq", "ne", "gt", "gte", "lt", "lte", "contains"], "maxFilters": 8},
        "limits": {"rows": [1, 100], "cols": [1, 32], "values": [1, 40], "datasetQueries": 30, "colWidth": [60, 320], "numericLiteral": "^-?\\d+(?:\\.\\d+)?$"},
        "labelStyle": "仅静态labels支持style，白名单与下方style.fields一致；数值/计算格由编译器的展示格式决定",
    },
    "style": {
        "semantics": "单元格style对象；set_style整体替换，null或{}清除。未知字段被拒绝，不静默忽略。",
        "fields": {
            "bold": {"type": "boolean", "notes": "只有true会保存"},
            "italic": {"type": "boolean", "notes": "只有true会保存"},
            "underline": {"type": "boolean", "notes": "只有true会保存"},
            "align": {"type": "string", "enum": ["left", "center", "right"]},
            "valign": {"type": "string", "enum": ["top", "middle", "bottom"]},
            "fontSize": {"type": "integer", "minimum": 9, "maximum": 32},
            "color": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "notes": "文字颜色，规范化为小写"},
            "bg": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "notes": "背景色；字段名是bg，不是background"},
            "borderColor": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            "borders": {"type": "object", "additionalProperties": False, "properties": {side: {"type": "string", "enum": ["none", "thin", "medium", "thick", "dashed", "dotted", "double"]} for side in ["top", "right", "bottom", "left"]}},
        },
        "unsupported": ["fontFamily", "wrapText", "rowHeight", "richTextRuns", "conditionalFormatting", "images", "background（正确字段是bg）"],
    },
    "formula": {
        "nameFormat": {"field": "variables[].expression", "variableReference": "{{local_xxx}} / {{pub_xxx}} / {{data_xxx}} / {{proc_xxx}}", "maxLength": 1200, "maxAstNodes": 180, "operators": ["+", "-", "*", "/", ">", ">=", "<", "<=", "==", "!="], "unary": ["+", "-"]},
        "namedFunctions": [
            {"name": "DIVIDE / safe_divide", "args": [2, 2], "notes": "安全除法，零分母返回空值"},
            {"name": "abs / ABS", "args": [1, 1]},
            {"name": "min / MIN / max / MAX", "args": [1, None]},
            {"name": "ROUND", "args": [2, 2], "notes": "ROUND(数值, 小数位数)"},
            {"name": "IF", "args": [3, 3], "notes": "IF(条件, 满足时值, 不满足时值)"},
            {"name": "BAL", "args": [3, 3], "keywords": ["currency", "start", "end", "exact", "aux", "month"], "notes": "BAL(账套, 科目代码, 指标, 可选命名参数)"},
            {"name": "PL", "args": [3, 3], "keywords": ["currency"], "notes": "账套, 损益指标, 本期|本年累计|上年同期|项目开累, 可选原币"},
            {"name": "FUND", "args": [2, 2], "notes": "资金指标, 本期|项目开累"},
            {"name": "COLLECT", "args": [2, 2], "notes": "收业主款指标, 本期|本年累计|项目开累"},
            {"name": "MANUAL", "args": [2, 3], "notes": "全局普通手工表编码, 行编码, 可选列编码；内置资金模型请用FUND"},
            {"name": "INPUT", "args": [2, 2], "notes": "项目输入表编码, 字段编码；仅所属工作区"},
            {"name": "DATASET", "args": [1, 1], "notes": "当前草稿已有具名查询编码 dq_xxx；本修订工具不能新增查询"},
        ],
        "cellFormula": {"field": "cells[at].formula", "leadingEquals": "optional", "maxLength": 600, "maxAstNodes": 160, "supports": ["A1引用", "$A$1", "A1:B2区域", "SUM(单元格或区域,...)", "BAL(...)", "+ - * /", "括号/一元正负", "{{local_xxx}}/{{pub_xxx}}/{{data_xxx}}/{{proc_xxx}}命名变量引用（可省略花括号由规范化处理）"], "notSupported": ["IF/DIVIDE直接写在坐标公式中（请放入命名变量）", "%", "^", "跨表!引用", "外部链接[]", "文本拼接"], "notes": "公式格专用坐标语法；空值向上传播，SUM忽略空白但文本报错；检测循环引用"},
    },
    "revisionOperations": {"format": ["set_style", "set_column_width", "add_merge", "remove_merge"], "formula": ["set_variable", "delete_variable", "set_formula", "clear_formula"], "maxOperations": 100, "baseConcurrency": "baseRevision+草稿内容哈希；提交后草稿被改动则确认拒绝覆盖"},
    "limits": {"rows": [1, 100], "cols": [1, 32], "variables": 120, "merges": 100, "cells": 600, "columnWidth": [60, 320], "proposalTtlHours": 24, "requestBytes": 1048576, "ratePerTokenPerMinute": 120},
    "numericFormats": {"localVariableAndFormula": ["wan", "percent", "integer", "number2"], "cellFormulaAlsoAllows": "text", "inputAndTextTemplates": "见平台对应引擎；本修订工具不覆盖input/textTemplate内容"},
    "errorCodes": ["MCP_SCOPE_REQUIRED", "MCP_TOKEN_INVALID", "MCP_TOOL_NOT_FOUND", "MCP_ARGS_INVALID", "TEMPLATE_NOT_FOUND", "TEMPLATE_REVISION_BASE_REQUIRED", "TEMPLATE_REVISION_BASE_CONFLICT", "TEMPLATE_REVISION_OPERATIONS_INVALID", "TEMPLATE_REVISION_OPERATION_UNSUPPORTED", "TEMPLATE_REVISION_FIELD_UNKNOWN", "TEMPLATE_REVISION_STYLE_UNKNOWN", "TEMPLATE_REVISION_NO_CHANGES", "TEMPLATE_REVISION_ADDRESS_INVALID", "TEMPLATE_REVISION_OUT_OF_RANGE", "TEMPLATE_REVISION_HIDDEN_CELL", "TEMPLATE_REVISION_MERGE_HIDES_CONTENT", "TEMPLATE_REVISION_MERGE_NOT_FOUND", "TEMPLATE_REVISION_TARGET_NOT_FORMULA", "TEMPLATE_REVISION_VARIABLE_NOT_FOUND", "TEMPLATE_REVISION_PERIOD_REQUIRED", "TEMPLATE_REVISION_STALE", "MCP_PROPOSAL_NOT_PENDING", "MCP_PROPOSAL_TAMPERED", "FORMULA_SYNTAX", "FORMULA_FUNCTION_INVALID", "FORMULA_REFERENCE_REQUIRED", "FORMULA_CYCLE", "CELL_FORMULA_INVALID", "CELL_FORMULA_TOO_LONG"],
}


@lru_cache(maxsize=1)
def _manifest() -> list[dict[str, str]]:
    items = [{"uri": "reference://mcp-reference", "name": "mcp-reference", "description": "正式MCP参考：协议、作用域、草稿结构、样式白名单、两层公式字段、审批并发与错误码", "mimeType": "text/markdown", "kind": "reference", "path": str(REFERENCE_PATH.relative_to(ROOT))}, {"uri": "reference://capabilities", "name": "capabilities", "description": "机器可读能力清单：版本、工具约束、允许字段、枚举、范围、函数签名与错误码", "mimeType": "application/json", "kind": "capability", "path": None}]
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        name = path.name.removesuffix(".schema.json")
        items.append({"uri": f"schema://{name}", "name": f"{name}-schema", "description": f"JSON Schema 2020-12：{name}", "mimeType": "application/schema+json", "kind": "json-schema", "path": str(path.relative_to(ROOT))})
    for path in sorted(EXAMPLE_DIR.glob("*.json")):
        try: doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception: doc = {}
        items.append({"uri": f"examples://{path.stem}", "name": path.stem, "description": str(doc.get("title") or f"官方示例：{path.stem}"), "mimeType": "application/json", "kind": "example", "path": str(path.relative_to(ROOT))})
    return items


def resources() -> list[dict[str, str]]:
    return [{k: v for k, v in item.items() if k not in {"path", "kind"}} for item in _manifest()]


def catalog() -> list[dict[str, str]]:
    """供网页/登录API展示的资源目录，保留 kind。"""
    return [{k: v for k, v in item.items() if k != "path"} for item in _manifest()]


def read_resource(uri: str) -> tuple[str, str]:
    if uri == "reference://capabilities":
        return "application/json", json.dumps({"contractVersion": CONTRACT_VERSION, **CAPABILITY}, ensure_ascii=False, indent=2)
    item = next((x for x in _manifest() if x["uri"] == uri), None)
    if item is None or not item.get("path"): raise KeyError(uri)
    path = (ROOT / item["path"]).resolve()
    allowed = [REFERENCE_PATH.resolve(), *(p.resolve() for p in SCHEMA_DIR.glob("*.schema.json")), *(p.resolve() for p in EXAMPLE_DIR.glob("*.json"))]
    if path not in allowed or not path.is_file(): raise KeyError(uri)
    return str(item["mimeType"]), path.read_text(encoding="utf-8")
