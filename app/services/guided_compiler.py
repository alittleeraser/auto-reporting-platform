"""把 AI / 可视化向导的业务结构化取数配置编译成受控固定表样草稿；不执行任意公式文本或SQL。"""
from __future__ import annotations

import re
from typing import Any

from .errors import ServiceError
from . import manual_inputs, public_variables, worksheet, workspaces

CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,60}$")
ADDR_RE = re.compile(r"^[A-Z]{1,2}[1-9][0-9]?$")
NUMERIC = {"integer", "percent", "number2", "number4", "number6", "number8"}


def _bad(message: str, code: str = "GUIDED_CONFIG_INVALID") -> ServiceError:
    return ServiceError(message, code=code, status=422)


def _col_index(label: str) -> int:
    out = 0
    for ch in label: out = out * 26 + ord(ch) - 64
    return out - 1


def _coords(address: str) -> tuple[int, int]:
    if not isinstance(address, str) or not ADDR_RE.match(address.upper()):
        raise _bad(f"单元格地址不合法：{address}，请用大写列+行号如D5。")
    m = re.match(r"^([A-Z]+)(\d+)$", address.upper()); return int(m.group(2)) - 1, _col_index(m.group(1))


def _transform(expr: str, transform: str | None) -> str:
    if not transform or transform == "none": return expr
    if transform == "wan": return f"({expr}) / 10000"
    if transform == "yuan": return f"({expr}) * 10000"
    if transform == "abs": return f"ABS({expr})"
    raise _bad(f"不支持的数值处理：{transform}")


def _condition(expr: str, condition: Any) -> str:
    if not condition: return expr
    if not isinstance(condition, dict): raise _bad("条件判断应为对象。")
    op = str(condition.get("op") or "gt"); allowed = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "==", "ne": "!="}
    if op not in allowed: raise _bad("条件运算符只支持 gt/gte/lt/lte/eq/ne。")
    threshold = str(condition.get("threshold") if condition.get("threshold") is not None else "0").strip()
    true_val = str(condition.get("trueValue") if condition.get("trueValue") is not None else "").strip()
    false_val = str(condition.get("falseValue") if condition.get("falseValue") is not None else "0").strip()
    yes = f"({expr})" if str(condition.get("trueMode") or "value") == "value" else true_val
    for label, value in (("比较值", threshold), ("不成立时的返回值", false_val)):
        if not re.match(r"^-?\d+(?:\.\d+)?$", value): raise _bad(f"条件{label}必须是数字。")
    if str(condition.get("trueMode") or "value") != "value" and not re.match(r"^-?\d+(?:\.\d+)?$", true_val):
        raise _bad("条件成立时的固定值必须是数字。")
    return f"IF(({expr}) {allowed[op]} {threshold}, {yes}, {false_val})"


