import { createRouter, createWebHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import { auth } from './auth'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('./views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    {
      path: '/',
      component: () => import('./layouts/AppLayout.vue'),
      children: [
        { path: '', redirect: '/workspaces' },
        { path: 'workspaces', name: 'workspaces', component: () => import('./views/WorkspaceView.vue'), meta: { title: '项目工作区', section: '工作台', sectionPath: '/workspaces' } },
        { path: 'workspaces/:workspaceId(\\d+)', name: 'workspace-detail', component: () => import('./views/WorkspaceView.vue'), meta: { title: '项目工作区', section: '工作台', sectionPath: '/workspaces' } },
        { path: 'workspaces/:workspaceId(\\d+)/templates/:code', name: 'workspace-template-editor', component: () => import('./views/TemplateEditorView.vue'), meta: { title: '编辑固定表样', section: '工作台', sectionPath: '/workspaces' } },
        { path: 'workspaces/:workspaceId(\\d+)/context-templates/:code/edit', name: 'workspace-context-template-edit', component: () => import('./views/ContextTemplateEditorView.vue'), meta: { title: '编辑上下文表样', section: '工作台', sectionPath: '/workspaces' } },
        { path: 'workspaces/:workspaceId(\\d+)/context-templates/:code', name: 'workspace-context-template', component: () => import('./views/ContextTemplatesView.vue'), meta: { title: '上下文表样', section: '工作台', sectionPath: '/workspaces' } },
        { path: 'context-templates', name: 'context-templates', component: () => import('./views/ContextTemplatesView.vue'), meta: { title: '表样工作台', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'context-templates/new', name: 'context-template-new', component: () => import('./views/ContextTemplateEditorView.vue'), meta: { title: '新建上下文表样', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'context-templates/:code/edit', name: 'context-template-edit', component: () => import('./views/ContextTemplateEditorView.vue'), meta: { title: '编辑上下文表样', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'datasets', name: 'datasets', component: () => import('./views/DatasetsView.vue'), meta: { title: '数据集', section: '数据层', sectionPath: '/datasets' } },
        { path: 'public-variables', name: 'public-variables', component: () => import('./views/PublicVariablesView.vue'), meta: { title: '公共变量', section: '数据层', sectionPath: '/public-variables' } },
        { path: 'templates/:code', name: 'template-editor', component: () => import('./views/TemplateEditorView.vue'), props: true, meta: { title: '编辑固定表样', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'ledgers/new', name: 'ledger-new', component: () => import('./views/LedgerEditorView.vue'), meta: { title: '新建旧版台账', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'ledgers/:id/edit', name: 'ledger-edit', component: () => import('./views/LedgerEditorView.vue'), meta: { title: '编辑旧版台账', section: '输出层', sectionPath: '/context-templates' } },
        { path: 'manual-inputs', name: 'manual-inputs', component: () => import('./views/ManualInputsView.vue'), meta: { title: '手工录入表', section: '数据层', sectionPath: '/manual-inputs' } },
        { path: 'manual-inputs/:code', name: 'manual-input-entry', component: () => import('./views/ManualInputEntryView.vue'), meta: { title: '手工录入表', section: '数据层', sectionPath: '/manual-inputs' } },
        { path: 'funding', redirect: '/manual-inputs/funding_situation' },
        { path: 'data/sources', name: 'sources', component: () => import('./views/DataSourcesView.vue'), meta: { title: '数据库连接', section: '数据层', sectionPath: '/data/sources' } },
        { path: 'mcp-access', name: 'mcp-access', component: () => import('./views/McpView.vue'), meta: { title: 'MCP 接入与治理', section: '外部接入', sectionPath: '/mcp-access' } },
        { path: 'admin/users', name: 'admin-users', component: () => import('./views/UsersView.vue'), meta: { title: '用户管理', section: '平台管理', sectionPath: '/admin/users' } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/workspaces' },
  ],
})

// 部署了新前端后，长时间开着旧页面的标签页仍可能请求已不存在的旧哈希分包。
// Vue Router 会吞掉动态 import 的异常并让点击看起来“没反应”，这里统一切到目标地址重载一次。
const CHUNK_RELOAD_PREFIX = 'rpt:chunk-reload:'
let chunkReloadPending = false

function isChunkLoadError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error || '')
  return /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Loading chunk [\w-]+ failed/i.test(message)
}

router.onError((error, to) => {
  if (!isChunkLoadError(error) || chunkReloadPending) return
  chunkReloadPending = true
  const target = to?.fullPath || `${window.location.pathname}${window.location.search}${window.location.hash}`
  const marker = `${CHUNK_RELOAD_PREFIX}${target}`
  let alreadyTried = false
  try { alreadyTried = sessionStorage.getItem(marker) === '1' } catch { /* sessionStorage 不可用时仍继续重载 */ }
  if (alreadyTried) {
    try { sessionStorage.removeItem(marker) } catch { /* ignore */ }
    chunkReloadPending = false
    ElMessage.error('页面资源已更新但加载仍失败，请按 Ctrl+F5 强制刷新后重试。')
    return
  }
  try { sessionStorage.setItem(marker, '1') } catch { /* ignore */ }
  // 重新请求最新 index.html，拿到新的入口与分包清单后直接进入用户本来要打开的页面。
  window.location.assign(target)
})

router.afterEach((to) => {
  try { sessionStorage.removeItem(`${CHUNK_RELOAD_PREFIX}${to.fullPath}`) } catch { /* ignore */ }
})

router.beforeEach(async (to) => {
  await auth.bootstrap()
  document.title = `${to.meta.title || '工作台'} · 自动填报平台`
  if (to.meta.public) {
    if (auth.state.user) return '/workspaces'
    return true
  }
  if (!auth.state.user) return { path: '/login', query: to.fullPath !== '/workspaces' ? { redirect: to.fullPath } : {} }
  return true
})

export default router
