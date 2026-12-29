<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Coin, DataAnalysis, Delete, EditPen, Plus, Tickets, UploadFilled } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { auth, can } from '../auth'
import { currentPeriod } from '../format'

const router = useRouter()
const route = useRoute()
const isAdmin = computed(() => can(auth.state.user?.role, 'manageWorkspaces'))
const canEdit = computed(() => can(auth.state.user?.role, 'editBusiness'))
const loading = ref(false)
const error = ref('')
const workspaces = ref<any[]>([])
const current = ref<any>(null)
const tab = ref('overview')
const periods = ref<string[]>([])
const inputPeriod = ref(currentPeriod())
const tableDetails = reactive<Record<number, any>>({})
const inputValues = reactive<Record<string, string>>({})
const inputBaseline = reactive<Record<string, string>>({})
const inputSaving = ref(false)
const inputMessage = ref('')
const importing = ref(false)
const inputLoading = ref(false)
let tablesSeq = 0
let workspaceSeq = 0

const showWorkspaceDialog = ref(false)
const editingWorkspaceId = ref<number | null>(null)
const workspaceForm = reactive({ code: '', name: '', description: '' })
const memberForm = reactive({ username: '', role: 'editor' })
const userOptions = ref<any[]>([])
const userLoading = ref(false)
const workspaceRoleLabels: Record<string, string> = { owner: '拥有者', editor: '编辑者', viewer: '查看者' }
const showTableDialog = ref(false)
const tableForm = reactive<any>({ code: '', name: '', description: '', fields: [{ code: '', name: '', unit: '', format: 'number2' }] })
const showVariableDialog = ref(false)
const variableForm = reactive<any>({ code: '', name: '', description: '', expression: '', format: 'number2' })
const editingVariable = ref(false)
const saving = ref(false)

const fieldsByTable = computed(() => {
  const out: any[] = []
  for (const table of current.value?.inputTables || []) {
    const detail = tableDetails[table.id]
    for (const field of detail?.fields || []) out.push({ ...field, tableCode: table.code, tableName: table.name })
  }
  return out
})
const wsTabs = computed(() => {
  return [['overview', '概览与表样'], ['datasets', `数据集${current.value?.datasets?.length ? ' ' + current.value.datasets.length : ''}`], ['inputs', '手工输入表'], ['variables', `项目变量${current.value?.variables?.length ? ' ' + current.value.variables.length : ''}`]]
})
function openDatasetEntry(code: string, edit = false) { router.push({ path: '/datasets', query: edit ? { code, edit: '1' } : { code } }) }
function createDatasetHere() { if (current.value) router.push({ path: '/datasets', query: { new: '1', workspaceId: String(current.value.id) } }) }

async function loadWorkspaces(keepId?: number) {
  loading.value = true
  error.value = ''
  try {
    workspaces.value = (await api.workspaces()).items
    const wanted = keepId || Number(route.params.workspaceId) || current.value?.id || workspaces.value[0]?.id
    if (wanted) await selectWorkspace(Number(wanted), Boolean(keepId || route.params.workspaceId))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '加载项目工作区失败'
  } finally {
    loading.value = false
  }
}

function clearInputValues() {
  for (const key of Object.keys(inputValues)) delete inputValues[key]
  for (const key of Object.keys(inputBaseline)) delete inputBaseline[key]
}
function inputSignature(): string {
  const keys = Object.keys(inputValues).sort()
  return JSON.stringify(keys.map((key) => [key, String(inputValues[key] ?? '')]))
}
function inputBaselineSignature(): string {
  const keys = Object.keys(inputBaseline).sort()
  return JSON.stringify(keys.map((key) => [key, String(inputBaseline[key] ?? '')]))
}
const inputDirty = computed(() => inputSignature() !== inputBaselineSignature())

function confirmDiscard(message: string): boolean {
  return !inputDirty.value || window.confirm(message)
}

/** 接口返回 periods 含当前业务期间才默认当前期，否则回退首项或接口默认期间。 */
function pickPeriod(options: string[], fallback?: unknown): string {
  const list = options.filter(Boolean)
  const current = currentPeriod()
  if (list.includes(current)) return current
  if (typeof fallback === 'string' && list.includes(fallback)) return fallback
  return list[0] || (typeof fallback === 'string' && fallback) || current
}

async function selectWorkspace(id: number, syncUrl = true): Promise<boolean> {
  if (inputDirty.value && !window.confirm('当前项目输入有尚未保存的修改，切换项目后将丢失，确定继续吗？')) return false
  const token = ++workspaceSeq
  try {
    const detail = await api.workspace(id)
    if (token !== workspaceSeq) return false
    current.value = detail
    const options: string[] = Array.isArray(detail.periods) ? detail.periods.filter(Boolean).map((item: unknown) => String(item)) : []
    periods.value = options.length ? options : [currentPeriod()]
    const fallback = typeof detail.defaultPeriod === 'string' ? detail.defaultPeriod : (typeof detail.currentPeriod === 'string' ? detail.currentPeriod : '')
    inputPeriod.value = pickPeriod(periods.value, fallback)
    tab.value = 'overview'
    await loadTables()
    if (syncUrl && token === workspaceSeq && Number(route.params.workspaceId) !== id) {
      await router.replace({ name: 'workspace-detail', params: { workspaceId: id } })
    }
    return token === workspaceSeq
  } catch (e) {
    if (token === workspaceSeq) error.value = e instanceof ApiError ? e.message : '加载项目工作区失败'
    return false
  }
}

async function loadTables() {
  const token = ++tablesSeq
  const requestedPeriod = inputPeriod.value
  const requestedWorkspace = current.value?.id || 0
  inputLoading.value = true
  inputMessage.value = ''
  for (const key of Object.keys(tableDetails)) delete tableDetails[Number(key)]
  clearInputValues()
  const tables = current.value?.inputTables || []
  try {
    const results = await Promise.allSettled(tables.map((t: any) => api.projectInputTable(t.id, requestedPeriod)))
    if (token !== tablesSeq) return
    if (requestedPeriod !== inputPeriod.value || requestedWorkspace !== (current.value?.id || 0)) return
    let failed = 0
    results.forEach((result, index) => {
      if (result.status === 'fulfilled') tableDetails[tables[index].id] = result.value
      else failed += 1
    })
    if (failed) {
      inputMessage.value = '有 ' + failed + ' 张输入表加载失败，请稍后重试。'
      ElMessage.error(inputMessage.value)
    }
    if (!activeTableId.value || !tableDetails[activeTableId.value]) {
      activeTableId.value = tables.find((t: any) => !!tableDetails[t.id])?.id || 0
    }
    syncInputValues()
  } catch (e) {
    if (token === tablesSeq) inputMessage.value = e instanceof ApiError ? e.message : '加载项目输入失败'
  } finally {
    if (token === tablesSeq) inputLoading.value = false
  }
}