def _source_expression(source: Any, query_defs: list[dict[str, Any]], query_serial: list[int]) -> tuple[str, str]:
    if not isinstance(source, dict): raise _bad("每个取数项必须包含 source 对象。")
    kind = str(source.get("kind") or "").strip()
    s = lambda k: str(source.get(k) or "").strip()
    if kind == "bal":
        account, metric = s("account"), s("metric")
        if not re.match(r"^\d{3,20}$", account) or not re.match(r"^[A-Z_]+$", metric): raise _bad("BAL取数需要合法科目代码和指标代码。")
        book = s("book") or "M"
        if book.upper() != "M": raise _bad("仅支持 示范账套（NEW2021–NEW2026）的 BAL 取数。")
        expr = f"BAL('M', {account!r}, {metric!r}".replace("'", '"')
        if s("currency"): expr += f", currency={s('currency')!r}".replace("'", '"')
        return expr + ")", "number2"
    if kind == "pl":
        metric, scope = s("metric"), s("scope") or "本期"
        if not metric or scope not in {"本期", "本年累计", "上年同期", "项目开累"}: raise _bad("PL需要有效的损益指标和期间口径。")
        book = s("book") or "M"
        if book.upper() != "M": raise _bad("仅支持 示范账套（NEW2021–NEW2026）的 PL 取数。")
        expr = f"PL({metric!r}, {scope!r}".replace("'", '"')
        if s("currency"): expr += f", currency={s('currency')!r}".replace("'", '"')
        return expr + ")", "number2"
    if kind == "fund":
        if not s("metric") or s("scope") not in {"本期", "项目开累"}: raise _bad("FUND需要资金指标和本期/项目开累口径。")
        return f"FUND({s('metric')!r}, {s('scope')!r})".replace("'", '"'), "number2"
    if kind == "collect":
        if not s("metric") or s("scope") not in {"本期", "本年累计", "项目开累"}: raise _bad("COLLECT需要指标和有效期间口径。")
        return f"COLLECT({s('metric')!r}, {s('scope')!r})".replace("'", '"'), "number2"
    if kind == "manual":
        table,row,col=s("table"),s("row"),s("column")
        if not table or not row: raise _bad("MANUAL需要手工表编码和行编码。")
        if not col: raise _bad("MANUAL需要列编码；请先读取向导目录确认。")
        return f"MANUAL({table!r}, {row!r}, {col!r})".replace("'", '"'), "number2"
    if kind == "project_input":
        if not s("table") or not s("field"): raise _bad("项目输入需要输入表编码和字段编码。")
        return f"INPUT({s('table')!r}, {s('field')!r})".replace("'", '"'), "number2"
    if kind == "variable":
        code=s("code")
        if not re.match(r"^(?:pub|data|proc)_[a-z0-9_]+$", code): raise _bad("variable来源只接受公共/项目变量或内置指标编码。表内变量无需由AI新建。")
        return "{{" + code + "}}", "number2"
    if kind == "dataset_query":
        raw = source.get("query")
        if not isinstance(raw, dict): raise _bad("dataset_query需要 query 对象（数据集、指标、聚合、期间、条件）。")
        query_serial[0] += 1; code=f"dq_ai_{query_serial[0]:03d}"
        definition={**raw,"code":code}
        query_defs.append(definition)
        return f"DATASET(\"{code}\")", "number2"
    if kind == "constant":
        value=s("value")
        if not re.match(r"^-?\d+(?:\.\d+)?$", value): raise _bad("常量数值来源必须是数字。")
        return value, "number2"
    raise _bad("source.kind 只支持 bal/pl/fund/collect/manual/project_input/variable/dataset_query/constant。")


