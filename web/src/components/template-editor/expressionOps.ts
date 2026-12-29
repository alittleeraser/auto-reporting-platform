/** 单元格表达式里的变量引用遍历与改写：公式格与动态文字数值段共用同一套规则。 */

export interface CellExpressionEntry {
  kind: 'formula' | 'textTemplate'
  /** 动态文字数值段下标；普通公式格为 null。 */
  index: number | null
  expression: string
}

/** 列出单元格内所有可引用变量的表达式（不包含普通文字段与静态值）。 */
export function cellExpressionEntries(cell: any): CellExpressionEntry[] {
  const entries: CellExpressionEntry[] = []
  if (!cell) return entries
  if (cell.kind === 'formula' && typeof cell.formula === 'string' && cell.formula) {
    entries.push({ kind: 'formula', index: null, expression: cell.formula })
  }
  if (cell.kind === 'textTemplate' && Array.isArray(cell.parts)) {
    cell.parts.forEach((part: any, index: number) => {
      if (part && part.type === 'value' && typeof part.expression === 'string' && part.expression) {
        entries.push({ kind: 'textTemplate', index, expression: part.expression })
      }
    })
  }
  return entries
}

export function cellExpressions(cell: any): string[] {
  return cellExpressionEntries(cell).map((entry) => entry.expression)
}

/**
 * 对一个单元格的公式格表达式与动态文字数值段表达式执行统一改写（原地修改传入的 cell）。
 * mapper 返回 null 表示该引用落在被删除区域等不可安全改写的情形；此时该表达式保持不变并返回 false。
 * 普通文字段与静态值永远不会被当作公式遍历。
 */
export function mapCellExpressions(cell: any, mapper: (expression: string, entry: CellExpressionEntry) => string | null): boolean {
  let ok = true
  if (cell?.kind === 'formula' && typeof cell.formula === 'string' && cell.formula) {
    const entry: CellExpressionEntry = { kind: 'formula', index: null, expression: cell.formula }
    const next = mapper(cell.formula, entry)
    if (next === null) ok = false
    else cell.formula = next
  }
  if (cell?.kind === 'textTemplate' && Array.isArray(cell.parts)) {
    for (let index = 0; index < cell.parts.length; index += 1) {
      const part = cell.parts[index]
      if (!part || part.type !== 'value' || typeof part.expression !== 'string' || !part.expression) continue
      const entry: CellExpressionEntry = { kind: 'textTemplate', index, expression: part.expression }
      const next = mapper(part.expression, entry)
      if (next === null) ok = false
      else part.expression = next
    }
  }
  return ok
}

/** 提取 `{{变量编码}}` 形态的变量引用（与既有变量依赖检查保持一致）。 */
export function expressionRefs(expression: string): string[] {
  return Array.from(String(expression || '').matchAll(/\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g), (match) => match[1])
}

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** 表达式（公式格或动态文字数值段）是否引用了某个变量：支持 {{code}} 与裸 code 两种写法。 */
export function expressionUsesVariable(expression: string, code: string): boolean {
  if (!code) return false
  const pattern = new RegExp(`(^|[^A-Za-z0-9_])${escapeRegExp(code)}(?![A-Za-z0-9_])`)
  return pattern.test(String(expression || ''))
}

/** 将表达式中对 oldCode 的引用统一改写为 newCode（{{code}} 与裸 code 均可，且不会误改前缀相同的其它编码）。 */
export function rewriteVariableReferences(expression: string, oldCode: string, newCode: string): string {
  if (!expression || !oldCode || oldCode === newCode) return expression
  const pattern = new RegExp(`(^|[^A-Za-z0-9_])${escapeRegExp(oldCode)}(?![A-Za-z0-9_])`, 'g')
  return String(expression).replace(pattern, `$1${newCode}`)
}
