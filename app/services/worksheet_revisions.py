"""固定表样草稿的受控修订：读取结构、格式修订、公式修订、试算差异与经审批落稿。

所有修订以当前草稿的修订号+内容哈希为基线；只生成新的未发布草稿，不直接发布。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from . import worksheet, workspaces
from .errors import ConflictError, NotFoundError, ServiceError

STYLE_KEYS = {"bold", "italic", "underline", "align", "valign", "fontSize", "color", "bg", "borderColor", "borders"}
FORMAT_OPS = {"set_style", "set_column_width", "add_merge", "remove_merge"}
FORMULA_OPS = {"set_variable", "delete_variable", "set_formula", "clear_formula"}
ADDRESS_RE = re.compile(r"^([A-Z]{1,2})([1-9][0-9]?)$")
MAX_OPERATIONS = 100
HASH_PREFIX = "sha256:"


def _bad(message: str, code: str = "TEMPLATE_REVISION_INVALID") -> ServiceError:
    return ServiceError(message, code=code, status=422)


def _now_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return HASH_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _col_index(label: str) -> int:
    value = 0
    for ch in label.upper(): value = value * 26 + ord(ch) - 64
    return value - 1


def _col_letter(index: int) -> str:
    value = index + 1
    result = ""
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _address(r: int, c: int) -> str:
    return f"{worksheet.cell_address(r, c).rstrip('0123456789')}{r + 1}"


def _coords(at: Any, draft: dict[str, Any]) -> tuple[int, int, str]:
    text = str(at or "").strip().upper()
    if ":" in text:
        try:
            r, c = (int(part) for part in text.split(":"))
            if 0 <= r < draft["rows"] and 0 <= c < draft["cols"]: return r, c, _address(r, c)
        except Exception:
            pass
        raise _bad(f"单元格地址不合法：{at}。请使用 A1 形式的地址。", "TEMPLATE_REVISION_ADDRESS_INVALID")
    m = ADDRESS_RE.match(text)
    if not m: raise _bad(f"单元格地址不合法：{at}。请使用 A1 形式的地址。", "TEMPLATE_REVISION_ADDRESS_INVALID")
    r, c = int(m.group(2)) - 1, _col_index(m.group(1))
    if not (0 <= r < draft["rows"] and 0 <= c < draft["cols"]): raise _bad(f"单元格 {at} 超出当前草稿的 {draft['rows']} 行 × {draft['cols']} 列范围。", "TEMPLATE_REVISION_OUT_OF_RANGE")
    return r, c, _address(r, c)


def _key(r: int, c: int) -> str:
    return f"{r}:{c}"


def _context(code: Any, user: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    code = str(code or "").strip()
    if not code: raise _bad("templateCode 不能为空。", "TEMPLATE_REVISION_CODE_REQUIRED")
    try:
        detail = worksheet.get_template_detail(code)
    except NotFoundError as exc:
        raise NotFoundError(f"固定表样不存在：{code}", "TEMPLATE_NOT_FOUND") from exc
    try:
        workspaces.get_workspace(int(detail["workspaceId"]), user)
    except ServiceError:
        raise
    public_defs = worksheet.get_public_defs(workspace_id=detail.get("workspaceId"))
    return detail, public_defs, {"code": detail["template"]["code"], "name": detail["template"]["name"], "description": detail["template"].get("description") or "", "workspaceId": detail["workspaceId"], "draftRevision": detail["draftRevision"], "publishedVersion": detail.get("publishedVersion")}


def draft_hash(draft: dict[str, Any]) -> str:
    return _now_hash(draft)


def read_fixed_template_draft(args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """MCP 只读草稿：坐标人性化为 A1；同时返回修订号+哈希作为后续修订基线。"""
    detail, _, meta = _context(args.get("templateCode") or args.get("code"), user)
    draft = detail["draft"]
    raw_cells = draft.get("cells") or {}
    cells: dict[str, dict[str, Any]] = {}
    for key, cell in raw_cells.items():
        try: r, c = (int(x) for x in str(key).split(":"))
        except Exception: continue
        cells[_address(r, c)] = copy.deepcopy(cell)
    return {"template": meta, "draftHash": draft_hash(draft), "grid": {"rows": draft["rows"], "cols": draft["cols"], "colWidths": draft["colWidths"]}, "merges": draft["merges"], "variables": draft["variables"], "datasetQueries": draft.get("datasetQueries", []), "cells": cells, "limits": {"operations": MAX_OPERATIONS, "styleKeys": sorted(STYLE_KEYS)}, "note": "draftRevision 与 draftHash 必须原样作为修订基线；读取不会创建或修改任何内容。"}


def _operations(args: dict[str, Any], allowed: set[str], label: str) -> list[dict[str, Any]]:
    raw = args.get("operations")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_OPERATIONS:
        raise _bad(f"{label}修订 operations 需要 1–{MAX_OPERATIONS} 项。", "TEMPLATE_REVISION_OPERATIONS_INVALID")
    result = []
    for index, op in enumerate(raw, start=1):
        if not isinstance(op, dict) or op.get("op") not in allowed:
            raise _bad(f"第 {index} 项不支持的{label}修订操作；可用：{'、'.join(sorted(allowed))}。", "TEMPLATE_REVISION_OPERATION_UNSUPPORTED")
        result.append(copy.deepcopy(op))
    return result


def _unknown(op: dict[str, Any], allowed: set[str], label: str) -> None:
    extra = set(op) - allowed
    if extra: raise _bad(f"{label}包含未知字段：{'、'.join(sorted(extra))}。请按正式字段提交，避免拼写后静默忽略。", "TEMPLATE_REVISION_FIELD_UNKNOWN")


def _hidden_cells(draft: dict[str, Any]) -> set[tuple[int, int]]:
    hidden: set[tuple[int, int]] = set()
    for merge in draft.get("merges") or []:
        for r in range(int(merge["r1"]), int(merge["r2"]) + 1):
            for c in range(int(merge["c1"]), int(merge["c2"]) + 1):
                if (r, c) != (int(merge["r1"]), int(merge["c1"])): hidden.add((r, c))
    return hidden


def _style_diff(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    changes = []
    for key in sorted(set(old.get("cells", {})) | set(new.get("cells", {}))):
        try: r, c = (int(x) for x in key.split(":"))
        except Exception: continue
        before = (old.get("cells", {}).get(key) or {}).get("style") or {}
        after = (new.get("cells", {}).get(key) or {}).get("style") or {}
        if before != after:
            changes.append({"at": _address(r, c), "before": copy.deepcopy(before), "after": copy.deepcopy(after)})
    return changes


def _format_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    widths = []
    for index, (before, after) in enumerate(zip(old.get("colWidths", []), new.get("colWidths", []))):
        if before != after: widths.append({"column": _col_letter(index), "index": index, "before": before, "after": after})
    before_m = {json.dumps(x, sort_keys=True): x for x in old.get("merges", [])}
    after_m = {json.dumps(x, sort_keys=True): x for x in new.get("merges", [])}
    return {"styles": _style_diff(old, new), "columnWidths": widths, "merges": {"added": [after_m[k] for k in sorted(set(after_m) - set(before_m))], "removed": [before_m[k] for k in sorted(set(before_m) - set(after_m))]}, "valuesAffected": False}


def _apply_format(current: dict[str, Any], raw_ops: list[dict[str, Any]]) -> dict[str, Any]:
    draft = copy.deepcopy(current["draft"])
    cells = draft.setdefault("cells", {})
    for index, op in enumerate(raw_ops, start=1):
        name = op["op"]
        if name == "set_style":
            _unknown(op, {"op", "at", "style"}, "格式修订 set_style ")
            r, c, at = _coords(op.get("at"), draft); key = _key(r, c); style = op.get("style")
            if (r, c) in _hidden_cells(draft): raise _bad(f"{at} 被合并区域覆盖，不能直接设置从属格样式；请修改合并区域的主格。", "TEMPLATE_REVISION_HIDDEN_CELL")
            if style is not None and not isinstance(style, dict): raise _bad(f"{at} 的 style 必须是对象或 null。")
            style = copy.deepcopy(style or {})
            extra = set(style) - STYLE_KEYS
            if extra: raise _bad(f"{at} 的 style 含未知字段：{'、'.join(sorted(extra))}。允许字段见正式文档：{'、'.join(sorted(STYLE_KEYS))}。", "TEMPLATE_REVISION_STYLE_UNKNOWN")
            if key in cells:
                target = cells[key]
                if style: target["style"] = style
                else: target.pop("style", None)
                if target.get("kind") == "static" and not str(target.get("value") or "") and not target.get("style"): cells.pop(key, None)
            elif style:
                cells[key] = {"kind": "static", "value": "", "style": style}
        elif name == "set_column_width":
            _unknown(op, {"op", "column", "width"}, "格式修订 set_column_width ")
            col = str(op.get("column") or "").strip().upper()
            if not re.match(r"^[A-Z]{1,2}$", col): raise _bad("column 应为列字母，例如 A、B、AA。")
            c = _col_index(col)
            if not 0 <= c < draft["cols"]: raise _bad(f"列 {col} 超出草稿列范围。")
            width = op.get("width")
            if isinstance(width, bool): raise _bad("width 应为 60–320 的整数像素。")
            try: width = int(width)
            except Exception as exc: raise _bad("width 应为 60–320 的整数像素。") from exc
            if not 60 <= width <= 320: raise _bad("width 应为 60–320 的整数像素。")
            draft["colWidths"][c] = width
        elif name == "add_merge":
            _unknown(op, {"op", "range"}, "格式修订 add_merge ")
            raw = op.get("range")
            if not isinstance(raw, dict) or set(raw) != {"r1", "c1", "r2", "c2"}: raise _bad("add_merge.range 必须是仅含 r1,c1,r2,c2 的对象（0基、含端点）。")
            try: rng = {k: int(raw[k]) for k in ("r1", "c1", "r2", "c2")}
            except Exception as exc: raise _bad("合并区域坐标必须是整数。") from exc
            if not (0 <= rng["r1"] <= rng["r2"] < draft["rows"] and 0 <= rng["c1"] <= rng["c2"] < draft["cols"] and (rng["r1"], rng["c1"]) != (rng["r2"], rng["c2"])): raise _bad("合并区域越界、单格或坐标顺序不正确。")
            blocked = []
            for r in range(rng["r1"], rng["r2"] + 1):
                for c in range(rng["c1"], rng["c2"] + 1):
                    if (r, c) != (rng["r1"], rng["c1"]) and _key(r, c) in cells: blocked.append(_address(r, c))
            if blocked: raise _bad(f"不能合并：从属格 {', '.join(blocked[:8])} 有内容或样式，合并会隐藏它们。请先由人处理这些内容；本工具不静默删除。", "TEMPLATE_REVISION_MERGE_HIDES_CONTENT")
            draft.setdefault("merges", []).append(rng)
        elif name == "remove_merge":
            _unknown(op, {"op", "range"}, "格式修订 remove_merge ")
            raw = op.get("range")
            if not isinstance(raw, dict) or set(raw) != {"r1", "c1", "r2", "c2"}: raise _bad("remove_merge.range 必须是仅含 r1,c1,r2,c2 的合并区域对象。")
            try: target = {k: int(raw[k]) for k in ("r1", "c1", "r2", "c2")}
            except Exception as exc: raise _bad("移除合并区域的坐标必须是整数。") from exc
            matches = [m for m in draft.get("merges", []) if all(int(m.get(k)) == target[k] for k in target)]
            if not matches: raise _bad("要移除的合并区域不存在，请先读取草稿结构。", "TEMPLATE_REVISION_MERGE_NOT_FOUND")
            draft["merges"] = [m for m in draft.get("merges", []) if m not in matches]
    return draft


def _variable_diff(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    a = {v["code"]: v for v in old}; b = {v["code"]: v for v in new}; result = []
    for code in sorted(set(a) | set(b)):
        if a.get(code) != b.get(code): result.append({"code": code, "action": "added" if code not in a else "removed" if code not in b else "modified", "before": a.get(code), "after": b.get(code)})
    return result


def _value_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    before = old.get("values", {}); after = new.get("values", {}); changes = []
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        braw = None if b is None else b.get("raw"); araw = None if a is None else a.get("raw")
        btext = None if b is None else b.get("text"); atext = None if a is None else a.get("text")
        if b is None and a is None: continue
        if b is not None and a is not None and braw == araw and btext == atext: continue
        if b is None and a is not None and not str(araw or "") and not str(atext or ""): continue
        if a is None and b is not None and not str(braw or "") and not str(btext or ""): continue
        try: r, c = (int(x) for x in key.split(":")); at = _address(r, c)
        except Exception: at = key
        delta = None
        try:
            if braw is not None and araw is not None and str(braw).strip() != "" and str(araw).strip() != "":
                delta = str((Decimal(str(araw)) - Decimal(str(braw))).normalize())
        except (InvalidOperation, ValueError): pass
        changes.append({"at": at, "status": "added" if b is None else "removed" if a is None else "changed", "before": None if b is None else {"text": btext, "raw": braw}, "after": None if a is None else {"text": atext, "raw": araw}, "delta": delta})
    return {"changedCount": len(changes), "checkedCells": len(set(before) | set(after)), "changes": changes[:200], "truncated": len(changes) > 200}


def _build(user: dict[str, Any], kind: str, args: dict[str, Any]) -> dict[str, Any]:
    if kind not in {"format", "formula"}: raise _bad("kind 只能是 format 或 formula。", "TEMPLATE_REVISION_KIND_INVALID")
    detail, public_defs, meta = _context(args.get("templateCode") or args.get("code"), user)
    current = detail["draft"]; current_hash = draft_hash(current)
    if args.get("baseRevision") is None: raise _bad("baseRevision 必填：请先调用 read_fixed_template_draft 读取当前草稿基线。", "TEMPLATE_REVISION_BASE_REQUIRED")
    try: base_revision = int(args["baseRevision"])
    except Exception as exc: raise _bad("baseRevision 必须是整数。") from exc
    if base_revision != int(meta["draftRevision"]): raise ConflictError(f"草稿已更新：读取的基线 r{base_revision}，当前 r{meta['draftRevision']}。请重新读取草稿后再修订。", "TEMPLATE_REVISION_BASE_CONFLICT")
    if args.get("baseHash") and str(args["baseHash"]) != current_hash: raise ConflictError("草稿内容哈希与基线不一致，请重新读取后再修订。", "TEMPLATE_REVISION_BASE_CONFLICT")
    if kind == "format":
        ops = _operations(args, FORMAT_OPS, "格式")
        applied_draft = _apply_format(detail, ops)
        candidate = worksheet.normalize_spec(applied_draft, public_defs, user=user)
        diff = _format_diff(current, candidate)
        if not diff["styles"] and not diff["columnWidths"] and not diff["merges"]["added"] and not diff["merges"]["removed"]:
            raise _bad("这些格式操作没有产生有效变化，请检查目标与值。", "TEMPLATE_REVISION_NO_CHANGES")
        preview = {"kind": "format", "templateCode": meta["code"], "templateName": meta["name"], "baseRevision": base_revision, "diff": diff}
        clean_ops = ops
    else:
        period = str(args.get("period") or "").strip()
        if not period: raise _bad("公式修订必须提供 period（YYYY-MM）用于试算差异。", "TEMPLATE_REVISION_PERIOD_REQUIRED")
        ops = _operations(args, FORMULA_OPS, "公式")
        # 写回的候选在独立副本中验证；任何一步失败都不会触碰真实草稿。
        scratch = {"draft": copy.deepcopy(current), "cols": current["cols"], "rows": current["rows"]}
        variables = scratch["draft"].setdefault("variables", []); cells = scratch["draft"].setdefault("cells", {})
        for index, op in enumerate(ops, start=1):
            name = op["op"]
            if name == "set_variable":
                _unknown(op, {"op", "code", "name", "description", "expression", "format"}, "公式修订 set_variable ")
                code = str(op.get("code") or "").strip(); idx = next((i for i, v in enumerate(variables) if v["code"] == code), None)
                existing = variables[idx] if idx is not None else {}
                label = str(op.get("name", existing.get("name") or "")).strip(); expression = str(op.get("expression", existing.get("expression") or "")).strip()
                if expression.startswith("="): expression = expression[1:].strip()
                description = str(op.get("description", existing.get("description") or "")).strip(); fmt = str(op.get("format", existing.get("format") or "number2")).strip()
                if not label or not expression: raise _bad(f"set_variable {code or '(空编码)'} 需要 name 和 expression。")
                item = {"code": code, "name": label, "description": description, "expression": expression, "format": fmt, "valueType": "number"}
                if idx is None: variables.append(item)
                else: variables[idx] = item
            elif name == "delete_variable":
                _unknown(op, {"op", "code"}, "公式修订 delete_variable ")
                code = str(op.get("code") or "").strip(); idx = next((i for i, v in enumerate(variables) if v["code"] == code), None)
                if idx is None: raise _bad(f"要删除的表内变量不存在：{code}", "TEMPLATE_REVISION_VARIABLE_NOT_FOUND")
                variables.pop(idx)
            elif name == "set_formula":
                _unknown(op, {"op", "at", "formula", "format"}, "公式修订 set_formula ")
                r, c, at = _coords(op.get("at"), scratch["draft"]); key = _key(r, c); old_cell = cells.get(key)
                if old_cell is not None and old_cell.get("kind") != "formula": raise _bad(f"{at} 当前不是公式格；为避免覆盖固定内容、手填输入或动态文字，只允许在空白格或已有公式格上提交公式修订。", "TEMPLATE_REVISION_TARGET_NOT_FORMULA")
                if (r, c) in _hidden_cells(scratch["draft"]): raise _bad(f"{at} 被合并区域覆盖，不能写入从属格公式。", "TEMPLATE_REVISION_HIDDEN_CELL")
                formula = str(op.get("formula") or "").strip()
                if not formula: raise _bad(f"set_formula {at} 缺少 formula。")
                fmt = str(op.get("format", (old_cell or {}).get("format") or "number2")).strip()
                item = {"kind": "formula", "formula": formula, "format": fmt}
                if old_cell and old_cell.get("style"): item["style"] = copy.deepcopy(old_cell["style"])
                cells[key] = item
            elif name == "clear_formula":
                _unknown(op, {"op", "at"}, "公式修订 clear_formula ")
                r, c, at = _coords(op.get("at"), scratch["draft"]); key = _key(r, c); old_cell = cells.get(key)
                if old_cell is None or old_cell.get("kind") != "formula": raise _bad(f"{at} 当前不是公式格，不能 clear_formula。", "TEMPLATE_REVISION_TARGET_NOT_FORMULA")
                style = copy.deepcopy(old_cell.get("style") or {})
                if style: cells[key] = {"kind": "static", "value": "", "style": style}
                else: cells.pop(key, None)
        candidate = worksheet.normalize_spec(scratch["draft"], public_defs, user=user)
        variable_diff = _variable_diff(current.get("variables", []), candidate.get("variables", []))
        if not variable_diff and candidate.get("cells") == current.get("cells"):
            raise _bad("这些公式操作没有产生有效变化，请检查变量表达式、目标格或格式。", "TEMPLATE_REVISION_NO_CHANGES")
        try:
            old_eval = worksheet.preview_template(meta["code"], current, period, user)
            new_eval = worksheet.preview_template(meta["code"], candidate, period, user)
        except ServiceError as exc:
            raise _bad(f"修订后试算失败，未生成提案：{exc.message}", exc.code) from exc
        value_diff = _value_diff(old_eval, new_eval)
        warning_before = list(old_eval.get("warnings") or []); warning_after = list(new_eval.get("warnings") or [])
        preview = {"kind": "formula", "templateCode": meta["code"], "templateName": meta["name"], "baseRevision": base_revision, "period": period, "diff": value_diff, "variableChanges": variable_diff, "warnings": {"before": warning_before, "after": warning_after}, "note": "差异是平台真实只读运行时对当前草稿与候选草稿的试算比较；提案/预览均不保存业务草稿。"}
        clean_ops = ops
    after_hash = draft_hash(candidate)
    payload = {"action": "revise_fixed_template_draft", "kind": kind, "templateCode": meta["code"], "templateName": meta["name"], "workspaceId": meta["workspaceId"], "baseRevision": base_revision, "baseDraftHash": current_hash, "proposedDraftHash": after_hash, "operations": clean_ops, "afterSpec": candidate, "preview": preview}
    return payload


def preview_revision(args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """只读试算/差异：不创建提案、不保存草稿。需要 propose 作用域，返回完整 diff。"""
    kind = str(args.get("kind") or "").strip().lower()
    payload = _build(user, kind, args)
    return {"previewOnly": True, "kind": kind, "templateCode": payload["templateCode"], "templateName": payload["templateName"], "baseRevision": payload["baseRevision"], "baseDraftHash": payload["baseDraftHash"], "proposedDraftHash": payload["proposedDraftHash"], "operations": payload["operations"], **payload["preview"]}


def build_revision_proposal(user: dict[str, Any], kind: str, args: dict[str, Any]) -> dict[str, Any]:
    return _build(user, kind, args)


def execute_revision(proposal: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin", "editor"}: raise ServiceError("当前账号不能执行草稿修订。", code="AI_FORBIDDEN", status=403)
    code = str(proposal.get("templateCode") or "")
    detail, _, meta = _context(code, user)
    current_hash = draft_hash(detail["draft"])
    if int(meta["draftRevision"]) != int(proposal.get("baseRevision") or -1) or current_hash != proposal.get("baseDraftHash"):
        raise ConflictError("提案提交后草稿已被其他操作修改。为避免覆盖，未执行本次修订；请重新读取最新草稿并重新提交。", "TEMPLATE_REVISION_STALE")
    after_spec = proposal.get("afterSpec")
    if not isinstance(after_spec, dict) or draft_hash(after_spec) != proposal.get("proposedDraftHash"):
        raise ConflictError("修订提案中的候选草稿哈希不匹配，未执行。", "TEMPLATE_REVISION_TAMPERED")
    actor = str(user.get("display_name") or user.get("username"))
    saved = worksheet.save_draft(code, after_spec, int(proposal["baseRevision"]), actor, user=user)
    return {"status": "draft_revised", "kind": proposal.get("kind"), "code": code, "name": meta["name"], "previousRevision": int(proposal["baseRevision"]), "draftRevision": saved["draftRevision"], "draftHash": draft_hash(saved["draft"]), "publishedVersion": saved.get("publishedVersion"), "editUrl": f"/templates/{code}", "note": f"已按人工确认的{('格式' if proposal.get('kind') == 'format' else '公式')}修订保存为新的未发布草稿修订 r{saved['draftRevision']}；原已发布版本保持不变，请在表样编辑器中核对后手动发布。"}