const activeTableId = ref(0)
const currentTable = computed(() => (activeTableId.value ? tableDetails[activeTableId.value] : null))
function chooseTable(id: number) {
  if (id === activeTableId.value) return
  if (!confirmDiscard('当前输入表有尚未保存的修改，切换输入表后将丢失，确定继续吗？')) return
  activeTableId.value = id
  syncInputValues()
  inputMessage.value = ''
}
function syncInputValues() {
  clearInputValues()
  for (const f of currentTable.value?.fields || []) {
    const text = f.value === null || f.value === undefined ? '' : String(f.value)
    inputValues[f.code] = text
    inputBaseline[f.code] = text
  }
}
function syncBaselineFromTable(table: any) {
  for (const key of Object.keys(inputBaseline)) delete inputBaseline[key]
  for (const f of table?.fields || []) {
    inputBaseline[f.code] = f.value === null || f.value === undefined ? '' : String(f.value)
  }
}

async function changeInputPeriod(value: unknown) {
  const next = typeof value === 'string' ? value : ''
  if (!next || next === inputPeriod.value) return
  if (!confirmDiscard('当前项目输入有尚未保存的修改，切换期间后将丢失，确定继续吗？')) return
  inputPeriod.value = next
  await loadTables()
}
async function saveInputs() {
  const target = currentTable.value
  if (!target) return
  const tableId = target.id
  const requestedPeriod = inputPeriod.value
  const workspaceId = current.value?.id || 0
  const submittedValues: Record<string, string> = {}
  for (const key of Object.keys(inputValues)) submittedValues[key] = String(inputValues[key] ?? '')
  const submittedSignature = inputSignature()
  const stillSameView = () => current.value?.id === workspaceId && inputPeriod.value === requestedPeriod && activeTableId.value === tableId && currentTable.value?.id === tableId
  inputSaving.value = true
  inputMessage.value = ''
  try {
    const response = await api.saveProjectInputValues(tableId, requestedPeriod, submittedValues)
    ElMessage.success('项目手工输入已保存，所有引用该输入的表样会读取新值')
    if (!stillSameView()) return
    if (response?.table) tableDetails[tableId] = response.table
    if (inputSignature() !== submittedSignature) {
      // 保存期间用户继续编辑了新值：只把基线前进到已保存值，不覆盖尚未保存的输入。
      syncBaselineFromTable(tableDetails[tableId])
      return
    }
    syncInputValues()
  } catch (e) {
    const message = e instanceof ApiError ? e.message : '保存项目输入失败'
    if (stillSameView()) inputMessage.value = message
    ElMessage.error(message)
  } finally {
    inputSaving.value = false
  }
}
function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!confirmDiscard('当前输入表有尚未保存的修改，导入会刷新表格并丢失这些修改，确定继续导入吗？')) return
  void uploadImport(file)
}
async function uploadImport(file: File) {
  const target = currentTable.value
  if (!target || !current.value) return
  const tableId = target.id
  const workspaceId = current.value.id
  const requestedPeriod = inputPeriod.value
  const workspaceToken = workspaceSeq
  importing.value = true
  inputMessage.value = ''
  try {
    const result = await api.importProjectInputFile(tableId, file)
    ElMessage.success('已导入 ' + result.rowCount + ' 行、' + result.updatedValues + ' 个字段值，期间 ' + result.periodFrom + (result.periodTo !== result.periodFrom ? ' 至 ' + result.periodTo : ''))
    if (workspaceToken !== workspaceSeq || current.value?.id !== workspaceId) return
    const detail = await api.workspace(workspaceId)
    if (workspaceToken !== workspaceSeq || current.value?.id !== workspaceId) return
    current.value = detail
    if (inputPeriod.value !== requestedPeriod) return
    await loadTables()
  } catch (e) {
    const message = e instanceof ApiError ? e.message : '导入失败'
    if (workspaceToken === workspaceSeq && current.value?.id === workspaceId) inputMessage.value = message
    ElMessage.error(message)
  } finally {
    importing.value = false
  }
}

