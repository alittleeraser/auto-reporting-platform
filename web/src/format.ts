export function periodText(period?: string | null): string {
  if (!period) return '—'
  const match = /^(\d{4})-(\d{2})$/.exec(period)
  return match ? `${match[1]}年${match[2]}月` : period
}

function parts(iso: string | null | undefined, includeSeconds = true): Record<string, string> {
  if (!iso) return {}
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return {}
  const formatter = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    ...(includeSeconds ? { second: '2-digit' } : {}),
    hour12: false,
  })
  const map: Record<string, string> = {}
  formatter.formatToParts(date).forEach((part) => {
    map[part.type] = part.value
  })
  return map
}

export function fmtDateTime(iso?: string | null): string {
  const p = parts(iso)
  if (!p.year) return '—'
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second || '00'}`
}

export function fmtShortDateTime(iso?: string | null): string {
  const p = parts(iso, false)
  if (!p.year) return '—'
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`
}

export function fmtTime(iso?: string | null): string {
  const p = parts(iso)
  if (!p.year) return '—'
  return `${p.hour}:${p.minute}:${p.second || '00'}`
}

export function fmtDuration(ms?: number | null): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

export function fmtNumber(value?: number | null, digits = 0): string {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value)
}

export function greeting(): string {
  const hour = Number(
    new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      hour: '2-digit',
      hour12: false,
    }).format(new Date()),
  )
  if (hour < 6) return '夜深了'
  if (hour < 12) return '上午好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
}

export function todayText(): string {
  const p = parts(new Date().toISOString(), false)
  const weekday = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    weekday: 'long',
  }).format(new Date())
  return `${p.year}年${p.month}月${p.day}日 · ${weekday}`
}

export const BUSINESS_TIME_ZONE = 'Asia/Shanghai'

/** 统一业务期间（YYYY-MM）：始终按 Asia/Shanghai 的自然月计算，不依赖浏览器本地时区或 UTC。 */
export function currentPeriod(now: Date = new Date()): string {
  const date = Number.isNaN(now.getTime()) ? new Date() : now
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: BUSINESS_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
  }).formatToParts(date)
  const year = parts.find((part) => part.type === 'year')?.value || ''
  const month = parts.find((part) => part.type === 'month')?.value || ''
  return `${year}-${month}`
}

/** A relative list of recent business periods for new-item screens before server metadata is available. */
export function recentPeriods(count = 36, now: Date = new Date()): string[] {
  const [year, month] = currentPeriod(now).split('-').map(Number)
  const result: string[] = []
  for (let offset = 0; offset < Math.max(1, count); offset += 1) {
    const date = new Date(Date.UTC(year, month - 1 - offset, 1))
    result.push(`${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`)
  }
  return result
}
