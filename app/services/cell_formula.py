"""最基础的单元格坐标公式。

只支持数字、A1 引用、四则运算、括号、正负号和 SUM(区域/单元格, ...)。
公式不执行任意 Python；A1 引用在表样内解析，不跨工作表。
"""

from __future__ import annotations

import re
import ast
from dataclasses import dataclass
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any, Callable


MAX_FORMULA_LENGTH = 600
MAX_AST_NODES = 160


class CellFormulaError(ValueError):
    def __init__(self, message: str, code: str = "CELL_FORMULA_INVALID"):
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class CellFormula:
    text: str
    ast: Any
    refs: frozenset[tuple[int, int]]
    variables: frozenset[str] = frozenset()


_TOKEN_RE = re.compile(
    r"\s*(?:"
    r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+))"
    r"|(?P<string>\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')"
    r"|(?P<cell>\$?[A-Za-z]{1,2}\$?[1-9][0-9]*)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<op>[+\-*/(),:={}])"
    r")"
)
_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,2})\$?([1-9][0-9]*)$")
_BAL_KEYWORDS = {"start", "end", "exact", "currency", "aux", "month"}


def column_name(index: int) -> str:
    # 首版最多 12 列，使用单字母；这里仍保留通用转换。
    result = ""
    value = index + 1
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(65 + remainder) + result
    return result


