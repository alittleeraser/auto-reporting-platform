"""受控的数值公式：四则运算、括号、少量安全函数，以及只读的科目余额函数 BAL。

变量引用采用 ``{{code}}`` 标签，避免依赖单元格坐标；公式在服务端解析，
不执行任意 Python、宏或数据库语句。
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from typing import Any, Callable, Mapping


TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
MAX_EXPRESSION_LENGTH = 1200
MAX_AST_NODES = 180


class FormulaError(ValueError):
    def __init__(self, message: str, code: str = "FORMULA_INVALID"):
        super().__init__(message)
        self.message = message
        self.code = code


class _Parsed:
    def __init__(self, expression: str, tree: ast.Expression, mapping: dict[str, str]):
        self.expression = expression
        self.tree = tree
        self.mapping = mapping
        self.refs = set(mapping.keys())


@lru_cache(maxsize=2048)
def _parse(expression: str) -> _Parsed:
    if not isinstance(expression, str) or not expression.strip():
        raise FormulaError("请填写变量表达式，例如 {{data_target_total}} - {{data_actual_total}}。", "FORMULA_EMPTY")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise FormulaError(f"表达式不能超过 {MAX_EXPRESSION_LENGTH} 个字符。", "FORMULA_TOO_LONG")
    mapping: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        code = match.group(1)
        if code not in mapping:
            mapping[code] = f"__v{len(mapping)}__"
        return mapping[code]

    transformed = TOKEN_RE.sub(replace, expression)
    if "{{" in transformed or "}}" in transformed:
        raise FormulaError("变量标签格式不正确，请使用 {{变量编码}}。", "FORMULA_TOKEN_INVALID")
    try:
        tree = ast.parse(transformed, mode="eval")
    except SyntaxError as exc:
        raise FormulaError("表达式语法不正确，请检查运算符、括号和变量标签。", "FORMULA_SYNTAX") from exc
    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise FormulaError("表达式过于复杂，请拆分为多个表内变量。", "FORMULA_TOO_COMPLEX")
    _validate_tree(tree, mapping)
    return _Parsed(expression, tree, mapping)


def _validate_tree(node: ast.AST, mapping: dict[str, str]) -> None:
    if isinstance(node, ast.Expression):
        _validate_tree(node.body, mapping)
    elif isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            raise FormulaError("公式只支持加、减、乘、除运算。", "FORMULA_OPERATOR_UNSUPPORTED")
        _validate_tree(node.left, mapping)
        _validate_tree(node.right, mapping)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise FormulaError("公式只支持正负号运算。", "FORMULA_OPERATOR_UNSUPPORTED")
        _validate_tree(node.operand, mapping)
    elif isinstance(node, ast.Name):
        if node.id not in mapping.values():
            raise FormulaError(
                f"未加标签的名称：{node.id}。变量请使用 {{变量编码}} 标签插入，或使用 BAL(...) 引用科目余额。",
                "FORMULA_REFERENCE_REQUIRED",
            )
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, (str, int, float)):
            raise FormulaError("公式中只能使用数字或文字常量。", "FORMULA_CONSTANT_INVALID")
    elif isinstance(node, ast.Compare):
        if len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)):
            raise FormulaError("条件只支持 >、<、>=、<=、=、<> 比较。", "FORMULA_OPERATOR_UNSUPPORTED")
        _validate_tree(node.left, mapping)
        _validate_tree(node.comparators[0], mapping)
    elif isinstance(node, ast.Call):
        allowed_functions = {"safe_divide", "DIVIDE", "abs", "ABS", "min", "max", "MIN", "MAX", "ROUND", "IF", "BAL", "INPUT", "FUND", "PL", "COLLECT", "MANUAL", "DATASET"}
        if not isinstance(node.func, ast.Name) or node.func.id not in allowed_functions:
            raise FormulaError("公式只能使用 DIVIDE/safe_divide、abs/ABS、min/max/MIN/MAX、ROUND、IF、BAL、INPUT、FUND 和 PL 函数。", "FORMULA_FUNCTION_INVALID")
        if node.func.id == "BAL":
            _parse_balance_call(node)
            return
        if node.func.id == "INPUT":
            _parse_input_call(node)
            return
        if node.func.id == "FUND":
            _parse_fund_call(node)
            return
        if node.func.id == "PL":
            _parse_pl_call(node)
            return
        if node.func.id == "COLLECT":
            _parse_collect_call(node)
            return
        if node.func.id == "MANUAL":
            _parse_manual_call(node)
            return
        if node.func.id == "DATASET":
            _parse_dataset_call(node)
            return
        if node.keywords:
            raise FormulaError("公式函数不支持命名参数。", "FORMULA_FUNCTION_INVALID")
        if node.func.id in {"safe_divide", "DIVIDE"} and len(node.args) != 2:
            raise FormulaError("DIVIDE/safe_divide 需要两个参数。", "FORMULA_FUNCTION_INVALID")
        if node.func.id in {"abs", "ABS"} and len(node.args) != 1:
            raise FormulaError("abs/ABS 需要一个参数。", "FORMULA_FUNCTION_INVALID")
        if node.func.id in {"min", "max", "MIN", "MAX"} and not node.args:
            raise FormulaError(f"{node.func.id} 至少需要一个参数。", "FORMULA_FUNCTION_INVALID")
        if node.func.id == "ROUND" and len(node.args) != 2:
            raise FormulaError("ROUND 需要两个参数：ROUND(数值, 小数位数)。", "FORMULA_FUNCTION_INVALID")
        if node.func.id == "IF" and len(node.args) != 3:
            raise FormulaError("IF 需要三个参数：IF(条件, 满足时的值, 不满足时的值)。", "FORMULA_FUNCTION_INVALID")
        for argument in node.args:
            _validate_tree(argument, mapping)
    else:
        raise FormulaError("表达式包含不支持的写法；请使用变量标签、数字和四则运算。", "FORMULA_SYNTAX_UNSUPPORTED")


def _string_constant(node: ast.AST, message: str) -> str:
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        raise FormulaError(message, "BAL_ARGUMENT_INVALID")
    return node.value.strip()


def _parse_balance_call(node: ast.Call) -> tuple[str, str, str, dict[str, Any]]:
    if len(node.args) != 3:
        raise FormulaError(
            'BAL 需要三个位置参数：BAL("账套", "科目代码", "指标")。',
            "BAL_ARGUMENT_INVALID",
        )
    book = _string_constant(node.args[0], 'BAL 第一个参数应为账套字符串，例如 "M"。').upper()
    account = _string_constant(node.args[1], 'BAL 第二个参数应为科目代码字符串，例如 "1122"。')
    metric = _string_constant(node.args[2], 'BAL 第三个参数应为指标字符串，例如 "END_NET"。').upper()
    if not book or not account or not metric:
        raise FormulaError("BAL 的账套、科目代码和指标不能为空。", "BAL_ARGUMENT_INVALID")
    options: dict[str, Any] = {}
    allowed = {"start", "end", "exact", "currency", "aux", "month"}
    for keyword in node.keywords:
        if keyword.arg is None or keyword.arg not in allowed:
            raise FormulaError(
                "BAL 只支持 start、end、exact、currency、aux、month 这些命名参数。",
                "BAL_OPTION_INVALID",
            )
        value = keyword.value
        if keyword.arg in {"start", "end", "currency"}:
            options[keyword.arg] = _string_constant(value, f"BAL 的 {keyword.arg} 参数应为字符串。")
        elif keyword.arg == "exact":
            if not isinstance(value, ast.Constant) or not isinstance(value.value, bool):
                raise FormulaError("BAL 的 exact 参数应为 True 或 False。", "BAL_ARGUMENT_INVALID")
            options["exact"] = value.value
        elif keyword.arg == "month":
            if not isinstance(value, ast.Constant) or isinstance(value.value, bool) or not isinstance(value.value, int) or not 1 <= value.value <= 12:
                raise FormulaError("BAL 的 month 参数应为 1–12 的整数月份。", "BAL_ARGUMENT_INVALID")
            options["month"] = value.value
        elif keyword.arg == "aux":
            if not isinstance(value, ast.Dict) or not value.keys:
                raise FormulaError('BAL 的 aux 参数应为 {维度: 值}，例如 aux={"客商":"C001"}。', "BAL_ARGUMENT_INVALID")
            mapping: dict[str, str] = {}
            for key_node, value_node in zip(value.keys, value.values):
                key = _string_constant(key_node, "BAL 的 aux 维度名应为字符串。") if key_node is not None else ""
                item = _string_constant(value_node, "BAL 的 aux 筛选值应为字符串。")
                if not key or not item:
                    raise FormulaError("BAL 的 aux 参数不能有空维度或空值。", "BAL_ARGUMENT_INVALID")
                mapping[key] = item
            options["aux"] = mapping
    return book, account, metric, options


def _parse_input_call(node: ast.Call) -> tuple[str, str]:
    if node.keywords or len(node.args) != 2:
        raise FormulaError('INPUT 需要两个位置参数：INPUT("输入表编码", "字段编码")。', "INPUT_ARGUMENT_INVALID")
    table_code = _string_constant(node.args[0], 'INPUT 第一个参数应为项目输入表编码，例如 "receipt_metrics"。').lower()
    field_code = _string_constant(node.args[1], 'INPUT 第二个参数应为该输入表的字段编码，例如 "deduction_2"。').lower()
    if not table_code or not field_code:
        raise FormulaError("INPUT 的输入表编码和字段编码不能为空。", "INPUT_ARGUMENT_INVALID")
    return table_code, field_code


def _parse_fund_call(node: ast.Call) -> tuple[str, str]:
    if node.keywords or len(node.args) != 2:
        raise FormulaError('FUND 需要两个位置参数：FUND("资金指标", "本期"|"项目开累")。', "FUND_ARGUMENT_INVALID")
    metric = _string_constant(node.args[0], 'FUND 第一个参数应为人民币透视的指标行名称，例如 "进度款"。').strip()
    kind = _string_constant(node.args[1], 'FUND 第二个参数应为 "本期" 或 "项目开累"。').strip()
    if kind not in {"本期", "项目开累"}:
        raise FormulaError('FUND 第二个参数只能是 "本期" 或 "项目开累"。', "FUND_ARGUMENT_INVALID")
    if not metric:
        raise FormulaError("FUND 的指标名称不能为空。", "FUND_ARGUMENT_INVALID")
    return metric, kind


def _parse_pl_call(node: ast.Call) -> tuple[str, str, str, str | None]:
    if len(node.args) not in {2, 3} or any(keyword.arg != "currency" for keyword in node.keywords) or len(node.keywords) > 1:
        raise FormulaError('PL 需要两个位置参数：PL("指标", "本期"|"本年累计"|"上年同期"|"项目开累")；可选 currency="俄罗斯卢布"。旧写法 PL("M", "指标", "口径") 仅兼容 示范账套。', "PL_ARGUMENT_INVALID")
    if len(node.args) == 3:
        legacy_book = _string_constant(node.args[0], 'PL 旧写法的第一个参数只能是 "M"。').strip().upper()
        if legacy_book != "M":
            raise FormulaError("PL 仅支持 示范账套（NEW2021–NEW2026 会计分录），不再支持其他账套。", "PL_BOOK_INVALID")
        metric_node, scope_node = node.args[1], node.args[2]
    else:
        metric_node, scope_node = node.args[0], node.args[1]
    book = "M"
    metric = _string_constant(metric_node, 'PL 的指标参数应为损益指标名称，例如 "主营业务收入"。').strip()
    scope = _string_constant(scope_node, 'PL 的期间口径应为字符串。').strip()
    if not book or not metric or scope not in {"本期", "本年累计", "上年同期", "项目开累"}:
        raise FormulaError("PL 的账套/指标不能为空，期间口径只能是本期、本年累计、上年同期、项目开累。", "PL_ARGUMENT_INVALID")
    currency = None
    if node.keywords:
        currency = _string_constant(node.keywords[0].value, 'PL 的 currency 应为币种名称，例如 "俄罗斯卢布" 或 "卢布"。').strip()
        if not currency:
            raise FormulaError("PL 的 currency 不能为空；取本位币请省略该参数。", "PL_ARGUMENT_INVALID")
    return book, metric, scope, currency


def _parse_collect_call(node: ast.Call) -> tuple[str, str]:
    if node.keywords or len(node.args) != 2:
        raise FormulaError('COLLECT 需要两个位置参数：COLLECT("收业主款指标", "本期"|"本年累计"|"项目开累")。', "COLLECT_ARGUMENT_INVALID")
    metric = _string_constant(node.args[0], 'COLLECT 第一个参数应为收业主款指标名称。').strip()
    scope = _string_constant(node.args[1], 'COLLECT 第二个参数应为期间口径。').strip()
    if not metric or scope not in {"本期", "本年累计", "项目开累"}:
        raise FormulaError("COLLECT 的指标不能为空，期间口径只能是本期、本年累计、项目开累。", "COLLECT_ARGUMENT_INVALID")
    return metric, scope


def _parse_manual_call(node: ast.Call) -> tuple[str, str, str]:
    if node.keywords or len(node.args) not in {2, 3}:
        raise FormulaError('MANUAL 需要位置参数：MANUAL("手工录入表编码", "行编码", "列编码")，单数值列表可省略列编码。', "MANUAL_ARGUMENT_INVALID")
    table_code = _string_constant(node.args[0], 'MANUAL 第一个参数应为手工录入表编码。').strip().lower()
    row_code = _string_constant(node.args[1], 'MANUAL 第二个参数应为行编码。').strip()
    column_code = _string_constant(node.args[2], 'MANUAL 第三个参数应为数值列编码。').strip().lower() if len(node.args) == 3 else ""
    if not table_code or not row_code:
        raise FormulaError("MANUAL 的录入表编码和行编码不能为空。", "MANUAL_ARGUMENT_INVALID")
    return table_code, row_code, column_code


def _parse_dataset_call(node: ast.Call) -> str:
    if node.keywords or len(node.args) != 1:
        raise FormulaError('DATASET 只需要一个参数：DATASET("具名数据集查询编码")。请使用取数向导创建查询。', "DATASET_ARGUMENT_INVALID")
    code = _string_constant(node.args[0], "DATASET 参数应为当前表样内的具名查询编码。").strip()
    if not code:
        raise FormulaError("DATASET 查询编码不能为空。", "DATASET_ARGUMENT_INVALID")
    return code


def expression_references(expression: str) -> set[str]:
    return _parse(expression).refs


def validate_expression(expression: str, allowed_numeric: set[str]) -> set[str]:
    parsed = _parse(expression)
    unknown = sorted(ref for ref in parsed.refs if ref not in allowed_numeric)
    if unknown:
        raise FormulaError("表达式引用了不可用或非数值的变量：" + "、".join(unknown), "FORMULA_REFERENCE_UNAVAILABLE")
    return parsed.refs


def evaluate_expression(
    expression: str,
    values: Mapping[str, Any],
    allowed_numeric: set[str],
    balance_resolver: Callable[[str, str, str, dict[str, Any]], Any] | None = None,
    input_resolver: Callable[[str, str], Any] | None = None,
    funding_resolver: Callable[[str, str], Any] | None = None,
    profit_resolver: Callable[[str, str, str], Any] | None = None,
    collection_resolver: Callable[[str, str], Any] | None = None,
    manual_resolver: Callable[[str, str, str], Any] | None = None,
    dataset_resolver: Callable[[str], Any] | None = None,
) -> Any:
    parsed = _parse(expression)
    unknown = sorted(ref for ref in parsed.refs if ref not in allowed_numeric)
    if unknown:
        raise FormulaError("表达式引用了不可用或非数值的变量：" + "、".join(unknown), "FORMULA_REFERENCE_UNAVAILABLE")
    try:
        return _eval(parsed.tree.body, parsed.mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
    except FormulaError:
        raise
    except (DivisionByZero, ZeroDivisionError, InvalidOperation) as exc:
        raise FormulaError("计算时发生除以零或无效数值。", "FORMULA_EVALUATION") from exc
    except TypeError as exc:
        raise FormulaError("参与运算的值类型不一致：文字不能直接做四则运算，请检查 IF 分支。", "FORMULA_TYPE_MISMATCH") from exc


def _eval(
    node: ast.AST,
    mapping: dict[str, str],
    values: Mapping[str, Any],
    balance_resolver: Callable[[str, str, str, dict[str, Any]], Any] | None = None,
    input_resolver: Callable[[str, str], Any] | None = None,
    funding_resolver: Callable[[str, str], Any] | None = None,
    profit_resolver: Callable[[str, str, str], Any] | None = None,
    collection_resolver: Callable[[str, str], Any] | None = None,
    manual_resolver: Callable[[str, str, str], Any] | None = None,
    dataset_resolver: Callable[[str], Any] | None = None,
) -> Any:
    if isinstance(node, ast.Name):
        for code, internal in mapping.items():
            if internal == node.id:
                raw = values.get(code)
                if raw is None:
                    return None
                return raw if isinstance(raw, Decimal) else Decimal(str(raw))
        raise FormulaError("公式变量不存在。", "FORMULA_REFERENCE_INVALID")
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value
        return Decimal(str(node.value))
    if isinstance(node, ast.Compare):
        left = _eval(node.left, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        right = _eval(node.comparators[0], mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        if left is None or right is None:
            return None
        op = node.ops[0]
        if isinstance(op, ast.Gt): return left > right
        if isinstance(op, ast.GtE): return left >= right
        if isinstance(op, ast.Lt): return left < right
        if isinstance(op, ast.LtE): return left <= right
        if isinstance(op, ast.Eq): return left == right
        if isinstance(op, ast.NotEq): return left != right
        raise FormulaError("不支持的条件比较。", "FORMULA_OPERATOR_UNSUPPORTED")
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        if operand is None:
            return None
        return operand if isinstance(node.op, ast.UAdd) else -operand
    if isinstance(node, ast.BinOp):
        left = _eval(node.left, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        right = _eval(node.right, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0:
                raise FormulaError("除数不能为 0，请检查分母或改用 safe_divide。", "FORMULA_DIVIDE_BY_ZERO")
            return left / right
        raise FormulaError("不支持的运算。", "FORMULA_OPERATOR_UNSUPPORTED")
    if isinstance(node, ast.Call):
        name = node.func.id  # type: ignore[union-attr]
        if name == "BAL":
            if balance_resolver is None:
                raise FormulaError("当前计算上下文不支持科目余额函数 BAL。", "BAL_NOT_AVAILABLE")
            book, account, metric, options = _parse_balance_call(node)
            result = balance_resolver(book, account, metric, options)
            if result is None:
                return None
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "INPUT":
            if input_resolver is None:
                raise FormulaError("当前计算上下文不支持项目手填输入函数 INPUT。", "INPUT_NOT_AVAILABLE")
            table_code, field_code = _parse_input_call(node)
            result = input_resolver(table_code, field_code)
            if result is None:
                return None
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "FUND":
            if funding_resolver is None:
                raise FormulaError("当前计算上下文不支持资金情况模型函数 FUND。", "FUND_NOT_AVAILABLE")
            metric, kind = _parse_fund_call(node)
            result = funding_resolver(metric, kind)
            if result is None:
                return None
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "PL":
            if profit_resolver is None:
                raise FormulaError("当前计算上下文不支持损益模型函数 PL。", "PL_NOT_AVAILABLE")
            book, metric, scope, currency = _parse_pl_call(node)
            result = profit_resolver(book, metric, scope, currency) if currency else profit_resolver(book, metric, scope)
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "COLLECT":
            if collection_resolver is None:
                raise FormulaError("当前计算上下文不支持收业主款模型函数 COLLECT。", "COLLECT_NOT_AVAILABLE")
            metric, scope = _parse_collect_call(node)
            result = collection_resolver(metric, scope)
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "MANUAL":
            if manual_resolver is None:
                raise FormulaError("当前计算上下文不支持全局手工录入表函数 MANUAL。", "MANUAL_NOT_AVAILABLE")
            table_code, row_code, column_code = _parse_manual_call(node)
            result = manual_resolver(table_code, row_code, column_code)
            if result is None:
                return None
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "DATASET":
            if dataset_resolver is None:
                raise FormulaError("当前计算上下文不支持受控数据集汇总函数 DATASET；请只在归属固定表样的取数变量中使用。", "DATASET_NOT_AVAILABLE")
            query_code = _parse_dataset_call(node)
            result = dataset_resolver(query_code)
            if result is None:
                return None
            return result if isinstance(result, Decimal) else Decimal(str(result))
        if name == "IF":
            condition = _eval(node.args[0], mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
            if condition is None:
                return None
            if not isinstance(condition, (bool, Decimal)):
                raise FormulaError("IF 的条件必须是可比较的数值或真假值。", "FORMULA_TYPE_MISMATCH")
            chosen = node.args[1] if bool(condition) else node.args[2]
            return _eval(chosen, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver)
        args = [_eval(argument, mapping, values, balance_resolver, input_resolver, funding_resolver, profit_resolver, collection_resolver, manual_resolver, dataset_resolver) for argument in node.args]
        if name in {"safe_divide", "DIVIDE"}:
            a, b = args
            if a is None or b is None or b == 0:
                return None
            return a / b
        if name in {"abs", "ABS"}:
            return None if args[0] is None else abs(args[0])
        if name in {"min", "max", "MIN", "MAX"}:
            if any(argument is None for argument in args):
                return None
            return min(args) if name in {"min", "MIN"} else max(args)
        if name == "ROUND":
            if args[0] is None or args[1] is None:
                return None
            if not isinstance(args[0], Decimal) or not isinstance(args[1], Decimal):
                raise FormulaError("ROUND 的数值和小数位数必须是数字。", "FORMULA_TYPE_MISMATCH")
            places = int(args[1])
            if places < 0 or places > 10 or Decimal(places) != args[1]:
                raise FormulaError("ROUND 的小数位数必须是 0–10 的整数。", "FORMULA_ARGUMENT_INVALID")
            quantum = Decimal("1").scaleb(-places)
            return args[0].quantize(quantum, rounding=ROUND_HALF_UP)
    raise FormulaError("不支持的公式写法。", "FORMULA_SYNTAX_UNSUPPORTED")