def compile_proposal(proposal: Any, user: dict[str, Any], period: str = "2026-11") -> dict[str, Any]:
    if not isinstance(proposal, dict): raise _bad("AI提案应为结构化对象。")
    tpl = proposal.get("template") if isinstance(proposal.get("template"), dict) else proposal
    code = str(tpl.get("code") or "").strip(); name = str(tpl.get("name") or "").strip(); desc = str(tpl.get("description") or "")
    workspace_id = tpl.get("workspaceId")
    if not CODE_RE.match(code) or not name or len(name) > 160: raise _bad("模板编码/名称不正确。")
    try: workspace_id=int(workspace_id)
    except Exception as exc: raise _bad("必须指定workspaceId。") from exc
    if user.get("role") != "admin":
        workspaces.ensure_access(user, workspace_id, write=True)
    rows=int(proposal.get("rows") or 12); cols=int(proposal.get("cols") or 8)
    if not (1 <= rows <= 100 and 1 <= cols <= 32): raise _bad("rows应为1–100，cols应为1–32。")
    spec={"schemaVersion":1,"rows":rows,"cols":cols,"colWidths":[int(x) for x in (proposal.get("colWidths") or [150]*cols)][:cols],"merges":[],"variables":[],"datasetQueries":[],"cells":{},"datasetQueryCandidates":[]}
    if len(spec["colWidths"]) != cols: raise _bad("colWidths数量必须等于cols。")
    queries:list[dict[str,Any]]=[]; serial=[0]; tokens:dict[str,str]={}
    values=proposal.get("values") or []
    if not isinstance(values,list) or not values or len(values)>40: raise _bad("values应为1–40个取数格。")
    for i,item in enumerate(values,start=1):
        if not isinstance(item,dict): raise _bad("values每项应为对象。")
        address=str(item.get("at") or "").upper(); r,c=_coords(address)
        if r>=rows or c>=cols or address in spec["cells"]: raise _bad(f"取数格地址 {address} 越界或重复。")
        label=str(item.get("label") or f"取数{i}").strip(); transform=item.get("transform"); condition=item.get("condition")
        raw,fmt=_source_expression(item.get("source"),queries,serial)
        expr=_condition(_transform(raw,transform),condition)
        helper=f"local_guide_{i:03d}"
        spec["variables"].append({"code":helper,"name":label[:60],"description":f"AI结构化取数配置生成 · {address}","expression":expr,"format":fmt,"valueType":"number"})
        spec["cells"][f"{r}:{c}"]={"kind":"formula","formula":"{{"+helper+"}}","format":fmt}; tokens[address]=helper
    for i,item in enumerate(proposal.get("calculations") or [],start=len(values)+1):
        if not isinstance(item,dict): raise _bad("calculations每项应为对象。")
        address=str(item.get("at") or "").upper(); r,c=_coords(address)
        if r>=rows or c>=cols or address in spec["cells"]: raise _bad(f"计算格地址 {address} 越界或重复。")
        left,right=str(item.get("left") or "").upper(),str(item.get("right") or "").upper()
        if left not in tokens or right not in tokens: raise _bad(f"计算格 {address} 的 left/right 必须引用前面已定义的取数格或计算格地址。")
        op=str(item.get("operation") or "subtract"); label=str(item.get("label") or f"计算{i}").strip()
        l=spec["variables"][int(tokens[left].rsplit("_",1)[1])-1]["code"] if tokens[left].startswith("local_guide_") else tokens[left]
        rr=spec["variables"][int(tokens[right].rsplit("_",1)[1])-1]["code"] if tokens[right].startswith("local_guide_") else tokens[right]
        # calculation tokens mapped to variable codes for references below
        lt="{{"+l+"}}"; rt="{{"+rr+"}}"
        if op=="add": expr=f"({lt}) + ({rt})"
        elif op=="subtract": expr=f"({lt}) - ({rt})"
        elif op=="multiply": expr=f"({lt}) * ({rt})"
        elif op=="divide": expr=f"DIVIDE({lt}, {rt})"
        else: raise _bad("calculation.operation 只支持 add/subtract/multiply/divide。")
        expr=_condition(_transform(expr,item.get("transform")),item.get("condition"))
        helper=f"local_guide_{i:03d}"
        spec["variables"].append({"code":helper,"name":label[:60],"description":f"AI可视化公式片段生成 · {address}","expression":expr,"format":"number2","valueType":"number"})
        spec["cells"][f"{r}:{c}"]={"kind":"formula","formula":"{{"+helper+"}}","format":"number2"}
        # Store code not token; earlier branch expects local_guide index; direct use code map below.
        tokens[address]=helper
    # Rebuild calculations robustly using token-to-code map rather than numeric index assumptions.
    # (The local_guide_N naming is sequential across values+calculations so index math above is valid.)
    for i,item in enumerate(proposal.get("labels") or []):
        if not isinstance(item,dict): raise _bad("labels每项应为对象。")
        address=str(item.get("at") or "").upper(); r,c=_coords(address)
        if r>=rows or c>=cols or address in spec["cells"]: raise _bad(f"文字格地址 {address} 越界或重复。")
        style=item.get("style") if isinstance(item.get("style"),dict) else {}
        allowed={k:v for k,v in style.items() if k in {"bold","italic","underline","align","valign","fontSize","color","bg","borderColor","borders"}}
        spec["cells"][f"{r}:{c}"]={"kind":"static","value":str(item.get("text") or "")[:500],**({"style":allowed} if allowed else {})}
    spec["datasetQueries"]=queries
    # 校验具名查询并固定版本；然后由原规范化/求值器检查所有函数、变量引用和公式，试算预览。
    from .dataset_queries import normalize_queries
    spec["datasetQueries"]=normalize_queries(queries, user=user)
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", str(period)): period="2026-11"
    public_defs=worksheet.get_public_defs(workspace_id=workspace_id)
    normalized=worksheet.normalize_spec(spec,public_defs,user=user)
    # Workspace-level manual/project inputs are only read through existing resolvers here; no writes.
    evaluated=worksheet._evaluate_spec(normalized,period,public_defs,{},workspace_id,user=user)
    preview={}
    for address in tokens:
        r,c=_coords(address); val=evaluated["values"].get(f"{r}:{c}") or {}
        var_name=next((v["name"] for v in spec["variables"] if v["code"]==tokens[address]),"取数/计算结果")
        preview[address]={"label":var_name,"formatted":val.get("text") or val.get("formatted") or "","raw":val.get("raw","")}
    return {"template":{"code":code,"name":name,"description":desc[:1000],"workspaceId":workspace_id},"period":period,"spec":normalized,"preview":preview,"warnings":evaluated.get("warnings",[]),"status":"awaiting_confirmation"}