function openWorkspaceDialog() {
  editingWorkspaceId.value = null
  Object.assign(workspaceForm, { code: '', name: '', description: '' })
  showWorkspaceDialog.value = true
}
function openEditWorkspace() {
  if (!current.value) return
  editingWorkspaceId.value = current.value.id
  Object.assign(workspaceForm, { code: current.value.code, name: current.value.name, description: current.value.description || '' })
  showWorkspaceDialog.value = true
}
async function deleteCurrentWorkspace() {
  if (!current.value || !isAdmin.value || current.value.code === 'default') return
  const target = current.value
  const counts = `表样 ${target.templates?.length || 0} 张、上下文 ${target.contextTemplates?.length || 0} 张、数据集 ${target.datasets?.length || 0} 个、手工输入表 ${target.inputTables?.length || 0} 张`
  try {
    const answer = await ElMessageBox.prompt(`将永久删除工作区《${target.name}》及其中${counts}、相关历史版本/运行记录、局部变量和成员关系，不可恢复。\n若其数据集或局部变量仍被其他工作区表样引用，系统会阻止删除并列明引用。\n请输入工作区名称确认：`, '删除项目工作区', { type: 'warning', confirmButtonText: '永久删除工作区', cancelButtonText: '取消', inputValidator: (value: string) => value === target.name || '输入的名称与当前工作区不一致' })
    if (answer.value !== target.name) return
    const result = await api.deleteWorkspace(target.id)
    ElMessage.success(`已删除工作区《${result.name}》及其资产`)
    const next = workspaces.value.find((w: any) => w.id !== target.id)
    current.value = null
    await router.replace('/workspaces')
    await loadWorkspaces(next?.id)
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e instanceof ApiError ? e.message : '删除工作区失败') }
}
async function createWorkspace() {
  saving.value = true
  try {
    const response = editingWorkspaceId.value ? await api.updateWorkspace(editingWorkspaceId.value, { ...workspaceForm }) : await api.createWorkspace({ ...workspaceForm })
    showWorkspaceDialog.value = false
    ElMessage.success(editingWorkspaceId.value ? '工作区名称与说明已更新' : '项目工作区已创建')
    await loadWorkspaces(response.workspace.id)
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '创建失败') } finally { saving.value = false }
}
async function addMember() {
  if (!current.value || !memberForm.username.trim()) return
  try {
    const response = await api.setWorkspaceMember(current.value.id, { ...memberForm })
    current.value = response.workspace
    memberForm.username = ''
    ElMessage.success('成员权限已保存')
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '保存成员失败') }
}
async function loadUsers(query = '') {
  if (!isAdmin.value) return
  userLoading.value = true
  try { userOptions.value = (await api.searchUsers(query)).items } catch { userOptions.value = [] } finally { userLoading.value = false }
}
async function removeMember(username: string) {
  try {
    const response = await api.removeWorkspaceMember(current.value.id, username)
    current.value = response.workspace
    ElMessage.success('已移除成员')
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '移除成员失败') }
}
function openTableDialog() {
  Object.assign(tableForm, { code: '', name: '', description: '', fields: [{ code: '', name: '', unit: '', format: 'number2' }] })
  showTableDialog.value = true
}
function addField() { tableForm.fields.push({ code: '', name: '', unit: '', format: 'number2' }) }
function removeField(i: number) { if (tableForm.fields.length > 1) tableForm.fields.splice(i, 1) }
async function createTable() {
  saving.value = true
  try {
    const response = await api.createProjectInputTable(current.value.id, { ...tableForm, fields: tableForm.fields.map((f: any) => ({ ...f })) })
    showTableDialog.value = false
    current.value = await api.workspace(current.value.id)
    await loadTables()
    chooseTable(response.table.id)
    tab.value = 'inputs'
    ElMessage.success('项目手工输入表已创建')
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '创建输入表失败') } finally { saving.value = false }
}
function openVariableDialog(variable?: any) {
  editingVariable.value = !!variable
  Object.assign(variableForm, variable
    ? { code: variable.code, name: variable.name, description: variable.description || '', expression: variable.expression, format: variable.format }
    : { code: '', name: '', description: '', expression: '', format: 'number2' })
  showVariableDialog.value = true
}
function appendInputReference(tableCode: string, fieldCode: string) {
  const token = `INPUT("${tableCode}", "${fieldCode}")`
  const currentExpr = String(variableForm.expression || '').trim()
  variableForm.expression = currentExpr ? `${currentExpr} + ${token}` : token
}
async function saveVariable() {
  saving.value = true
  try {
    const payload = { name: variableForm.name, description: variableForm.description, expression: variableForm.expression, format: variableForm.format }
    if (editingVariable.value) await api.updatePublicVariable(variableForm.code, payload)
    else await api.createPublicVariable({ ...payload, code: variableForm.code, workspaceId: current.value.id })
    showVariableDialog.value = false
    current.value = await api.workspace(current.value.id)
    ElMessage.success(editingVariable.value ? '项目变量已生成新版本' : '项目变量已创建')
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '保存项目变量失败') } finally { saving.value = false }
}
function inputTemplateUrl(id: number) { return api.projectInputTemplateUrl(id) }
function copyInputReference(tableCode: string, fieldCode: string) {
  const text = `INPUT("${tableCode}", "${fieldCode}")`
  if (typeof navigator !== 'undefined' && navigator.clipboard) navigator.clipboard.writeText(text)
  ElMessage.success(`已复制 ${text}`)
}
function switchTab(next: string) {
  if (next === tab.value) return
  if (tab.value === 'inputs' && next !== 'inputs' && !confirmDiscard('当前输入表有尚未保存的修改，离开后将丢失，确定继续吗？')) return
  tab.value = next
}
function applyRouteIntent() {
  const wantedTab = String(route.query.tab || '')
  if (['overview', 'datasets', 'inputs', 'variables'].includes(wantedTab)) tab.value = wantedTab as any
  if (wantedTab === 'inputs' && route.query.tableId) {
    const wantedId = Number(route.query.tableId)
    if (wantedId && tableDetails[wantedId]) { activeTableId.value = wantedId; syncInputValues() }
  }
}
function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (!inputDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}
onBeforeRouteLeave(() => confirmDiscard('当前项目输入有尚未保存的修改，离开后将丢失，确定离开吗？'))
onMounted(async () => {
  window.addEventListener('beforeunload', handleBeforeUnload)
  await loadWorkspaces()
  applyRouteIntent()
  loadUsers('')
})
onBeforeUnmount(() => window.removeEventListener('beforeunload', handleBeforeUnload))
watch(() => route.params.workspaceId, async (value) => {
  const id = Number(value)
  if (!id || current.value?.id === id) return
  const ok = await selectWorkspace(id, false)
  if (!ok && current.value) {
    await router.replace({ name: 'workspace-detail', params: { workspaceId: current.value.id } })
  }
})
</script>

