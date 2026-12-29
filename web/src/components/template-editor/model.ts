/** 表样编辑器无副作用的网格/输入格式化工具，供设计器与网格组件共享。 */

export interface SheetSlot {
  r: number
  c: number
  rowSpan: number
  colSpan: number
  key: string
}

export interface SelectionRect {
  r1: number
  c1: number
  r2: number
  c2: number
}

export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value))
}

export function cellAt(target: any, r: number, c: number): any {
  return target.cells?.[`${r}:${c}`] || { kind: 'static', value: '', style: {} }
}

/** 仅用于设计态的手填格即时预览；真正的校验、舍入与持久化始终在服务端。 */
export function formatDraftInput(raw: string, fmt: string): string {
  const cleaned = String(raw ?? '').replace(/,/g, '').trim()
  if (!cleaned) return ''
  const value = Number(cleaned)
  if (!Number.isFinite(value)) return String(raw)
  if (fmt === 'percent') return `${(value * 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
  if (fmt === 'integer') return value.toLocaleString('en-US', { maximumFractionDigits: 0 })
  return value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
