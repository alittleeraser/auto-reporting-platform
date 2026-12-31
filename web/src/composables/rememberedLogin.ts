/**
 * 登录页“记住密码”的本地存储。
 * 仅在当前浏览器保存，不上送服务器；取消勾选时立即清除。
 */
export interface RememberedLogin {
  username: string
  password: string
}

const STORAGE_KEY = 'rpt:remembered-login:v1'

export function loadRememberedLogin(): RememberedLogin | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const value = JSON.parse(raw) as Partial<RememberedLogin> | null
    if (!value || typeof value.username !== 'string' || typeof value.password !== 'string') return null
    if (!value.username || !value.password) return null
    return { username: value.username, password: value.password }
  } catch {
    return null
  }
}

export function saveRememberedLogin(username: string, password: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ username, password }))
  } catch {
    /* 浏览器禁用本地存储时保持本次登录流程可用 */
  }
}

export function clearRememberedLogin(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* ignore */
  }
}