<template>
  <div class="workspaces-page">
    <div class="ws-heading">
      <div><span class="eyebrow">PROJECT WORKSPACES</span><h1 class="page-title">项目工作区</h1><p>全局放连接、资金与收业主款等语义模型，项目放项目专用输入、变量与输出定义，表样只做展示与局部计算。</p></div>
      <div v-if="isAdmin" class="heading-actions"><el-button plain @click="openEditWorkspace"><el-icon><EditPen /></el-icon>编辑当前工作区</el-button><el-button v-if="current && current.code !== 'default'" type="danger" plain @click="deleteCurrentWorkspace"><el-icon><Delete /></el-icon>删除当前工作区</el-button><el-button type="primary" @click="openWorkspaceDialog"><el-icon><Plus /></el-icon>新建工作区</el-button></div>
    </div>
    <div v-if="error" class="ws-error">{{ error }}</div>
    <div class="ws-layout">
      <aside class="surface-card ws-side">
        <small>工作区</small>
        <button v-for="ws in workspaces" :key="ws.id" type="button" class="ws-item" :class="{ active: current?.id === ws.id }" @click="selectWorkspace(ws.id)">
          <span class="ws-avatar">{{ ws.name.slice(0, 1) }}</span>
          <div><strong>{{ ws.name }}</strong><small><code>{{ ws.code }}</code><b v-if="ws.isDefault">默认</b></small><p>{{ ws.templateCount }} 个表样 · {{ ws.inputTableCount }} 张输入表 · {{ ws.variableCount }} 个项目变量</p></div>
        </button>
        <p v-if="!workspaces.length && !loading" class="ws-empty">暂无可见工作区</p>
      </aside>
      <main v-if="current" class="ws-main">
        <section class="surface-card ws-banner">
          <div><span class="ws-code">{{ current.code }}</span><h2>{{ current.name }}</h2><p>{{ current.description || '暂无说明' }}</p></div>
          <div class="ws-banner-counts"><span><b>{{ current.templates.length + (current.contextTemplates?.length || 0) }}</b>表样</span><span><b>{{ current.inputTables.length }}</b>手工输入表</span><span><b>{{ current.variables.length }}</b>项目变量</span></div>
        </section>
        <nav class="ws-tabs"><button v-for="item in wsTabs" :key="item[0]" type="button" :class="{ active: tab === item[0] }" @click="switchTab(item[0])">{{ item[1] }}</button></nav>

        <section v-if="tab === 'overview'" class="ws-overview">
          <div class="surface-card ws-panel"><div class="ws-panel-head"><div><h3>本项目表样</h3><p>固定网格表样与上下文表样统一归属当前项目工作区管理；同一种资产目录、同一套草稿/发布/运行生命周期，按业务形态选择编辑模式。</p></div><el-button plain size="small" @click="router.push('/context-templates')"><el-icon><DataAnalysis /></el-icon>在表样工作台管理</el-button></div>
            <div class="ws-template-grid">
              <button v-for="t in current.templates" :key="'grid-' + t.code" type="button" class="ws-template-card" @click="router.push({ name: 'workspace-template-editor', params: { workspaceId: current.id, code: t.code } })"><span><el-icon><EditPen /></el-icon></span><div><strong>{{ t.name }}<em class="ws-engine-badge grid">固定网格</em></strong><small><code>{{ t.code }}</code> · 已发布 v{{ t.publishedVersion ?? '—' }}</small></div><el-icon><Coin /></el-icon></button>
              <button v-for="t in current.contextTemplates || []" :key="'context-' + t.code" type="button" class="ws-template-card ws-context-card" @click="router.push({ name: 'workspace-context-template', params: { workspaceId: current.id, code: t.code } })"><span><el-icon><DataAnalysis /></el-icon></span><div><strong>{{ t.name }}<em class="ws-engine-badge context">上下文</em></strong><small><code>{{ t.code }}</code> · 已发布 v{{ t.publishedVersion ?? '—' }} · Dataset {{ t.datasetCode }}</small></div><el-icon><Coin /></el-icon></button>
              <p v-if="!current.templates.length && !(current.contextTemplates || []).length" class="ws-empty">这个工作区还没有表样。请到表样工作台新建上下文表样，或使用固定网格版式。</p>
            </div>
          </div>
          <div class="surface-card ws-panel"><div class="ws-panel-head"><div><h3>成员与权限</h3><p>成员关系持久化在元数据库，按工作区隔离。系统管理员可访问全部工作区；工作区角色分为拥有者、编辑者和查看者，分别拥有管理、编辑和只读权限。</p></div></div>
            <div class="ws-members"><div v-for="m in current.members" :key="m.username" class="ws-member"><span><strong>{{ m.displayName || m.username }}</strong><small>{{ m.username }}</small></span><el-tag size="small" :type="m.role === 'owner' ? 'warning' : m.role === 'editor' ? 'primary' : 'info'">{{ m.roleLabel || workspaceRoleLabels[m.role] || m.role }}</el-tag><button v-if="isAdmin" type="button" title="移除成员" @click="removeMember(m.username)">×</button></div></div>
            <div v-if="isAdmin" class="ws-add-member"><el-select v-model="memberForm.username" filterable remote reserve-keyword :remote-method="loadUsers" :loading="userLoading" placeholder="搜索姓名或账号选择用户" no-data-text="未找到匹配用户" style="width:260px"><el-option v-for="u in userOptions" :key="u.username" :label="`${u.displayName}（${u.username}）`" :value="u.username"><div class="ws-user-option"><strong>{{ u.displayName }}</strong><span>{{ u.username }} · {{ u.systemRoleLabel }}</span></div></el-option></el-select><el-select v-model="memberForm.role" style="width:130px"><el-option label="拥有者" value="owner" /><el-option label="编辑者" value="editor" /><el-option label="查看者" value="viewer" /></el-select><el-button type="primary" plain :disabled="!memberForm.username" @click="addMember">添加 / 修改成员</el-button></div>
          </div>
        </section>

        <section v-else-if="tab === 'datasets'" class="ws-datasets">
          <div class="ws-section-actions"><p>归属于当前工作区的数据集，是上下文表样可直接读取的事实表；数据由手工录入或 Excel/CSV 导入直接进入平台。与「数据库连接」不同，这里管理和使用已成形的数据。</p><el-button v-if="canEdit" type="primary" plain @click="createDatasetHere"><el-icon><Plus /></el-icon>新建数据集</el-button></div>
          <div v-if="current.datasets?.length" class="ws-dataset-grid"><div v-for="d in current.datasets" :key="d.code" class="surface-card ws-dataset-card"><span class="ws-dataset-icon"><el-icon><Coin /></el-icon></span><div class="ws-dataset-copy"><strong>{{ d.name }}</strong><code>{{ d.code }}</code><p>{{ d.description || '未填写说明' }}</p><small>当前 v{{ d.currentVersion }} · {{ d.fieldCount }} 字段 · 主键 {{ d.primaryKey }}</small><div class="ws-dataset-actions"><el-button type="primary" plain size="small" @click="openDatasetEntry(d.code)">打开数据集</el-button><el-button v-if="canEdit" plain size="small" @click="openDatasetEntry(d.code, true)"><el-icon><EditPen /></el-icon>编辑字段/信息</el-button></div></div></div></div>
          <div v-else class="surface-card ws-panel ws-empty">当前工作区还没有专属数据集。{{ canEdit ? '点击右上角“新建数据集”，新数据会直接归属这里。' : '可由管理员或编辑用户在本工作区新建。' }}</div>
        </section>

        <section v-else-if="tab === 'inputs'" class="ws-inputs">
          <div class="ws-section-actions"><p>项目级输入表：同一项目下的多个表样共享同一份按期间手填的数据；也可用 Excel 批量导入。</p><el-button v-if="canEdit" type="primary" plain @click="openTableDialog"><el-icon><Plus /></el-icon>新建手工输入表</el-button></div>
          <div v-if="current.inputTables.length" class="ws-table-pills"><button v-for="t in current.inputTables" :key="t.id" type="button" :class="{ active: currentTable?.id === t.id }" @click="chooseTable(t.id)">{{ t.name }} <code>{{ t.code }}</code></button></div>
          <div v-if="currentTable" class="surface-card ws-panel ws-input-panel">
            <div class="ws-panel-head"><div><h3>数据录入 · {{ currentTable.name }} <code>{{ currentTable.code }}</code></h3><p>{{ currentTable.description || '按期间填写，公式用 INPUT("输入表编码", "字段编码") 引用。' }}</p></div><div class="ws-input-tools"><span v-if="inputDirty" class="ws-dirty-hint">● 有未保存修改</span><span>数据期间</span><el-select :model-value="inputPeriod" style="width:130px" @update:model-value="changeInputPeriod"><el-option v-for="p in periods" :key="p" :label="p" :value="p" /></el-select></div></div>
            <div v-if="currentTable.inheritedFromPeriod" class="ws-warning ws-inherited"><strong>本期尚未保存，已自动沿用 {{ currentTable.inheritedFromPeriod }} 的局部数据。</strong>可直接修改后保存为 {{ inputPeriod }} 的独立版本，不会改动上期。</div>
            <div class="ws-input-sheet"><table><thead><tr><th class="ws-input-row-label">填报项目</th><th class="ws-input-value-head">本期数值 <small>{{ inputPeriod }}</small></th></tr></thead><tbody><tr v-for="f in currentTable.fields" :key="f.code" class="ws-input-field-row"><td class="ws-input-row-label"><strong>{{ f.name }}</strong><code>{{ f.code }}</code><small v-if="f.unit">{{ f.unit }}</small></td><td class="ws-input-value-cell"><el-input v-model="inputValues[f.code]" :disabled="!canEdit" :placeholder="f.format === 'percent' ? '比例值，如 0.65 或 65%' : '请输入数值'"><template #prefix><span v-if="f.unit === '元'" class="input-currency-prefix">¥</span></template></el-input></td></tr></tbody></table></div>
            <div v-if="currentTable.missingKeys?.length" class="ws-warning">本期间还有 {{ currentTable.missingKeys.length }} 个字段未填：{{ currentTable.missingKeys.join('、') }}。引用它的公式会显示空值并提醒。</div>
            <div class="ws-input-footer"><el-button v-if="canEdit" type="primary" :loading="inputSaving" @click="saveInputs"><el-icon><EditPen /></el-icon>保存本期间手填值</el-button><label v-if="canEdit" class="ws-upload-btn" :class="{ disabled: importing || inputLoading }"><el-icon><UploadFilled /></el-icon>{{ importing ? '正在导入…' : '导入 Excel' }}<input type="file" accept=".xlsx" :disabled="importing || inputLoading" @change="onImportFile" /></label><span v-if="inputDirty" class="ws-dirty-hint">有未保存修改</span></div>
            <p v-if="inputMessage" class="ws-input-message">{{ inputMessage }}</p>
            <p class="ws-help">按期间填写项目专用手工字段。全局通用数据录入请使用左侧「数据来源 → 手工录入表」；本处仅保存本项目表样使用的补充假设。</p>
          </div>
          <p v-else-if="inputLoading" class="surface-card ws-panel ws-empty">正在加载输入表…</p>
          <p v-else-if="inputMessage" class="surface-card ws-panel ws-empty">{{ inputMessage }}</p>
          <p v-else class="surface-card ws-panel ws-empty">这个工作区还没有手工输入表。管理员或编辑用户可点右上角新建。</p>
        </section>

        <section v-else-if="tab === 'variables'" class="ws-variables">
          <div class="ws-section-actions"><p>项目变量只在本工作区可见，可按版本更新。可用 INPUT(...) 引用本项目手工输入表、BAL(...) 引用账簿、<code>&#123;&#123;code&#125;&#125;</code> 引用全局公共变量。</p><el-button v-if="canEdit" type="primary" plain @click="openVariableDialog()"><el-icon><Plus /></el-icon>新建项目变量</el-button></div>
          <div class="ws-var-grid"><div v-for="v in current.variables" :key="v.code" class="surface-card ws-var-card"><div><span class="tag-pill primary">项目变量</span><el-tag size="small">v{{ v.version }}</el-tag><button v-if="canEdit" type="button" class="ws-link-btn" @click="openVariableDialog(v)">编辑为新版本</button></div><h3>{{ v.name }} <code>{{ v.code }}</code></h3><p>{{ v.description }}</p><code class="ws-expr">{{ v.expression }}</code></div><p v-if="!current.variables.length" class="surface-card ws-panel ws-empty">还没有项目变量。可以先建一个引用手工输入字段的项目变量，再在表样中绑定或插入文字模板。</p></div>
          <div class="surface-card ws-panel"><h3>可引用的项目输入字段</h3><p class="ws-help">点击字段可复制对应的 INPUT(...) 表达式。当前示例期间 {{ inputPeriod }}，引用时会自动读取表样归属期间。</p><div class="ws-field-chips"><button v-for="f in fieldsByTable" :key="`${f.tableCode}.${f.code}`" type="button" @click="copyInputReference(f.tableCode, f.code)"><code>INPUT("{{ f.tableCode }}", "{{ f.code }}")</code><span>{{ f.tableName }} · {{ f.name }}</span></button><span v-if="!fieldsByTable.length" class="ws-empty">当前工作区还没有输入表字段。</span></div></div>
        </section>

        <section v-else class="ws-batches">
          <div class="surface-card ws-panel"><h3>Excel 导入批次</h3><p class="ws-help">每次从输入表上传成功都会留下文件名、期间范围、行数、导入人和时间；原始解析结果保存在批次 payload 中，同一项目下表样共享导入后的值。</p><el-table v-if="current.importBatches.length" :data="current.importBatches" size="small"><el-table-column prop="filename" label="文件" min-width="220" /><el-table-column prop="tableName" label="输入表" width="160" /><el-table-column label="期间" width="150"><template #default="scope">{{ scope.row.periodFrom }}<span v-if="scope.row.periodTo !== scope.row.periodFrom"> 至 {{ scope.row.periodTo }}</span></template></el-table-column><el-table-column prop="rowCount" label="行数" width="80" /><el-table-column prop="createdBy" label="导入人" width="110" /><el-table-column prop="createdAt" label="时间" width="220" /></el-table><p v-else class="ws-empty">暂无导入批次。请到「手工输入表」上传 Excel。</p></div>
        </section>
      </main>
    </div>

    <el-dialog v-model="showWorkspaceDialog" :title="editingWorkspaceId ? '编辑工作区' : '新建项目工作区'" width="500px"><el-form label-position="top"><el-form-item label="工作区编码（小写字母开头，仅字母数字下划线）"><el-input v-model="workspaceForm.code" :disabled="!!editingWorkspaceId" placeholder="例如 sales_ops" /><small class="ws-code-tip">{{ editingWorkspaceId ? '工作区编码创建后不可修改' : '小写字母开头，仅字母数字下划线' }}</small></el-form-item><el-form-item label="名称"><el-input v-model="workspaceForm.name" placeholder="例如 销售经营分析" /></el-form-item><el-form-item label="说明"><el-input v-model="workspaceForm.description" type="textarea" :rows="2" /></el-form-item></el-form><template #footer><el-button @click="showWorkspaceDialog=false">取消</el-button><el-button type="primary" :loading="saving" @click="createWorkspace">{{ editingWorkspaceId ? '保存修改' : '创建' }}</el-button></template></el-dialog>
    <el-dialog v-model="showTableDialog" title="新建项目手工输入表" width="760px"><el-form label-position="top"><div class="dialog-row"><el-form-item label="编码"><el-input v-model="tableForm.code" placeholder="receipt_metrics" /></el-form-item><el-form-item label="名称" style="flex:1"><el-input v-model="tableForm.name" placeholder="收款说明指标" /></el-form-item></div><el-form-item label="说明"><el-input v-model="tableForm.description" /></el-form-item><el-form-item label="字段（用户填值时看到名称，公式使用编码）"><div class="ws-field-editor"><div v-for="(f, i) in tableForm.fields" :key="i" class="ws-field-row"><el-input v-model="f.code" placeholder="字段编码" /><el-input v-model="f.name" placeholder="显示名称" style="flex:1.4" /><el-input v-model="f.unit" placeholder="单位" /><el-select v-model="f.format" style="width:120px"><el-option label="小数" value="number2" /><el-option label="百分比" value="percent" /><el-option label="整数" value="integer" /></el-select><button type="button" @click="removeField(i)">×</button></div><el-button size="small" @click="addField"><el-icon><Plus /></el-icon>添加字段</el-button></div></el-form-item></el-form><template #footer><el-button @click="showTableDialog=false">取消</el-button><el-button type="primary" :loading="saving" @click="createTable">创建输入表</el-button></template></el-dialog>
    <el-dialog v-model="showVariableDialog" :title="editingVariable ? '编辑项目变量 · 生成新版本' : '新建项目变量'" width="680px"><el-form label-position="top"><div class="dialog-row"><el-form-item label="编码"><el-input v-model="variableForm.code" :disabled="editingVariable" placeholder="pub_receipt_rate" /></el-form-item><el-form-item label="名称" style="flex:1"><el-input v-model="variableForm.name" placeholder="含预付收款比例" /></el-form-item><el-form-item label="展示格式"><el-select v-model="variableForm.format" style="width:130px"><el-option label="数值（两位小数）" value="number2" /><el-option label="百分比（两位小数）" value="percent" /><el-option label="整数" value="integer" /><el-option label="万元（两位小数）" value="wan" /></el-select></el-form-item></div><el-form-item label="表达式（受控数值公式）"><el-input v-model="variableForm.expression" type="textarea" :rows="3" placeholder='例如 INPUT("receipt_manual", "prepaid_collection_ratio")' /></el-form-item><div v-if="fieldsByTable.length" class="ws-var-helper"><small>插入本项目输入字段：</small><button v-for="f in fieldsByTable" :key="`${f.tableCode}.${f.code}`" type="button" @click="appendInputReference(f.tableCode, f.code)">{{ f.tableName }} · {{ f.name }}</button></div><el-form-item label="口径说明"><el-input v-model="variableForm.description" type="textarea" :rows="2" /></el-form-item></el-form><template #footer><el-button @click="showVariableDialog=false">取消</el-button><el-button type="primary" :loading="saving" @click="saveVariable">{{ editingVariable ? '保存为新版本' : '保存项目变量' }}</el-button></template></el-dialog>
  </div>
