import type { User } from './auth'

export interface ApiErrorPayload {
  code?: string
  message?: string
  details?: any
}

export class ApiError extends Error {
  status: number
  code: string
  details: any

  constructor(message: string, status: number, code = 'REQUEST_FAILED', details: any = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

export interface ListResponse<T> {
  items: T[]
}

export interface AuthResponse {
  user: User
}

export interface DatasetField {
  code: string
  label: string
  format: string
  [key: string]: unknown
}

export interface DatasetVersion {
  version: number
  row_count: number
  source_type: string
  added_count: number
  updated_count: number
  unchanged_count: number
  deleted_count: number
  createdBy: string
  createdAt: string
  note?: string | null
}

export interface Dataset {
  code: string
  name: string
  description?: string
  workspaceId?: number | null
  primaryKey: string
  currentVersion: number
  fields: DatasetField[]
  versions: DatasetVersion[]
  createdBy?: string
  fieldCount?: number
}

export interface DatasetDeleteResult {
  name: string
  deletedVersions: number
}

export interface DatasetImportInfo {
  version: number
  createdVersion?: boolean
  added?: number
  updated?: number
  unchanged?: number
  deleted?: number
  rowCount?: number
  [key: string]: unknown
}

export interface DatasetImportResponse {
  import: DatasetImportInfo
}

/** GET /api/datasets/{code}/rows?version=&limit=&offset= 的契约；total 是完整事实行数。 */
export interface DatasetRowsResponse {
  code: string
  version: number
  fields: DatasetField[]
  rows: Record<string, unknown>[]
  primaryKey: string
  total: number
}

export interface ProjectInputImportResult {
  table?: unknown
  rowCount: number
  updatedValues: number
  periodFrom: string
  periodTo: string
}

export interface McpTool {
  name: string
  [key: string]: unknown
}

export interface McpToolGroups {
  read: McpTool[]
  preview: McpTool[]
  propose: McpTool[]
  write: McpTool[]
}

export interface McpContractResource {
  uri: string
  kind?: string
  name?: string
  description?: string
  [key: string]: unknown
}

export interface McpOverview {
  endpoint?: string
  scopes?: unknown[]
  tools: McpToolGroups
  skills?: unknown[]
  toolCount?: number
  toolCounts?: Record<string, number>
  contractVersion?: string
  contractResources?: McpContractResource[]
}

export interface McpSkill {
  name: string
  title?: string
  content?: string
  [key: string]: unknown
}

export interface McpToken {
  id: string
  name: string
  prefix: string
  scopes: string[]
  state: string
  expiresAt?: string | null
  lastUsedAt?: string | null
  username?: string
  [key: string]: unknown
}

export interface McpTokenCreated {
  secret: string
  token?: McpToken
  [key: string]: unknown
}

export interface McpProposal {
  id: string
  status: string
  action: string
  title: string
  [key: string]: any
}

export interface McpAuditRecord {
  id: string
  createdAt?: string
  [key: string]: any
}

export interface PublicVariable {
  code: string
  name: string
  description?: string
  expression: string
  format: string
  scope: string
  version: number
  workspaceId?: number | null
  workspaceName?: string
  createdAt?: string
  createdBy?: string
  canEdit?: boolean
  [key: string]: any
}

export interface PublicVariableCatalog {
  items: PublicVariable[]
  workspaces: { id: number; name: string }[]
  canCreateGlobal: boolean
  canCreateLocal: boolean
}

export type AdminUserRole = 'admin' | 'editor' | 'viewer'

export interface AdminUser {
  id: number
  username: string
  displayName: string
  role: AdminUserRole
  [key: string]: any
}

function dispatchUnauthorized(path: string): void {
  if (path !== '/api/auth/login' && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('hb:unauthorized'))
  }
}

function errorPayload(payload: unknown): ApiErrorPayload {
  if (payload && typeof payload === 'object' && 'error' in payload) {
    const candidate = (payload as { error?: unknown }).error
    if (candidate && typeof candidate === 'object') return candidate as ApiErrorPayload
  }
  return {}
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {})
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  let response: Response
  try {
    response = await fetch(path, { ...init, headers, credentials: 'same-origin' })
  } catch {
    throw new ApiError('无法连接到报表服务，请确认后端已启动。', 0, 'NETWORK_ERROR')
  }
  if (response.status === 401) dispatchUnauthorized(path)
  const contentType = response.headers.get('content-type') || ''
  const text = await response.text().catch(() => '')
  let payload: unknown = null
  let parsedJson = false
  if (text) {
    try {
      payload = JSON.parse(text)
      parsedJson = true
    } catch {
      payload = null
    }
  }
  if (!response.ok) {
    const error = errorPayload(payload)
    throw new ApiError(
      error.message || `请求未能完成（${response.status}）`,
      response.status,
      error.code || `HTTP_${response.status}`,
      error.details ?? null,
    )
  }
  if (!contentType.includes('application/json')) {
    throw new ApiError(`服务返回了非 JSON 响应（${contentType || '未知类型'}）。`, response.status, 'INVALID_RESPONSE')
  }
  if (!text) throw new ApiError('服务返回了空响应。', response.status, 'EMPTY_RESPONSE')
  if (!parsedJson) throw new ApiError('服务返回了无法解析的 JSON 响应。', response.status, 'INVALID_RESPONSE')
  if (payload === null || payload === undefined) throw new ApiError('服务返回了空 JSON 响应。', response.status, 'EMPTY_RESPONSE')
  return payload as T
}

