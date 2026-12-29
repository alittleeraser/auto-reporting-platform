/** 表格坐标与公式 A1 引用的纯函数：行列插入/删除、复制粘贴与设计器共用。 */

/** 列序号 → Excel 列名（支持超过 26 列，例如 26 → AA）。 */
export function colName(index: number): string {
  let value = Math.max(0, Math.trunc(index)) + 1
  let out = ''
  while (value > 0) {
    const remainder = (value - 1) % 26
    out = String.fromCharCode(65 + remainder) + out
    value = Math.floor((value - 1) / 26)
  }
  return out
}

export function columnIndex(label: string): number {
  let value = 0
  for (const ch of label.toUpperCase()) value = value * 26 + ch.charCodeAt(0) - 64
  return value - 1
}

/** 在 at 位置插入 count 行列后，平移公式里位于 at 及之后的 A1 引用（字符串字面量不参与）。 */
export function shiftFormulaForInsert(formula: string, axis: 'row' | 'col', at: number, count: number): string {
  let out = ''
  let index = 0
  while (index < formula.length) {
    const ch = formula[index]
    if (ch === '"' || ch === "'") {
      let end = index + 1
      while (end < formula.length) {
        if (formula[end] === '\\') { end += 2; continue }
        if (formula[end] === ch) { end += 1; break }
        end += 1
      }
      out += formula.slice(index, end)
      index = end
      continue
    }
    const previous = index > 0 ? formula[index - 1] : ''
    if (!/[A-Za-z0-9_$]/.test(previous)) {
      const match = /^\$?([A-Za-z]{1,2})\$?([1-9][0-9]*)/.exec(formula.slice(index))
      const next = match ? (formula[index + match[0].length] || '') : ''
      if (match && !/[A-Za-z0-9_]/.test(next)) {
        let row = Number(match[2]) - 1
        let col = columnIndex(match[1])
        if (axis === 'row' && row >= at) row += count
        if (axis === 'col' && col >= at) col += count
        out += `${colName(col)}${row + 1}`
        index += match[0].length
        continue
      }
    }
    out += ch
    index += 1
  }
  return out
}

/** 删除 from..to 行列后重映射引用；引用落在被删除区间时返回 null。 */
export function remapFormulaRefs(formula: string, axis: 'row' | 'col', from: number, to: number, delta: number): string | null {
  let out = ''
  let index = 0
  while (index < formula.length) {
    const ch = formula[index]
    if (ch === '"' || ch === "'") {
      let end = index + 1
      while (end < formula.length) {
        if (formula[end] === '\\') { end += 2; continue }
        if (formula[end] === ch) { end += 1; break }
        end += 1
      }
      out += formula.slice(index, end); index = end; continue
    }
    const previous = index > 0 ? formula[index - 1] : ''
    if (!/[A-Za-z0-9_$]/.test(previous)) {
      const match = /^\$?([A-Za-z]{1,2})\$?([1-9][0-9]*)/.exec(formula.slice(index))
      const next = match ? (formula[index + match[0].length] || '') : ''
      if (match && !/[A-Za-z0-9_]/.test(next)) {
        let row = Number(match[2]) - 1
        let col = columnIndex(match[1])
        const value = axis === 'row' ? row : col
        if (value >= from && value <= to) return null
        if (value > to) { if (axis === 'row') row += delta; else col += delta }
        if (row < 0 || col < 0) return null
        out += `${colName(col)}${row + 1}`
        index += match[0].length; continue
      }
    }
    out += ch; index += 1
  }
  return out
}

/** 复制粘贴时按位移平移相对引用（行列坐标均允许 + / −）。 */
export function offsetCopiedFormula(formula: string, dr: number, dc: number): string | null {
  let result = formula
  if (dr) { const shifted = remapFormulaRefs(result, 'row', 0, -1, dr); if (shifted === null) return null; result = shifted }
  if (dc) { const shifted = remapFormulaRefs(result, 'col', 0, -1, dc); if (shifted === null) return null; result = shifted }
  return result
}
