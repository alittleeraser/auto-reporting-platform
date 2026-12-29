/** 预览结果与“计算时输入”的绑定：期间 / 参数 / 表样指纹任一变化，旧结果即失效。 */

export type PreviewParameters = Record<string, unknown> | null | undefined

/** 将参数对象规范成稳定的字符串字典：键排序、null/undefined → ''，保留 0。 */
export function normalizePreviewParameters(values: PreviewParameters): Record<string, string> {
  const out: Record<string, string> = {}
  if (!values) return out
  for (const key of Object.keys(values).sort()) {
    const value = values[key]
    out[key] = value === null || value === undefined ? '' : String(value)
  }
  return out
}

/** 确定性序列化（对象键按字典序），用于构建可比对的预览 key。 */
export function stableSerialize(value: unknown): string {
  if (value === undefined) return 'null'
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? 'null'
  if (Array.isArray(value)) return `[${value.map((item) => (item === undefined ? 'null' : stableSerialize(item))).join(',')}]`
  const source = value as Record<string, unknown>
  const keys = Object.keys(source).filter((key) => source[key] !== undefined).sort()
  return `{${keys.map((key) => `${JSON.stringify(key)}:${stableSerialize(source[key])}`).join(',')}}`
}

export interface PreviewKeyParts {
  period: string
  parameters?: PreviewParameters
  /** 表样规则指纹（通常是规范化 spec 的 JSON 字符串）。 */
  specFingerprint?: string
  /** 其它必须与结果绑定的维度，如模板编码、草稿修订号。 */
  extra?: Record<string, unknown> | null
}

export function buildPreviewKey(parts: PreviewKeyParts): string {
  return stableSerialize({
    period: String(parts.period ?? ''),
    parameters: normalizePreviewParameters(parts.parameters),
    spec: String(parts.specFingerprint ?? ''),
    extra: parts.extra || null,
  })
}

export function isPreviewFresh(previewedKey: string | null | undefined, currentKey: string): boolean {
  return !!previewedKey && previewedKey === currentKey
}

/** 只有“已有结果且 key 不再匹配”才算过期；没有预览时不算过期。 */
export function isPreviewStale(hasPreview: boolean, previewedKey: string | null | undefined, currentKey: string): boolean {
  return !!hasPreview && !isPreviewFresh(previewedKey, currentKey)
}

/** 预览结果包含多个重复区时，优先选择期望区，否则回退到结果里的第一个区。 */
export function pickResultRegionId(regions: Record<string, unknown> | null | undefined, preferred?: string | null): string {
  const keys = Object.keys(regions || {})
  if (preferred && keys.includes(preferred)) return preferred
  return keys[0] || ''
}