def execute_proposal(proposal: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if user.get("role") not in {"admin","editor"}: raise ServiceError("当前账号不能执行该AI提案。",code="AI_FORBIDDEN",status=403)
    if isinstance(proposal, dict) and proposal.get("action") == "create_workspace":
        if user.get("role") != "admin":
            raise ServiceError("创建工作区仅平台管理员可确认；请让管理员确认，或由管理员手工创建。", code="WORKSPACE_CREATE_FORBIDDEN", status=403)
        ws_payload = proposal.get("workspace") or {}
        created = workspaces.create_workspace({"code": ws_payload.get("code"), "name": ws_payload.get("name"), "description": ws_payload.get("description") or ""}, user)
        return {"status": "workspace_created", "workspaceId": created["id"], "code": created["code"], "name": created["name"], "note": "工作区已创建；请继续在对话中回复“已创建工作区，请继续”，Agent 会重新读取目录并使用新的工作区ID继续。", "nextPrompt": "已创建工作区，请继续按刚才的结构化规划逐表生成提案。"}
    if isinstance(proposal, dict) and proposal.get("action") == "revise_fixed_template_draft":
        from . import worksheet_revisions
        return worksheet_revisions.execute_revision(proposal, user)
    tpl=proposal["template"]; spec=proposal["spec"]
    workspace_id=int(tpl["workspaceId"])
    if user.get("role") != "admin":
        workspaces.ensure_access(user, workspace_id, write=True)
    normalized=worksheet.normalize_spec(spec,worksheet.get_public_defs(workspace_id=workspace_id),user=user)
    detail=worksheet.create_template(code=tpl["code"],name=tpl["name"],description=tpl.get("description") or "",owner_name=str(user.get("display_name") or user.get("username")),spec=normalized,created_by=str(user.get("display_name") or user.get("username")),workspace_id=int(tpl["workspaceId"]))
    saved=worksheet.save_draft(tpl["code"],detail["draft"],detail["draftRevision"],str(user.get("display_name") or user.get("username")))
    return {"code":tpl["code"],"name":tpl["name"],"draftRevision":saved["draftRevision"],"publishedVersion":None,"editUrl":f"/templates/{tpl['code']}","status":"draft_created","note":"已按用户确认保存为草稿，尚未发布；请打开表样核对后手动发布。"}


def propose_workspace(args: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """只校验工作区创建提案，不写入；用户确认且管理员权限时才由execute_proposal创建。"""
    if user.get("role") != "admin":
        raise ServiceError("创建工作区提案仅平台管理员可使用；编辑用户可请管理员创建。", code="WORKSPACE_CREATE_FORBIDDEN", status=403)
    code = str(args.get("code") or "").strip().lower(); name = str(args.get("name") or "").strip(); desc = str(args.get("description") or "").strip(); reason = str(args.get("reason") or "").strip()
    if not re.match(r"^[a-z][a-z0-9_]{2,39}$", code): raise ServiceError("工作区编码需小写字母开头，只含小写字母/数字/下划线，长度3–40。", code="WORKSPACE_CODE_INVALID", status=422)
    if not name or len(name) > 120: raise ServiceError("工作区名称不能为空且不超过120字符。", code="WORKSPACE_NAME_INVALID", status=422)
    if len(desc) > 500: raise ServiceError("工作区说明不能超过500字符。", code="WORKSPACE_DESCRIPTION_TOO_LONG", status=422)
    for existing in workspaces.list_workspaces({"role": "admin", "username": user.get("username") or "admin"}):
        if existing.get("code") == code: raise ServiceError(f"工作区编码 {code} 已存在（ID {existing.get('id')}，名称“{existing.get('name')}”）；请直接使用现有工作区，不要重复创建。", code="WORKSPACE_CODE_EXISTS", status=409)
        if str(existing.get("name") or "").strip() == name: raise ServiceError(f"已存在同名工作区“{name}”（ID {existing.get('id')}，编码 {existing.get('code')}）；请直接使用现有工作区，不要重复创建。", code="WORKSPACE_NAME_EXISTS", status=409)
    proposal = {"action": "create_workspace", "workspace": {"code": code, "name": name, "description": desc}, "reason": reason[:500], "status": "awaiting_confirmation"}
    return {"status": "awaiting_confirmation", "message": "工作区创建提案已校验，尚未写入；必须由管理员在前端点击确认。", "proposal": proposal}