function queryString(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  })
  const text = search.toString()
  return text ? `?${text}` : ''
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value)
}

async function download(path: string, init: RequestInit = {}): Promise<{ blob: Blob; filename: string }> {
  let response: Response
  try {
    response = await fetch(path, { ...init, credentials: 'same-origin' })
  } catch {
    throw new ApiError('下载失败：无法连接到报表服务。', 0, 'NETWORK_ERROR')
  }
  if (response.status === 401) dispatchUnauthorized(path)
  if (!response.ok) {
    let payload: unknown = null
    try {
      payload = await response.json()
    } catch {
      // 保持通用错误信息
    }
    const error = errorPayload(payload)
    throw new ApiError(error.message || '下载失败。', response.status, error.code || `HTTP_${response.status}`, error.details ?? null)
  }
  const disposition = response.headers.get('content-disposition') || ''
  let filename = 'download.xlsx'
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition)
  const simple = /filename="([^"]+)"/i.exec(disposition)
  if (utf8) {
    try {
      filename = decodeURIComponent(utf8[1])
    } catch {
      filename = simple?.[1] || filename
    }
  } else if (simple) {
    filename = simple[1]
  }
  return { blob: await response.blob(), filename }
}

async function uploadJson<T>(url: string, form: FormData, fallbackMessage: string, fallbackCode: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, { method: 'POST', body: form, credentials: 'same-origin', headers: { Accept: 'application/json' } })
  } catch {
    throw new ApiError('无法连接到报表服务，请确认后端已启动。', 0, 'NETWORK_ERROR')
  }
  if (response.status === 401) dispatchUnauthorized(url)
  const contentType = response.headers.get('content-type') || ''
  const text = await response.text().catch(() => '')
  let payload: unknown = null
  let parsedJson = false
  if (text) {
    try {
      payload = JSON.parse(text)
      parsedJson = true
    } catch {
      payload = null
    }
  }
  if (!response.ok) {
    const error = errorPayload(payload)
    throw new ApiError(error.message || `${fallbackMessage}（${response.status}）`, response.status, error.code || fallbackCode, error.details ?? null)
  }
  if (!contentType.includes('application/json') || !text || !parsedJson || payload === null) {
    throw new ApiError(`${fallbackMessage}：服务返回了非 JSON 或空响应。`, response.status, 'INVALID_RESPONSE')
  }
  return payload as T
}
export const api = {
  login: (username: string, password: string) =>
    request<AuthResponse>('/api/auth/login', {
      method: 'POST',
      body: jsonBody({ username, password }),
    }),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  me: () => request<AuthResponse>('/api/auth/me'),
  sources: () => request<{ items: any[] }>('/api/sources'),
  createSource: (payload: Record<string, any>) =>
    request<any>('/api/sources', { method: 'POST', body: jsonBody(payload) }),
  testSource: (id: number) =>
    request<any>(`/api/sources/${id}/test`, { method: 'POST' }),
  publicVariables: (workspaceId?: number | null) =>
    request<ListResponse<PublicVariable>>(`/api/public-variables${workspaceId ? queryString({ workspaceId }) : ''}`),
  publicVariableCatalog: () => request<PublicVariableCatalog>('/api/public-variable-catalog'),
  publicVariableVersions: (code: string) => request<{ variable: PublicVariable; versions: PublicVariable[] }>(`/api/public-variables/${encodeURIComponent(code)}/versions`),
  createPublicVariable: (payload: Record<string, any>) =>
    request<{ variable: PublicVariable }>('/api/public-variables', { method: 'POST', body: jsonBody(payload) }),
  updatePublicVariable: (code: string, payload: Record<string, any>) =>
    request<{ variable: PublicVariable }>(`/api/public-variables/${encodeURIComponent(code)}`, {
      method: 'PUT',
      body: jsonBody(payload),
    }),
  templates: (workspaceId?: number | null) =>
    request<{ items: any[] }>(`/api/templates${workspaceId ? queryString({ workspaceId }) : ''}`),
  template: (code: string) => request<any>(`/api/templates/${encodeURIComponent(code)}`),
  deleteTemplate: (code: string) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  updateTemplateInfo: (code: string, payload: { name: string; description: string }) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/info`, {
      method: 'PUT',
      body: jsonBody(payload),
    }),
  saveTemplateDraft: (code: string, payload: Record<string, any>) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/draft`, {
      method: 'PUT',
      body: jsonBody(payload),
    }),
  validateTemplateVariables: (code: string, variables: any[]) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/variables/validate`, {
      method: 'POST',
      body: jsonBody({ variables }),
    }),
  templateInputs: (code: string, period: string) =>
    request<any>(
      `/api/templates/${encodeURIComponent(code)}/inputs${queryString({ period })}`,
    ),
  saveTemplateInputs: (code: string, period: string, values: Record<string, any>) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/inputs`, {
      method: 'PUT',
      body: jsonBody({ period, values }),
    }),
  previewTemplate: (code: string, payload: Record<string, any>) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/preview`, {
      method: 'POST',
      body: jsonBody(payload),
    }),
  publishTemplate: (code: string, baseRevision: number) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/publish`, {
      method: 'POST',
      body: jsonBody({ baseRevision }),
    }),
  runTemplate: (code: string, period: string) =>
    request<any>(`/api/templates/${encodeURIComponent(code)}/runs`, {
      method: 'POST',
      body: jsonBody({ period }),
    }),
  templateRuns: (code: string) =>
    request<{ items: any[] }>(`/api/templates/${encodeURIComponent(code)}/runs`),
  templateRunResult: (runId: string) =>
    request<any>(`/api/template-runs/${encodeURIComponent(runId)}/result`),
  downloadTemplateExcel: (code: string, payload: any) =>
    download(`/api/templates/${encodeURIComponent(code)}/export.xlsx`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: jsonBody(payload) }),
  ledgerCatalog: () => request<any>('/api/ledger/catalog'),
  ledgerAccounts: (book: string, query = '', limit = 30) =>
    request<{ items: any[] }>(
      `/api/ledger/accounts${queryString({ book, query, limit })}`,
    ),
  workspaces: () => request<{ items: any[] }>('/api/workspaces'),
  searchUsers: (q = '') => request<{ items: any[] }>(`/api/users${queryString({ q })}`),
  workspace: (id: number) => request<any>(`/api/workspaces/${id}`),
  createWorkspace: (payload: Record<string, any>) =>
    request<any>('/api/workspaces', { method: 'POST', body: jsonBody(payload) }),
  updateWorkspace: (id: number, payload: Record<string, any>) =>
    request<any>(`/api/workspaces/${id}`, { method: 'PUT', body: jsonBody(payload) }),
  deleteWorkspace: (id: number) => request<any>(`/api/workspaces/${id}`, { method: 'DELETE' }),
  setWorkspaceMember: (id: number, payload: Record<string, any>) =>
    request<any>(`/api/workspaces/${id}/members`, { method: 'PUT', body: jsonBody(payload) }),
  removeWorkspaceMember: (id: number, username: string) =>
    request<any>(`/api/workspaces/${id}/members/${encodeURIComponent(username)}`, { method: 'DELETE' }),
  createProjectInputTable: (workspaceId: number, payload: Record<string, any>) =>
    request<any>(`/api/workspaces/${workspaceId}/input-tables`, { method: 'POST', body: jsonBody(payload) }),
  projectInputTable: (tableId: number, period?: string) =>
    request<any>(`/api/project-input-tables/${tableId}${period ? queryString({ period }) : ''}`),
  saveProjectInputValues: (tableId: number, period: string, values: Record<string, any>) =>
    request<any>(`/api/project-input-tables/${tableId}/values`, { method: 'PUT', body: jsonBody({ period, values }) }),
  importProjectInputFile: async (tableId: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return uploadJson<ProjectInputImportResult>(`/api/project-input-tables/${tableId}/imports`, form, '导入失败', 'IMPORT_FAILED')
  },
  fundingSnapshots: () => request<any>('/api/funding/snapshots'),
  manualInputTemplates: () => request<any>('/api/manual-input-templates'),
  manualInputCatalog: () => request<{ items: any[] }>('/api/manual-input-catalog'),
  adminUsers: (search = '') => request<{ items: AdminUser[]; roles: any[] }>(`/api/admin/users${queryString({ search })}`),
  adminCreateUser: (payload: Record<string, any>) => request<any>('/api/admin/users', { method: 'POST', body: jsonBody(payload) }),
  adminUpdateUser: (id: number, payload: Record<string, any>) => request<any>(`/api/admin/users/${id}`, { method: 'PUT', body: jsonBody(payload) }),
  mcpOverview: () => request<McpOverview>('/api/mcp/overview'),
  mcpSkills: () => request<{ items: McpSkill[] }>('/api/mcp/skills'),
  mcpTokens: () => request<{ items: McpToken[] }>('/api/mcp/tokens'),
  mcpCreateToken: (payload: Record<string, any>) => request<McpTokenCreated>('/api/mcp/tokens', { method: 'POST', body: jsonBody(payload) }),
  mcpRevokeToken: (id: string) => request<any>(`/api/mcp/tokens/${encodeURIComponent(id)}/revoke`, { method: 'POST' }),
  mcpProposals: (status = '') => request<{ items: McpProposal[] }>(`/api/mcp/proposals${queryString({ status: status || undefined })}`),
  mcpProposal: (id: string) => request<{ proposal: McpProposal }>(`/api/mcp/proposals/${encodeURIComponent(id)}`),
  mcpConfirmProposal: (id: string) => request<{ proposal: McpProposal }>(`/api/mcp/proposals/${encodeURIComponent(id)}/confirm`, { method: 'POST' }),
  mcpRejectProposal: (id: string) => request<{ proposal: McpProposal }>(`/api/mcp/proposals/${encodeURIComponent(id)}/reject`, { method: 'POST' }),
  mcpAudit: (tool = '', limit = 100) => request<{ items: McpAuditRecord[] }>(`/api/mcp/audit${queryString({ tool: tool || undefined, limit })}`),
  createManualInputTemplate: (payload: any) => request<any>('/api/manual-input-templates', { method: 'POST', body: jsonBody(payload) }),
  updateManualInputTemplate: (code: string, payload: any) => request<any>(`/api/manual-input-templates/${code}`, { method: 'PUT', body: jsonBody(payload) }),
  manualInputTemplate: (code: string, period: string) => request<any>(`/api/manual-input-templates/${code}?period=${period}`),
  saveManualInputValues: (code: string, payload: any) => request<any>(`/api/manual-input-templates/${code}/values`, { method: 'PUT', body: jsonBody(payload) }),
  fundingInputTemplate: (period: string) => request<any>(`/api/funding/input-template?period=${period}`),
  saveFundingValues: (payload: any) => request<any>('/api/funding/values', { method: 'PUT', body: jsonBody(payload) }),
  ledgerReportUrl: (ledgerId: number) => `/api/ledgers/${ledgerId}/report.xlsx`,
  ledgerOptions: () => request<any>('/api/ledgers/options'),
  createLedger: (workspaceId: number, payload: any) => request<any>(`/api/workspaces/${workspaceId}/ledgers`, { method: 'POST', body: jsonBody(payload) }),
  updateLedger: (ledgerId: number, payload: any) => request<any>(`/api/ledgers/${ledgerId}`, { method: 'PUT', body: jsonBody(payload) }),
  deleteLedger: (ledgerId: number) => request<any>(`/api/ledgers/${ledgerId}`, { method: 'DELETE' }),
  ledgerPreview: (ledgerId: number, period?: string) => request<any>(`/api/ledgers/${ledgerId}/preview${period ? `?period=${period}` : ''}`),
  importFundingWorkbook: async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return uploadJson<Record<string, unknown>>('/api/funding/imports', form, '资金情况表导入失败', 'FUNDING_IMPORT_FAILED')
  },
  projectInputTemplateUrl: (tableId: number) => `/api/project-input-tables/${tableId}/template.xlsx`,
  download,
  datasets: () => request<{ items: Dataset[] }>('/api/datasets'),
  dataset: (code: string) => request<{ dataset: Dataset }>(`/api/datasets/${encodeURIComponent(code)}`),
  createDataset: (payload: Record<string, any>) =>
    request<{ dataset: Dataset }>('/api/datasets', { method: 'POST', body: jsonBody(payload) }),
  updateDataset: (code: string, payload: Record<string, any>) =>
    request<{ dataset: Dataset }>(`/api/datasets/${encodeURIComponent(code)}`, { method: 'PUT', body: jsonBody(payload) }),
  deleteDataset: (code: string) =>
    request<DatasetDeleteResult>(`/api/datasets/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  datasetImportTemplate: (code: string) => download(`/api/datasets/${encodeURIComponent(code)}/template.xlsx`),
  datasetExport: (code: string, version?: number | null) => download(`/api/datasets/${encodeURIComponent(code)}/export.xlsx${queryString({ version })}`),
  authoringPreview: (payload: Record<string, any>) => request<any>('/api/authoring/preview-value', { method: 'POST', body: jsonBody(payload) }),
  datasetRows: (code: string, version?: number | null, limit = 100, offset = 0) =>
    request<DatasetRowsResponse>(`/api/datasets/${encodeURIComponent(code)}/rows${queryString({ version, limit, offset })}`),
  saveDatasetRow: (code: string, values: Record<string, any>, mode: 'append' | 'upsert', note = '') =>
    request<DatasetImportResponse>(`/api/datasets/${encodeURIComponent(code)}/rows`, { method: 'POST', body: jsonBody({ values, mode, note }) }),
  deleteDatasetRow: (code: string, key: string, note = '') =>
    request<DatasetImportResponse>(`/api/datasets/${encodeURIComponent(code)}/rows/${encodeURIComponent(key)}${queryString({ note })}`, { method: 'DELETE' }),
  importDataset: async (code: string, file: File, mode: 'append' | 'upsert', note = '') => {
    const form = new FormData()
    form.append('file', file)
    form.append('mode', mode)
    form.append('note', note)
    return uploadJson<DatasetImportResponse>(`/api/datasets/${encodeURIComponent(code)}/imports`, form, '导入失败', 'DATASET_IMPORT_FAILED')
  },
  contextTemplates: () => request<{ items: any[] }>('/api/context-templates'),
  deleteContextTemplate: (code: string) =>
    request<any>(`/api/context-templates/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  templateAssets: () => request<{ items: any[] }>('/api/template-assets'),
  validateContextSpec: (spec: Record<string, any>) =>
    request<any>('/api/context-templates/validate', { method: 'POST', body: jsonBody({ spec }) }),
  createContextTemplate: (payload: Record<string, any>) =>
    request<any>('/api/context-templates', { method: 'POST', body: jsonBody(payload) }),
  saveContextDraft: (code: string, payload: Record<string, any>) =>
    request<any>(`/api/context-templates/${encodeURIComponent(code)}/draft`, { method: 'PUT', body: jsonBody(payload) }),
  publishContextTemplate: (code: string, baseRevision: number) =>
    request<any>(`/api/context-templates/${encodeURIComponent(code)}/publish`, { method: 'POST', body: jsonBody({ baseRevision }) }),
  contextTemplate: (code: string) => request<any>(`/api/context-templates/${encodeURIComponent(code)}`),
  previewContext: (code: string, payload: Record<string, any>) =>
    request<any>(`/api/context-templates/${encodeURIComponent(code)}/preview`, { method: 'POST', body: jsonBody(payload) }),
  runContext: (code: string, period: string, parameters: Record<string, any> = {}) =>
    request<any>(`/api/context-templates/${encodeURIComponent(code)}/runs`, { method: 'POST', body: jsonBody({ period, parameters }) }),
  contextRuns: (code: string) => request<{ items: any[] }>(`/api/context-templates/${encodeURIComponent(code)}/runs`),
  contextRunResult: (runId: string) => request<any>(`/api/context-runs/${encodeURIComponent(runId)}/result`),
  downloadContextExcel: (code: string, payload: Record<string, any>) =>
    download(`/api/context-templates/${encodeURIComponent(code)}/export.xlsx`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: jsonBody(payload) }),
}