</template>

<style scoped>
.workspaces-page { max-width: 1420px; margin: 0 auto; }
.ws-heading { display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; margin-bottom: 18px; }
.eyebrow { color: #4b7aab; font-size: 10px; font-weight: 700; letter-spacing: 1.5px; }
.ws-heading h1 { margin: 5px 0 6px; }
.ws-heading p { margin: 0; color: #7388a1; font-size: 12px; }
.ws-error { margin-bottom: 12px; padding: 10px 14px; color: #a53e4c; background: #fff2f3; border: 1px solid #f3c7cd; border-radius: 8px; }
.ws-heading-actions { display: flex; align-items: center; gap: 8px; }
.ws-report-export { display: inline-flex; align-items: center; gap: 4px; height: 32px; padding: 0 12px; color: #1b5da9; font-size: 11px; font-weight: 600; text-decoration: none; background: #f0f7ff; border: 1px solid #c6def8; border-radius: 6px; }
.ws-report-export:hover { background: #e6f2ff; }
.ws-layout { display: grid; grid-template-columns: 285px minmax(0, 1fr); gap: 16px; align-items: start; }
.ws-side { padding: 13px 10px; }
.ws-side > small { display: block; margin: 2px 7px 8px; color: #8ea0b5; font-size: 10px; font-weight: 650; letter-spacing: .6px; }
.ws-item { display: flex; align-items: flex-start; gap: 9px; width: 100%; padding: 10px 8px; text-align: left; background: transparent; border: 1px solid transparent; border-radius: 9px; }
.ws-item:hover { background: #f5f9fe; }
.ws-item.active { background: #eef6ff; border-color: #cfe2f8; }
.ws-avatar { display: inline-flex; align-items: center; justify-content: center; width: 31px; height: 31px; color: #fff; font-size: 13px; font-weight: 650; background: linear-gradient(135deg, #226ccf, #4a9aee); border-radius: 8px; flex-shrink: 0; }
.ws-item > div { min-width: 0; }
.ws-item strong { display: block; color: #294966; font-size: 12px; }
.ws-item small { display: flex; align-items: center; gap: 5px; margin-top: 3px; color: #8195ad; font-size: 9px; }
.ws-item small code { color: #5e7c9e; }
.ws-item small b { padding: 1px 4px; color: #1a806b; font-size: 8px; background: #e8f8f2; border-radius: 3px; }
.ws-item p { margin: 4px 0 0; color: #92a3b7; font-size: 9px; }
.ws-main { min-width: 0; }
.ws-banner { display: flex; justify-content: space-between; align-items: center; gap: 20px; margin-bottom: 10px; padding: 17px 20px; }
.ws-code { padding: 2px 7px; color: #2e6cba; font-family: var(--font-number); font-size: 9px; background: #eaf4ff; border-radius: 4px; }
.ws-banner h2 { margin: 6px 0 4px; color: #203f62; font-size: 20px; }
.ws-banner p { margin: 0; color: #788da6; font-size: 11px; }
.ws-banner-counts { display: flex; gap: 8px; }
.ws-banner-counts span { display: flex; flex-direction: column; align-items: center; min-width: 68px; padding: 7px 9px; color: #8a9bb0; font-size: 9px; background: #f5f9fe; border-radius: 8px; }
.ws-banner-counts b { color: #2561a5; font-family: var(--font-number); font-size: 18px; line-height: 1.25; }
.ws-tabs { display: flex; gap: 4px; margin: 0 0 12px; padding: 4px; background: #edf3fa; border-radius: 9px; width: fit-content; }
.ws-tabs button { padding: 7px 17px; color: #6e87a3; font-size: 11px; font-weight: 550; background: transparent; border: 0; border-radius: 6px; }
  .ws-tabs button.active { color: #1f5eaa; font-weight: 650; background: #fff; box-shadow: 0 1px 4px rgba(32,84,133,.10); }
.ws-panel { padding: 16px 18px; }
.ws-overview { display: flex; flex-direction: column; gap: 12px; }
.ws-panel-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 11px; }
.ws-panel h3 { margin: 0; color: #2b4a69; font-size: 13px; }
.ws-panel h3 code { margin-left: 5px; color: #5e7e9f; font-family: var(--font-number); font-size: 10px; font-weight: 500; }
.ws-panel p { margin: 5px 0 0; color: #8799ae; font-size: 10px; line-height: 1.7; }
.ws-template-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.ws-template-card { display: flex; align-items: center; gap: 9px; padding: 11px 12px; text-align: left; background: #fbfdff; border: 1px solid #e0eaf5; border-radius: 8px; }
.ws-template-card:hover { background: #f3f9ff; border-color: #b8d4f5; }
.ws-template-card.ws-ledger-card { text-decoration: none; color: inherit; align-items: flex-start; }
.ws-template-card.ws-ledger-card strong { display: block; }
.ws-template-card.ws-ledger-card small + small { display: block; margin-top: 2px; color: #879bb2; font-size: 9px; line-height: 1.55; }
.ws-ledger-download { display: inline-flex; align-items: center; gap: 3px; margin-top: 4px; color: #1f67c4; font-size: 10px; font-weight: 600; text-decoration: none; }
.ws-ledger-edit { display: inline-flex; align-items: center; gap: 2px; margin-left: auto; padding: 3px 6px; color: #326ba8; font-size: 9.5px; background: #fff; border: 1px solid #cfe0f2; border-radius: 4px; flex-shrink: 0; }
.ws-ledger-builtin { flex-shrink: 0; padding: 3px 6px; color: #7b8fa6; font-size: 9px; font-style: normal; background: #f2f6fb; border-radius: 4px; }
.ws-template-card > span { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; color: #2370d2; background: #e9f3ff; border-radius: 7px; }
.ws-template-card > div { flex: 1; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.ws-template-card strong { color: #2a4b6b; font-size: 11.5px; }
.ws-template-card small { color: #899bb0; font-size: 9px; }
.ws-template-card > .el-icon { color: #a9bdd1; }
.ws-input-sheet{overflow:auto;max-height:590px;border:1px solid #dee8f2;border-radius:8px;background:#fff}.ws-input-sheet table{width:100%;border-collapse:collapse;font-size:12px}.ws-input-sheet th{position:sticky;top:0;z-index:1;padding:9px 13px;text-align:left;color:#3f6387;font-weight:600;background:#edf5fd;border-bottom:1px solid #d5e2ef}.ws-input-sheet th.ws-input-value-head small{margin-left:6px;color:#7d97b2;font-size:10px;font-weight:400}.ws-input-sheet td{padding:7px 13px;vertical-align:middle;border-bottom:1px solid #eaf0f6}.ws-input-sheet tr:last-child td{border-bottom:0}.ws-input-sheet .ws-input-row-label{width:38%;background:#f8fbfe;border-right:1px solid #e6eef6}.ws-input-row-label strong{display:inline;color:#315a82;font-size:12px;font-weight:600}.ws-input-row-label code{margin-left:7px;color:#4381c9;font-size:10px}.ws-input-row-label small{display:block;margin-top:3px;color:#91a5ba;font-size:10px}.ws-input-value-cell{padding-top:5px!important;padding-bottom:5px!important;background:#fff}.ws-input-value-cell .el-input{max-width:360px}.ws-input-sheet tbody tr:hover td{background:#f7fbff}.heading-actions{display:flex;align-items:center;gap:8px}.ws-code-tip{color:#8aa0b7;font-size:10px;line-height:1.5}.ws-members { display: flex; flex-wrap: wrap; gap: 6px; }
.ws-member { display: inline-flex; align-items: center; gap: 6px; padding: 4px 8px; color: #405f7e; font-size: 10px; background: #f5f9fd; border: 1px solid #e1eaf4; border-radius: 6px; }
.ws-member button { color: #b87884; font-size: 14px; line-height: 1; background: transparent; border: 0; }
.ws-add-member { display: flex; gap: 6px; margin-top: 12px; }
.ws-dataset-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:11px}.ws-dataset-card{display:flex;gap:12px;padding:16px;background:#fff;border:1px solid #dce8f4;border-radius:10px}.ws-dataset-icon{display:flex;align-items:center;justify-content:center;flex:none;width:36px;height:36px;color:#276ccf;background:#eaf4ff;border-radius:9px}.ws-dataset-copy{min-width:0;flex:1}.ws-dataset-copy strong{display:block;color:#294c70;font-size:13px}.ws-dataset-copy code{display:inline-block;margin-top:3px;color:#4c82c3;font-size:10.5px}.ws-dataset-copy p{margin:5px 0;color:#7c93ab;font-size:11px;line-height:1.7}.ws-dataset-copy small{color:#8ca2b9;font-size:10px}.ws-dataset-actions{display:flex;gap:7px;margin-top:10px}.ws-member > span { display: inline-flex; align-items: baseline; gap: 4px; }
.ws-member > span strong { color: #315374; font-weight: 600; }
.ws-member > span small { color: #8a9fb4; font-size: 9px; }
.ws-user-option { display: flex; align-items: center; justify-content: space-between; gap: 18px; }
.ws-user-option strong { color: #2d4f73; font-weight: 600; }
.ws-user-option span { color: #8398ae; font-size: 11px; }
.ws-empty { color: #91a3b7; font-size: 11px; }
.ws-section-actions { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 10px; }
.ws-section-actions p { margin: 0; color: #778da6; font-size: 10.5px; line-height: 1.75; }
.ws-table-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.ws-table-pills button { padding: 7px 11px; color: #55708e; font-size: 10.5px; background: #f8fbff; border: 1px solid #dce8f4; border-radius: 7px; }
.ws-table-pills button.active { color: #1c62b8; font-weight: 650; background: #edf6ff; border-color: #9dc6f6; }
.ws-table-pills code { margin-left: 5px; font-size: 9px; opacity: .7; }
.ws-input-tools { display: flex; align-items: center; gap: 7px; color: #8195ad; font-size: 10px; white-space: nowrap; }
.ws-input-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px 18px; }
.ws-input-field label { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; color: #395a79; font-size: 10.5px; font-weight: 600; }
.ws-input-field label code { color: #8195ad; font-family: var(--font-number); font-size: 8.5px; font-weight: 450; }
.ws-input-field label small { color: #97a7b9; font-size: 8.5px; font-weight: 450; }
.ws-warning { margin-top: 11px; padding: 8px 10px; color: #986017; font-size: 10px; background: #fff8e9; border: 1px solid #f1dab0; border-radius: 6px; }
.ws-inherited { margin-bottom: 10px; color: #205d9b; font-size: 11px; line-height: 1.65; background: #eef7ff; border-color: #c8e0f8; }
.ws-inherited strong { color: #155291; font-weight: 650; }
.ws-input-footer { display: flex; align-items: center; flex-wrap: wrap; gap: 9px; margin-top: 14px; }
.ws-download, .ws-upload-btn { display: inline-flex; align-items: center; gap: 4px; height: 30px; padding: 0 11px; color: #346ca9; font-size: 10.5px; font-weight: 550; background: #f4f9ff; border: 1px solid #d2e3f6; border-radius: 6px; cursor: pointer; }
.ws-upload-btn { color: #fff; background: #3d8ddd; border-color: #3d8ddd; }
.ws-upload-btn.disabled { opacity: .55; pointer-events: none; }
.ws-upload-btn input { display: none; }
.ws-input-message { padding: 7px 9px; color: #a54d4d; font-size: 10px; background: #fff4f4; border-radius: 5px; }
.ws-help { color: #8c9eb1 !important; font-size: 9.5px !important; }
.ws-var-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 11px; }
.ws-var-card { padding: 13px 14px; }
.ws-var-card > div { display: flex; align-items: center; gap: 5px; margin-bottom: 7px; }
.ws-var-card h3 { font-size: 12px; }
.ws-var-card p { margin-bottom: 7px; }
.ws-expr { display: block; padding: 7px 8px; color: #3d5680; font-family: "Cascadia Code", Consolas, monospace; font-size: 10px; line-height: 1.65; word-break: break-all; background: #f3f7fd; border-radius: 5px; }
.ws-link-btn { margin-left: auto; padding: 0; color: #2470ce; font-size: 9.5px; background: transparent; border: 0; }
.ws-field-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
.ws-field-chips button { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; padding: 6px 8px; text-align: left; background: #f6faff; border: 1px solid #dceaf8; border-radius: 6px; }
.ws-field-chips code { color: #2861a5; font-family: var(--font-number); font-size: 9px; }
.ws-field-chips span { color: #8196ae; font-size: 8.5px; }
.ws-empty { padding: 15px; text-align: center; }
.ws-batches .ws-panel { padding: 16px; }
.dialog-row { display: flex; align-items: flex-start; gap: 12px; }
.dialog-row .el-form-item { flex: 1; }
.ws-field-editor { display: flex; flex-direction: column; gap: 6px; width: 100%; }
.ws-field-row { display: flex; align-items: center; gap: 5px; }
.ws-field-row > button { color: #ad6471; font-size: 17px; background: transparent; border: 0; }
.ws-var-helper { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin: -6px 0 12px; }
.ws-var-helper small { color: #899db4; font-size: 9.5px; }
.ws-var-helper button { padding: 3px 7px; color: #2865ab; font-size: 9px; background: #eef6ff; border: 1px solid #cfe3fa; border-radius: 4px; }
@media (max-width: 1180px) { .ws-layout { grid-template-columns: 235px minmax(0, 1fr); } .ws-input-grid, .ws-var-grid { grid-template-columns: 1fr; } .ws-banner { flex-direction: column; align-items: flex-start; } }
.ws-template-card strong { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.ws-engine-badge { display: inline-flex; align-items: center; padding: 1px 5px; font-size: 8.5px; font-style: normal; font-weight: 600; line-height: 1.5; border-radius: 4px; white-space: nowrap; }
.ws-engine-badge.grid { color: #516e90; background: #edf3fa; border: 1px solid #dbe7f3; }
.ws-engine-badge.context { color: #186a62; background: #e7f8f3; border: 1px solid #c8ebe0; }
.ws-context-card > span { color: #16796e; background: #e8f8f4; }
.ws-dirty-hint { color: #b26b1c; font-size: 10.5px; font-weight: 600; }
@media (max-width: 900px) {
  .ws-layout { grid-template-columns: 1fr; }
  .ws-heading { flex-direction: column; align-items: flex-start; }
  .heading-actions { flex-wrap: wrap; }
  .ws-banner { flex-direction: column; align-items: flex-start; }
  .ws-banner-counts { flex-wrap: wrap; }
  .ws-tabs { width: 100%; overflow-x: auto; }
  .ws-tabs button { flex: 1 0 auto; padding: 7px 10px; }
  .ws-panel-head { flex-direction: column; }
  .ws-input-tools { flex-wrap: wrap; white-space: normal; }
  .ws-input-sheet { overflow-x: auto; }
  .ws-var-grid, .ws-dataset-grid, .ws-template-grid { grid-template-columns: 1fr; }
  .dialog-row { flex-direction: column; }
  .ws-add-member { flex-wrap: wrap; }
}
</style>
