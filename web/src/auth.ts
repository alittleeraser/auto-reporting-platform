import { reactive, readonly } from 'vue'
import { api, ApiError } from './api'

export type Role = 'admin' | 'editor' | 'viewer'

export interface User {
  id: number
  username: string
  displayName: string
  role: Role
  [key: string]: unknown
}

export type Capability =
  | 'manageUsers'
  | 'manageSources'
  | 'manageWorkspaces'
  | 'manageMcpTokens'
  | 'viewMcpAudit'
  | 'confirmWorkspaceProposal'
  | 'confirmOwnProposal'
  | 'editBusiness'
  | 'editTemplates'
  | 'editDatasets'
  | 'editManualInputs'
  | 'useMcp'

const ROLE_CAPABILITIES: Record<Role, readonly Capability[]> = {
  admin: [
    'manageUsers', 'manageSources', 'manageWorkspaces', 'manageMcpTokens', 'viewMcpAudit',
    'confirmWorkspaceProposal', 'confirmOwnProposal', 'editBusiness', 'editTemplates',
    'editDatasets', 'editManualInputs', 'useMcp',
  ],
  editor: [
    'manageMcpTokens', 'confirmOwnProposal', 'editBusiness', 'editTemplates', 'editDatasets', 'editManualInputs', 'useMcp',
  ],
  viewer: [],
}

/** 统一的能力判定：页面只问“能不能”，不直接散落 role 字符串比较。 */
export function can(role: Role | string | null | undefined, capability: Capability): boolean {
  if (!role || !(role in ROLE_CAPABILITIES)) return false
  return ROLE_CAPABILITIES[role as Role].includes(capability)
}

const state = reactive<{
  user: User | null
  ready: boolean
}>({ user: null, ready: false })

let bootstrapPromise: Promise<void> | null = null

async function bootstrap(): Promise<void> {
  if (state.ready) return
  if (bootstrapPromise) return bootstrapPromise
  bootstrapPromise = (async () => {
    try {
      const response = await api.me()
      state.user = response.user
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) {
        // 网络故障时仍由登录页展示服务状态；不把未登录误判为已登录。
      }
      state.user = null
    } finally {
      state.ready = true
      bootstrapPromise = null
    }
  })()
  return bootstrapPromise
}

async function login(username: string, password: string): Promise<User> {
  const response = await api.login(username, password)
  state.user = response.user
  state.ready = true
  return state.user
}

async function logout(): Promise<void> {
  try {
    await api.logout()
  } finally {
    state.user = null
  }
}

function clearUser(): void {
  state.user = null
}

export function canCurrent(capability: Capability): boolean {
  return can(state.user?.role, capability)
}

export const auth = {
  state: readonly(state),
  bootstrap,
  login,
  logout,
  clearUser,
}

export function isAdmin(): boolean {
  return state.user?.role === 'admin'
}
