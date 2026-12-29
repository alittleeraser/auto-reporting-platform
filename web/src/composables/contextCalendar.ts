/** 日历重复区的结束月份：UI 模式与真实值（YYYY-MM / throughPeriod）分离。 */

export type CalendarEndMode = 'throughPeriod' | 'fixed'
export const YEAR_MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/

export function isYearMonth(value: unknown): boolean {
  return YEAR_MONTH_PATTERN.test(String(value ?? '').trim())
}

/** 仅用于选择框的展示模式：固定月份真实值是 YYYY-MM，而非被误当选项值。 */
export function calendarEndMode(end: unknown): CalendarEndMode {
  return isYearMonth(end) ? 'fixed' : 'throughPeriod'
}

/** 从“跟随报告期末”切到“固定结束月份”时给出合法初值，避免把 throughPeriod 写进输入框。 */
export function calendarEndForMode(mode: CalendarEndMode, current: unknown, fallbackPeriod: unknown): string {
  if (mode === 'throughPeriod') return 'throughPeriod'
  if (isYearMonth(current)) return String(current).trim()
  if (isYearMonth(fallbackPeriod)) return String(fallbackPeriod).trim()
  return ''
}