def cell_address(row: int, col: int) -> str:
    return f"{column_name(col)}{row + 1}"


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        if not text[pos:].strip():
            break
        match = _TOKEN_RE.match(text, pos)
        if not match:
            raise CellFormulaError(f"公式在第 {pos + 1} 个字符附近无法识别；只支持数字、单元格引用、+ - * /、括号和 SUM。")
        group = match.lastgroup or ""
        value = match.group(group)
        if group == "cell":
            tokens.append(("cell", value.upper()))
        elif group == "ident":
            word = value.upper()
            if word in {"SUM", "BAL"}:
                tokens.append((word, word))
            elif value in _BAL_KEYWORDS:
                tokens.append(("keyword", value))
            elif word in {"TRUE", "FALSE"}:
                tokens.append(("boolean", word))
            elif value.startswith(("local_", "pub_", "data_", "proc_")):
                tokens.append(("var", value))
            else:
                if re.fullmatch(r"[A-Z]{1,2}[1-9][0-9]*", word):
                    tokens.append(("cell", word))
                else:
                    raise CellFormulaError(f"公式只支持 SUM 和 BAL 函数，不支持 {value}。")
        elif group == "string":
            try:
                decoded = ast.literal_eval(value)
            except Exception as exc:
                raise CellFormulaError("公式中的文本字符串格式不正确。") from exc
            if not isinstance(decoded, str):
                raise CellFormulaError("公式中的文本字符串格式不正确。")
            tokens.append(("string", decoded))
        else:
            tokens.append((group, value))
        pos = match.end()
    tokens.append(("eof", ""))
    return tokens


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]], rows: int, cols: int):
        self.tokens = tokens
        self.index = 0
        self.rows = rows
        self.cols = cols
        self.refs: set[tuple[int, int]] = set()
        self.variables: set[str] = set()
        self.nodes = 0

    def peek(self, offset: int = 0) -> tuple[str, str]:
        target = min(self.index + offset, len(self.tokens) - 1)
        return self.tokens[target]

    def take(self) -> tuple[str, str]:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, kind: str, message: str) -> tuple[str, str]:
        token = self.peek()
        if token[0] != kind:
            raise CellFormulaError(message)
        return self.take()

    def bump(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_AST_NODES:
            raise CellFormulaError("公式过于复杂，请拆分为多个公式单元格。", "CELL_FORMULA_TOO_COMPLEX")

    def parse(self) -> Any:
        node = self.expression()
        if self.peek()[0] != "eof":
            token = self.peek()
            if token[0] == ":":
                raise CellFormulaError("区域引用（如 D8:D11）只能写在 SUM(...) 的参数里。")
            raise CellFormulaError(f"公式在「{token[1]}」附近不完整或有多余内容。")
        return node

    def expression(self) -> Any:
        node = self.term()
        while self.peek()[0] == "op" and self.peek()[1] in {"+", "-"}:
            op = self.take()[1]
            node = ("bin", op, node, self.term())
            self.bump()
        return node

    def term(self) -> Any:
        node = self.unary()
        while self.peek()[0] == "op" and self.peek()[1] in {"*", "/"}:
            op = self.take()[1]
            node = ("bin", op, node, self.unary())
            self.bump()
        return node

    def unary(self) -> Any:
        if self.peek()[0] == "op" and self.peek()[1] in {"+", "-"}:
            op = self.take()[1]
            node = ("unary", op, self.unary())
            self.bump()
            return node
        return self.primary()

    def primary(self) -> Any:
        kind, value = self.peek()
        if kind == "number":
            self.take()
            self.bump()
            try:
                return ("number", Decimal(value))
            except InvalidOperation as exc:
                raise CellFormulaError("公式中的数字格式不正确。") from exc
        if kind == "cell":
            self.take()
            coord = self.coord(value)
            self.refs.add(coord)
            self.bump()
            return ("ref", coord[0], coord[1])
        if kind == "var":
            self.take()
            self.variables.add(value)
            self.bump()
            return ("var", value)
        if kind == "op" and value == "(":
            self.take()
            node = self.expression()
            if self.peek() != ("op", ")"):
                raise CellFormulaError("公式缺少右括号或括号不匹配。")
            self.take()
            return node
        if kind == "SUM":
            return self.sum_call()
        if kind == "BAL":
            return self.balance_call()
        if kind == "eof":
            raise CellFormulaError("公式不完整，请补充单元格引用或数字。")
        raise CellFormulaError(f"公式在「{value}」附近写法不正确。")

    def sum_call(self) -> Any:
        self.take()
        if self.peek() != ("op", "("):
            raise CellFormulaError("SUM 后面需要使用括号，例如 SUM(D8:D11)。")
        self.take()
        self.bump()
        if self.peek() == ("op", ")"):
            raise CellFormulaError("SUM 至少需要一个单元格或区域参数。")
        args: list[Any] = []
        while True:
            if self.peek()[0] == "cell" and self.peek(1) == ("op", ":"):
                first = self.take()[1]
                self.take()
                if self.peek()[0] != "cell":
                    raise CellFormulaError("SUM 的区域写法应为 A1:B5。")
                second = self.take()[1]
                r1, c1 = self.coord(first)
                r2, c2 = self.coord(second)
                top, bottom = min(r1, r2), max(r1, r2)
                left, right = min(c1, c2), max(c1, c2)
                for r in range(top, bottom + 1):
                    for c in range(left, right + 1):
                        self.refs.add((r, c))
                args.append(("range", top, left, bottom, right))
                self.bump()
            else:
                args.append(self.expression())
            token = self.peek()
            if token == ("op", ","):
                self.take()
                if self.peek() == ("op", ")"):
                    raise CellFormulaError("SUM 的参数末尾多了一个逗号。")
                continue
            if self.peek() != ("op", ")"):
                raise CellFormulaError("SUM 缺少右括号或参数之间缺少逗号。")
            self.take()
            break
        return ("sum", args)

    def balance_call(self) -> Any:
        self.take()
        if self.peek() != ("op", "("):
            raise CellFormulaError('BAL 后面需要使用括号，例如 BAL("M", "1122", "END_NET")。')
        self.take()
        positional: list[str] = []
        for index in range(3):
            token = self.peek()
            if token[0] != "string":
                labels = ["账套", "科目代码", "指标"]
                raise CellFormulaError(
                    f'BAL 的第 {index + 1} 个参数应为{labels[index]}字符串，例如 BAL("M", "1122", "END_NET")。'
                )
            text = self.take()[1].strip()
            if not text:
                raise CellFormulaError("BAL 的账套、科目代码和指标不能为空。")
            positional.append(text)
            if index < 2:
                if self.peek() != ("op", ","):
                    raise CellFormulaError("BAL 需要三个位置参数：账套、科目代码、指标。")
                self.take()
        options: dict[str, Any] = {}
        while self.peek() == ("op", ","):
            self.take()
            if self.peek()[0] != "keyword":
                raise CellFormulaError("BAL 只支持 start、end、exact、currency、aux、month 命名参数。")
            name = self.take()[1]
            if name in options:
                raise CellFormulaError(f"BAL 的参数 {name} 重复。")
            if self.peek() != ("op", "="):
                raise CellFormulaError(f"BAL 的命名参数 {name} 后面需要等号，例如 {name}=\"…\"。")
            self.take()
            if name in {"start", "end", "currency"}:
                if self.peek()[0] != "string":
                    raise CellFormulaError(f"BAL 的 {name} 参数应为文本字符串。")
                options[name] = self.take()[1].strip()
            elif name == "exact":
                if self.peek()[0] != "boolean":
                    raise CellFormulaError("BAL 的 exact 参数应为 TRUE 或 FALSE。")
                options[name] = self.take()[1] == "TRUE"
            elif name == "month":
                if self.peek()[0] != "number":
                    raise CellFormulaError("BAL 的 month 参数应为 1–12 的整数。")
                raw_month = self.take()[1]
                try:
                    parsed_month = Decimal(raw_month)
                except InvalidOperation as exc:
                    raise CellFormulaError("BAL 的 month 参数应为 1–12 的整数。") from exc
                if parsed_month != parsed_month.to_integral_value() or not 1 <= parsed_month <= 12:
                    raise CellFormulaError("BAL 的 month 参数应为 1–12 的整数。")
                options[name] = int(parsed_month)
            elif name == "aux":
                if self.peek() != ("op", "{"):
                    raise CellFormulaError('BAL 的 aux 参数应为 {"维度": "值"}。')
                options[name] = self.aux_dict()
            self.bump()
        if self.peek() != ("op", ")"):
            raise CellFormulaError("BAL 的参数之间缺少逗号或末尾缺少右括号。")
        self.take()
        self.bump()
        return ("bal", positional[0].upper(), positional[1], positional[2].upper(), options)

    def aux_dict(self) -> dict[str, str]:
        self.take()
        mapping: dict[str, str] = {}
        if self.peek() == ("op", "}"):
            raise CellFormulaError("BAL 的 aux 参数不能为空。")
        while True:
            if self.peek()[0] != "string":
                raise CellFormulaError("BAL 的 aux 维度名应为文本字符串。")
            key = self.take()[1].strip()
            if self.peek() != ("op", ":"):
                raise CellFormulaError("BAL 的 aux 写法应为 {\"维度\": \"值\"}。")
            self.take()
            if self.peek()[0] != "string":
                raise CellFormulaError("BAL 的 aux 筛选值应为文本字符串。")
            value = self.take()[1].strip()
            if not key or not value:
                raise CellFormulaError("BAL 的 aux 参数不能有空维度或空值。")
            mapping[key] = value
            if self.peek() == ("op", ","):
                self.take()
                continue
            if self.peek() == ("op", "}"):
                self.take()
                return mapping
            raise CellFormulaError("BAL 的 aux 参数缺少逗号或右花括号。")

    def coord(self, token_value: str) -> tuple[int, int]:
        match = _CELL_RE.match(token_value)
        if not match:
            raise CellFormulaError(f"无法识别的单元格引用：{token_value}")
        letters, row_text = match.group(1).upper(), match.group(2)
        col = 0
        for char in letters:
            col = col * 26 + (ord(char) - 64)
        col -= 1
        row = int(row_text) - 1
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise CellFormulaError(
                f"单元格 {letters}{row_text} 超出当前表样网格（{self.rows} 行 × {self.cols} 列）。",
                "CELL_FORMULA_REF_OUT_OF_RANGE",
            )
        return row, col


def parse_cell_formula(expression: str, rows: int, cols: int) -> CellFormula:
    if not isinstance(expression, str) or not expression.strip():
        raise CellFormulaError("请填写公式，例如 =D9-D10 或 =SUM(D8:D11)。", "CELL_FORMULA_EMPTY")
    text = re.sub(r"\s+", " ", expression).strip()
    if text.startswith("="):
        text = text[1:].strip()
    # 变量引用统一用 {{变量编码}}；词法分析前规范成变量名。
    text = re.sub(r"\{\{\s*((?:local|pub|data|proc)_[a-z0-9_]+)\s*\}\}", r"\1", text)
    if text.startswith("＋") or text.startswith("＝"):
        raise CellFormulaError("公式请使用英文半角 = + - * / 和括号。")
    if not text:
        raise CellFormulaError("请填写公式，例如 =D9-D10 或 =SUM(D8:D11)。", "CELL_FORMULA_EMPTY")
    if len(text) > MAX_FORMULA_LENGTH:
        raise CellFormulaError(f"公式不能超过 {MAX_FORMULA_LENGTH} 个字符。", "CELL_FORMULA_TOO_LONG")
    if "%" in text or "^" in text or "!" in text or "[" in text or "]" in text:
        raise CellFormulaError("公式只支持数字、单元格引用、+ - * /、括号、SUM 与 BAL；不支持百分比、乘方、跨表或名称引用。")
    tokens = _tokenize(text)
    parser = _Parser(tokens, rows, cols)
    ast = parser.parse()
    return CellFormula(text=text, ast=ast, refs=frozenset(parser.refs), variables=frozenset(parser.variables))


def evaluate_cell_formula(
    formula: CellFormula,
    resolve_ref: Callable[[int, int], Any],
    resolve_range: Callable[[int, int, int, int], list[Any]],
    balance_resolver: Callable[[str, str, str, dict[str, Any]], Any] | None = None,
    variable_resolver: Callable[[str], Any] | None = None,
) -> Any:
    """求值；空值向上传播，SUM 忽略空白，但遇到文本单元格会报错。"""

    def evaluate(node: Any) -> Decimal | None:
        kind = node[0]
        if kind == "number":
            return node[1]
        if kind == "ref":
            return _as_decimal_or_none(resolve_ref(node[1], node[2]), cell_address(node[1], node[2]))
        if kind == "var":
            if variable_resolver is None:
                raise CellFormulaError("当前计算上下文不支持引用表内变量。", "CELL_FORMULA_VARIABLE_NOT_AVAILABLE")
            return _as_decimal_or_none(variable_resolver(node[1]), node[1])
        if kind == "range":
            raise CellFormulaError("区域引用只能作为 SUM 的直接参数。")
        if kind == "unary":
            value = evaluate(node[2])
            if value is None:
                return None
            return value if node[1] == "+" else -value
        if kind == "bin":
            left, right = evaluate(node[2]), evaluate(node[3])
            if left is None or right is None:
                return None
            op = node[1]
            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op == "/":
                if right == 0:
                    raise CellFormulaError("除数不能为 0。", "CELL_FORMULA_DIVIDE_BY_ZERO")
                return left / right
            raise CellFormulaError("不支持的运算。")
        if kind == "sum":
            total = Decimal("0")
            found = False
            for argument in node[1]:
                if argument[0] == "range":
                    raw_values = resolve_range(argument[1], argument[2], argument[3], argument[4])
                else:
                    raw_values = [evaluate(argument)]
                for raw in raw_values:
                    if raw is None:
                        continue
                    number = _as_decimal_or_none(raw, "SUM 参数")
                    if number is not None:
                        total += number
                        found = True
            return total if found else None
        if kind == "bal":
            if balance_resolver is None:
                raise CellFormulaError("当前计算上下文不支持科目余额函数 BAL。", "BAL_NOT_AVAILABLE")
            result = balance_resolver(node[1], node[2], node[3], node[4])
            return _as_decimal_or_none(result, "BAL 返回值")
        raise CellFormulaError("不支持的公式写法。")

    # 纯变量引用是零则公式，可返回数值或文字；参与四则/SUM 的变量仍必须是数值。
    if formula.ast[0] == "var":
        if variable_resolver is None:
            raise CellFormulaError("当前计算上下文不支持引用表内变量。", "CELL_FORMULA_VARIABLE_NOT_AVAILABLE")
        raw_value = variable_resolver(formula.ast[1])
        if raw_value is None or isinstance(raw_value, str):
            return raw_value
        return _as_decimal_or_none(raw_value, formula.ast[1])
    try:
        return evaluate(formula.ast)
    except CellFormulaError:
        raise
    except (DivisionByZero, InvalidOperation) as exc:
        raise CellFormulaError("公式计算时发生除以零或无效数值。", "CELL_FORMULA_EVALUATION") from exc


def _as_decimal_or_none(value: Any, label: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return Decimal(str(value))
    raise CellFormulaError(f"{label} 是文本，不能直接参与数值公式；请只引用数字单元格。", "CELL_FORMULA_NOT_NUMERIC")
