/** 取数向导的纯函数：0 值保留、示范账套固定账套、PL/BAL 公式与写前预览候选。 */

/** 系统只保留 示范账套：BAL / PL 的账套/核算主体固定为 M，不再向用户暴露选择。 */
export const LEDGER_BOOK = 'M'

/** 手工表/项目输入当前值：null/undefined 视为空，数值 0 必须保留。 */
export function rawValueOrEmpty(value: unknown): unknown {
  return value === null || value === undefined ? '' : value
}

export interface BalExpressionOptions {
  currency?: string
  start?: string
  end?: string
  exact?: boolean
  aux?: Record<string, string>
  month?: number
}

/** 生成 BAL；第三个参数兼容旧的币种字符串，也可传完整的高级选项对象。 */
export function buildBalExpression(account: string, metric: string, currencyOrOptions: string | BalExpressionOptions = ''): string {
  const options: BalExpressionOptions = typeof currencyOrOptions === 'string' ? { currency: currencyOrOptions } : (currencyOrOptions || {})
  let expression = `BAL(${JSON.stringify(LEDGER_BOOK)}, ${JSON.stringify(account)}, ${JSON.stringify(metric)}`
  if (options.start) expression += `, start=${JSON.stringify(options.start)}`
  if (options.end) expression += `, end=${JSON.stringify(options.end)}`
  if (options.exact === true) expression += ', exact=True'
  if (options.currency) expression += `, currency=${JSON.stringify(options.currency)}`
  if (options.aux && Object.keys(options.aux).length) {
    const pairs = Object.entries(options.aux).map(([key, value]) => `${JSON.stringify(key)}: ${JSON.stringify(value)}`)
    expression += `, aux={${pairs.join(', ')}}`
  }
  if (typeof options.month === 'number') expression += `, month=${options.month}`
  return `${expression})`
}

/** 新规范 PL：账套固定 M，不再写入账套参数；可选命名参数 currency。 */
export function buildPlExpression(metric: string, scope: string, currency = ''): string {
  let expression = `PL(${JSON.stringify(metric)}, ${JSON.stringify(scope)}`
  if (currency) expression += `, currency=${JSON.stringify(currency)}`
  return `${expression})`
}

/**
 * 写前预览环境把表达式包成“表内变量”求值：不支持单元格坐标与表内变量引用。
 * 只有最终组合公式含这类局部依赖时，才允许回退为“仅本次取数原值”的预览。
 */
export function previewNeedsRawFallback(expression: string): boolean {
  // 去掉字符串字面量，避免把 "Q1" 这类文本误认成单元格坐标。
  const withoutStrings = String(expression || '').replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '""')
  return /\{\{\s*local_[A-Za-z0-9_]*\s*\}\}/.test(withoutStrings)
    || /(?:^|[^A-Za-z0-9_$])\$?[A-Za-z]{1,2}\$?[1-9][0-9]*(?![A-Za-z0-9_])/.test(withoutStrings)
}

export interface LivePreviewCandidate { expression: string; scope: 'final' | 'raw' }

/** 先预览写入后的最终公式；最终公式与本次原值不同时，再提供带标注的回退候选。 */
/** 调用方仅在 `previewNeedsRawFallback(final)` 为真且最终公式计算失败时才使用 raw 候选。 */
export function livePreviewExpressions(raw: string, final: string): LivePreviewCandidate[] {
  const candidates: LivePreviewCandidate[] = []
  if (final) candidates.push({ expression: final, scope: 'final' })
  if (raw && raw !== final) candidates.push({ expression: raw, scope: 'raw' })
  return candidates
}