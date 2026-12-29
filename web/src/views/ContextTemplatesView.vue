<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, CircleCheck, Coin, DataAnalysis, Document, Download, EditPen, Plus, RefreshRight, Tickets, View } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { auth } from '../auth'
import { currentPeriod, fmtShortDateTime, periodText } from '../format'
import { buildPreviewKey, isPreviewStale, pickResultRegionId } from '../composables/previewState'

const route = useRoute()
const router = useRouter()
const isAdmin = computed(() => ['admin', 'editor'].includes(String(auth.state.user?.role || '')))
const isPlatformAdmin = computed(() => auth.state.user?.role === 'admin')
const scopedWorkspaceId = computed(() => Number(route.params.workspaceId) || null)
const scopedWorkspaceName = ref('')
const templates = ref<any[]>([])
const gridTemplates = ref<any[]>([])
const workspaceChoices = ref<any[]>([])
const typeFilter = ref<'all' | 'context' | 'grid'>('all')
const workspaceFilter = ref<number | ''>('')
const keyword = ref('')
const detail = ref<any>(null)
const preview = ref<any>(null)
const previewedKey = ref<string | null>(null)
const selectedRegionId = ref('')
const runs = ref<any[]>([])
const loading = ref(true)
const busy = ref<'' | 'preview' | 'run' | 'export'>('')
const error = ref('')
const period = ref('')
const parameters = reactive<Record<string, string>>({})

const params = computed<any[]>(() => detail.value?.draft?.parameters || [])
const regionIds = computed<string[]>(() => Object.keys(preview.value?.regions || {}))
const region = computed<any>(() => {
  if (!preview.value) return null
  const regions = preview.value.regions || {}
  const id = selectedRegionId.value && regions[selectedRegionId.value] ? selectedRegionId.value : regionIds.value[0]
  const entry = id ? regions[id] : null
  return entry ? { id, ...entry } : { id: id || '', columns: [], rows: [], rowCount: 0, scopeRowCount: 0 }
})
const visibleColumns = computed<any[]>(() => (region.value?.columns || []).filter((c: any) => c.export !== false))
const isOfficial = computed(() => preview.value?.mode === 'official')
const currentPreviewKey = computed(() => buildPreviewKey({
  period: period.value,
  parameters: { ...parameters },
  specFingerprint: JSON.stringify(detail.value?.draft || {}),
  extra: { template: detail.value?.template?.code || '', draftRevision: detail.value?.draftRevision ?? null },
}))
const previewStale = computed(() => isPreviewStale(!!preview.value, previewedKey.value, currentPreviewKey.value))
// 后端导出仅支持 spec.export.region（默认第一个区）；控制区切换不修改只读草稿，但明确提示导出目标区。
const exportRegionId = computed(() => {
  const preferred = detail.value?.draft?.export?.region || ''
  const regions = preview.value?.regions || {}
  if (preferred && (Object.keys(regions).length ? regions[preferred] : true)) return preferred
  return regionIds.value[0] || detail.value?.draft?.repeatRegions?.[0]?.id || ''
})
const exportRegionMismatch = computed(() => !!region.value?.id && !!exportRegionId.value && region.value.id !== exportRegionId.value)
const workspaceOptions = computed(() => {
  const seen = new Map<string, { id: number | string; name: string }>()
  for (const item of [...templates.value, ...gridTemplates.value]) {
    const id = item.workspaceId ?? ''
    if (!seen.has(String(id))) seen.set(String(id), { id, name: workspaceChoices.value.find((w: any) => w.id === item.workspaceId)?.name || `工作区 #${id || '未分组'}` })
  }
  return [...seen.values()].sort((a, b) => String(a.name).localeCompare(String(b.name), 'zh-CN'))
})
function matchesFilters(item: any): boolean {
  if (!scopedWorkspaceId.value) {
    if (typeFilter.value !== 'all' && item.engine !== typeFilter.value) return false
    if (workspaceFilter.value !== '' && Number(item.workspaceId) !== Number(workspaceFilter.value)) return false
    const needle = keyword.value.trim().toLowerCase()
    if (needle && !`${item.name} ${item.code} ${item.description || ''}`.toLowerCase().includes(needle)) return false
  } else if (keyword.value.trim()) {
    const needle = keyword.value.trim().toLowerCase()
    if (!`${item.name} ${item.code} ${item.description || ''}`.toLowerCase().includes(needle)) return false
  }
  return true
}
const visibleContext = computed(() => templates.value.filter(matchesFilters))
const visibleGrid = computed(() => scopedWorkspaceId.value ? [] : gridTemplates.value.filter(matchesFilters))
const visibleCount = computed(() => visibleContext.value.length + visibleGrid.value.length)
const totalCount = computed(() => (scopedWorkspaceId.value ? templates.value.length : templates.value.length + gridTemplates.value.length))
const filterActive = computed(() => typeFilter.value !== 'all' || workspaceFilter.value !== '' || !!keyword.value.trim())
function resetFilters() { typeFilter.value = 'all'; workspaceFilter.value = ''; keyword.value = '' }

async function loadList() {
  loading.value = true; error.value = ''
  try {
    const assets = (await api.templateAssets()).items
    if (!scopedWorkspaceId.value) workspaceChoices.value = (await api.workspaces()).items
    templates.value = assets.filter((item: any) => item.engine === 'context' && (!scopedWorkspaceId.value || item.workspaceId === scopedWorkspaceId.value))
    gridTemplates.value = scopedWorkspaceId.value ? [] : assets.filter((item: any) => item.engine === 'grid')
    if (scopedWorkspaceId.value) {
      try { scopedWorkspaceName.value = (await api.workspace(scopedWorkspaceId.value)).name } catch { scopedWorkspaceName.value = '' }
    }
    const wanted = String(route.params.code || route.query.code || templates.value[0]?.code || '')
    if (wanted) await select(wanted)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '加载上下文表样失败' } finally { loading.value = false }
}
async function select(code: string) {
  if (!code) return
  error.value = ''; preview.value = null; previewedKey.value = null; selectedRegionId.value = ''
  try {
    detail.value = await api.contextTemplate(code)
    period.value = detail.value.periods?.includes(currentPeriod()) ? currentPeriod() : (detail.value.periods?.[0] || currentPeriod())
    Object.keys(parameters).forEach((key) => delete parameters[key])
    for (const item of detail.value.draft.parameters || []) parameters[item.code] = item.default ?? ''
    runs.value = (await api.contextRuns(code)).items
    if (scopedWorkspaceId.value) await router.replace({ name: 'workspace-context-template', params: { workspaceId: scopedWorkspaceId.value, code } })
    else await router.replace({ query: { ...route.query, code } })
  } catch (e) { error.value = e instanceof ApiError ? e.message : '读取表样失败' }
}
async function runPreview() {
  if (!detail.value) return
  // 把计算时的期间/参数/草稿修订一起固化进 key；之后任何控件变化都会使结果失效。
  const requestKey = currentPreviewKey.value
  const requestPeriod = period.value
  const requestParameters = { ...parameters }
  busy.value = 'preview'; error.value = ''
  try {
    const result = await api.previewContext(detail.value.template.code, { period: requestPeriod, parameters: requestParameters })
    preview.value = result
    previewedKey.value = requestKey
    selectedRegionId.value = pickResultRegionId(result.regions, detail.value?.draft?.export?.region)
    ElMessage.success(`已按 Dataset v${result.datasetVersion} 现场计算`)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '预览失败' } finally { busy.value = '' }
}
async function generateOfficial() {
  if (!detail.value) return
  busy.value = 'run'; error.value = ''
  const requestKey = currentPreviewKey.value
  const requestPeriod = period.value
  const requestParameters = { ...parameters }
  try {
    const response = await api.runContext(detail.value.template.code, requestPeriod, requestParameters)
    preview.value = response.result
    previewedKey.value = requestKey
    selectedRegionId.value = pickResultRegionId(response.result.regions, detail.value?.draft?.export?.region)
    runs.value = (await api.contextRuns(detail.value.template.code)).items
    ElMessage.success(`正式结果快照已保存 · Dataset v${response.result.datasetVersion}`)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '生成失败' } finally { busy.value = '' }
}
async function openRun(run: any) {
  try {
    const payload = await api.contextRunResult(run.id)
    const result = payload.result
    preview.value = result
    period.value = result.period
    // 把参数控件同步为快照实际使用值，然后以当前控件重新绑定 key；再改任一控件仍会失效。
    const snapshotParameters = result.parameters || {}
    Object.keys(parameters).forEach((key) => delete parameters[key])
    for (const item of params.value) {
      const value = snapshotParameters[item.code]
      parameters[item.code] = value === undefined || value === null ? String(item.default ?? '') : String(value)
    }
    selectedRegionId.value = pickResultRegionId(result.regions, detail.value?.draft?.export?.region)
    previewedKey.value = currentPreviewKey.value
    ElMessage.success(`正在查看快照 ${run.id}`)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '读取快照失败' }
}
async function exportExcel() {
  if (!detail.value) return
  if (previewStale.value) { ElMessage.warning('预览已失效：报告期间或参数已变化，请重新预览后再导出'); return }
  busy.value = 'export'; error.value = ''
  try {
    const payload: any = { period: period.value, parameters: { ...parameters } }
    // 只有与当前 key 匹配的正式预览才允许携带 runId，避免旧快照被当成新期间结果导出。
    if (preview.value?.mode === 'official' && preview.value?.runId && !previewStale.value) payload.runId = preview.value.runId
    const { blob, filename } = await api.downloadContextExcel(detail.value.template.code, payload)
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename; document.body.appendChild(anchor); anchor.click(); anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    ElMessage.success(`已导出 ${filename}`)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '导出失败' } finally { busy.value = '' }
}
function display(value: any, fmt: string) {
  if (value === null || value === undefined || value === '') return '—'
  if (fmt === 'percent') { const n = Number(value); return `${(n * 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%` }
  if (fmt === 'number2') { const n = Number(value); return Number.isFinite(n) ? n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : String(value) }
  if (fmt === 'integer') { const n = Number(value); return Number.isFinite(n) ? n.toLocaleString('en-US') : String(value) }
  return String(value)
}
function editRules() {
  const code = detail.value?.template?.code
  if (!code) return
  if (scopedWorkspaceId.value) router.push({ name: 'workspace-context-template-edit', params: { workspaceId: scopedWorkspaceId.value, code } })
  else router.push(`/context-templates/${code}/edit`)
}
async function deleteContextTemplate() {
  const code = detail.value?.template?.code
  const name = detail.value?.template?.name || code
  if (!code || !isPlatformAdmin.value) return
  try {
    const answer = await ElMessageBox.prompt(
      `将永久删除上下文表样《${name}》（${code}）。其草稿、所有已发布版本、正式运行记录与结果快照都会一并删除，且不可恢复；Dataset 和事实数据不受影响。请输入表样编码确认：`,
      '删除上下文表样',
      { type: 'warning', confirmButtonText: '永久删除', cancelButtonText: '取消', inputPlaceholder: code, inputValidator: (value: string) => value === code || '输入的编码与当前表样不一致' },
    )
    if (answer.value !== code) return
    const result = await api.deleteContextTemplate(code)
    ElMessage.success(`已删除《${result.name}》（${result.deletedVersions} 个历史版本、${result.deletedRuns} 条运行记录）`)
    detail.value = null; preview.value = null; previewedKey.value = null; selectedRegionId.value = ''; runs.value = []
    if (scopedWorkspaceId.value) await router.push({ name: 'workspace-detail', params: { workspaceId: scopedWorkspaceId.value } })
    else await loadList()
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    ElMessage.error(error instanceof ApiError ? error.message : '删除上下文表样失败')
  }
}
watch(() => route.query.code, (code) => { if (code && code !== detail.value?.template?.code) select(String(code)) })
watch([typeFilter, workspaceFilter, keyword], () => {
  if (scopedWorkspaceId.value) return
  const codes = visibleContext.value.map((item: any) => item.code)
  if (!codes.length) { detail.value = null; preview.value = null; previewedKey.value = null; selectedRegionId.value = ''; runs.value = []; return }
  if (!codes.includes(detail.value?.template?.code)) select(codes[0])
})
onMounted(loadList)
</script>

<template>
  <div class="ctx-page page-wrap">
    <div class="ctx-heading">
      <div class="ctx-heading-main">
        <button v-if="scopedWorkspaceId" type="button" class="ctx-back" @click="router.push({ name: 'workspace-detail', params: { workspaceId: scopedWorkspaceId } })"><el-icon><ArrowLeft /></el-icon>返回{{ scopedWorkspaceName || '项目工作区' }}</button>
        <div class="page-kicker">CONTEXT TEMPLATE STUDIO</div>
        <h1 class="page-title">{{ scopedWorkspaceId ? `${scopedWorkspaceName || '项目工作区'} · 上下文表样` : '表样工作台' }}</h1>
        <p class="page-desc">{{ scopedWorkspaceId ? '上下文表样与固定表样使用同一套项目工作区设计语言：左返回、右状态，预览、编辑、发布与导出集中在表样内完成。' : '统一管理所有表样资产与发布/运行生命周期。数据集持续增长、需要重复行与上下文取数时用「上下文表样」；复杂合并单元格、固定财务版式与逐格手填仍用「固定网格表样」。两者不是两套产品，而是同一资产目录下的两种编辑模式。' }}</p>
      </div>
      <div v-if="!scopedWorkspaceId" class="heading-actions"><el-tag type="success" effect="light">一个资产入口 · 两种布局引擎</el-tag><el-button v-if="isAdmin" type="primary" @click="router.push('/context-templates/new')"><el-icon><Plus /></el-icon>新建上下文表样</el-button></div>
    </div>
    <div v-if="!scopedWorkspaceId" class="asset-filters surface-card">
      <div class="filter-title"><el-icon><DataAnalysis /></el-icon><strong>筛选表样</strong></div>
      <div class="type-tabs" role="group" aria-label="按表样类型筛选">
        <button type="button" :class="{ active: typeFilter === 'all' }" @click="typeFilter = 'all'">全部 <em>{{ totalCount }}</em></button>
        <button type="button" :class="{ active: typeFilter === 'context' }" @click="typeFilter = 'context'">上下文 <em>{{ templates.length }}</em></button>
        <button type="button" :class="{ active: typeFilter === 'grid' }" @click="typeFilter = 'grid'">固定网格 <em>{{ gridTemplates.length }}</em></button>
      </div>
      <el-select v-model="workspaceFilter" aria-label="按工作区筛选" style="width: 190px" size="small"><el-option label="全部工作区" value="" /><el-option v-for="w in workspaceOptions" :key="w.id" :label="w.name" :value="w.id" /></el-select>
      <el-input v-model="keyword" clearable size="small" placeholder="搜索表名、编码或说明" aria-label="搜索表样" style="width: 240px" />
      <span class="filter-result">显示 <b>{{ visibleCount }}</b> / {{ totalCount }} 张</span>
      <button v-if="filterActive" type="button" class="filter-clear" @click="resetFilters">清除筛选</button>
    </div>
    <div v-if="error" class="ctx-error"><el-icon><Document /></el-icon><span>{{ error }}</span></div>
    <div v-if="loading" class="surface-card ctx-loading">正在加载数据集与上下文表样…</div>
    <div v-else class="ctx-layout">
      <aside class="surface-card ctx-list">
        <div class="list-title"><el-icon><DataAnalysis /></el-icon><strong>{{ scopedWorkspaceId ? '本项目上下文表样' : '上下文表样 · 重复区模式' }}</strong><span>{{ visibleContext.length }}</span></div>
        <button v-for="item in visibleContext" :key="item.code" type="button" class="ctx-card" :class="{ active: detail?.template?.code === item.code }" @click="select(item.code)">
          <span class="card-icon"><el-icon><Tickets /></el-icon></span>
          <span class="card-body"><strong>{{ item.name }}</strong><code>{{ item.code }}</code><small>已发布 v{{ item.publishedVersion || '—' }} · {{ item.datasetCode }}</small></span>
        </button>
        <template v-if="!scopedWorkspaceId"><div class="list-divider"></div>
        <div class="list-title grid-title"><el-icon><EditPen /></el-icon><strong>固定网格表样 · 版式模式</strong><span>{{ visibleGrid.length }}</span></div>
        <button v-for="item in visibleGrid" :key="item.code" type="button" class="ctx-card grid-card" @click="router.push(item.route)">
          <span class="card-icon"><el-icon><EditPen /></el-icon></span>
          <span class="card-body"><strong>{{ item.name }}</strong><code>{{ item.code }}</code><small>已发布 v{{ item.publishedVersion || '—' }} · 精细网格 / 手填 / 公式 / 文字</small></span>
        </button>
        <div v-if="!visibleCount" class="filter-empty">没有符合条件的表样，试试切换类型或清除搜索关键词。</div><div class="mode-note"><strong>何时用哪种？</strong><p>会随事实增加行、按发票号/月份取数、做跨行累计 → 上下文表样。主要是固定版面、合并格、手填参数和逐格公式 → 固定网格表样。</p></div></template>
      </aside>
      <main v-if="detail" class="ctx-main">
        <section class="surface-card ctx-command">
          <div class="title-row"><div><span class="eyebrow">上下文表样 · 重复区 + 上下文绑定</span><h2>{{ detail.template.name }}</h2><p>{{ detail.template.description }}</p></div><div class="title-actions"><el-button v-if="isAdmin" type="primary" plain @click="editRules"><el-icon><EditPen /></el-icon>编辑字段计算规则</el-button><el-button v-if="isPlatformAdmin" type="danger" plain @click="deleteContextTemplate">删除表样</el-button><div class="state-box" :class="{ live: detail.publishedVersion }"><span class="state-icon"><el-icon><CircleCheck v-if="detail.publishedVersion" /><EditPen v-else /></el-icon></span><div class="state-copy"><small>发布状态</small><strong>{{ detail.publishedVersion ? `已发布 v${detail.publishedVersion}` : '尚未发布' }}</strong></div><i class="state-divider"></i><div class="state-copy"><small>草稿修订</small><strong>r{{ detail.draftRevision }}<template v-if="detail.draftUpdatedBy"> · {{ detail.draftUpdatedBy }}</template></strong></div></div></div></div>
          <div class="command-row">
            <label class="period-select"><span>报告期间</span><el-select v-model="period" style="width: 140px" size="small" :disabled="busy !== ''"><el-option v-for="p in detail.periods" :key="p" :label="periodText(p)" :value="p" /></el-select></label>
            <label v-for="p in params" :key="p.code" class="param-input"><span>{{ p.label || p.code }}<em v-if="p.required">*</em></span><el-input v-model="parameters[p.code]" size="small" clearable placeholder="输入业务键，例如发票号" style="width: 215px" :disabled="busy !== ''" /></label>
            <span class="flex-gap"></span>
            <el-button type="primary" :loading="busy === 'preview'" :disabled="busy !== ''" @click="runPreview"><el-icon><View /></el-icon>预览结果</el-button>
            <el-button plain :loading="busy === 'run'" :disabled="busy !== '' || !detail.publishedVersion" @click="generateOfficial"><el-icon><CircleCheck /></el-icon>生成正式快照</el-button>
            <el-button plain :loading="busy === 'export'" :disabled="busy !== '' || previewStale" @click="exportExcel"><el-icon><Download /></el-icon>导出 Excel</el-button>
          </div>
        </section>
        <div v-if="preview && previewStale" class="ctx-stale">
          <strong>预览已失效</strong>
          <span>当前报告期间、参数或表样修订已与预览计算时不一致；旧结果仅供对照，不能用于导出。请重新点击「预览结果」。</span>
        </div>
        <div v-if="!preview" class="surface-card ctx-empty"><el-icon :size="30"><RefreshRight /></el-icon><strong>选择期间后预览结果</strong><span>系统会读取 {{ detail.datasetCode }}，按重复区规则生成行集，并在完整数据范围上计算行内公式、期间度量与有序累计。</span></div>
        <template v-else>
          <div class="metric-strip" :class="{ stale: previewStale }">
            <div class="metric"><small>Dataset</small><strong>{{ preview.datasetCode }}</strong><span>固定版本 v{{ preview.datasetVersion }}</span></div>
            <div class="metric"><small>读取事实行</small><strong>{{ preview.regions[region.id]?.scopeRowCount }}</strong><span>截止 {{ preview.period || period }} 月末</span></div>
            <div class="metric"><small>本次输出行</small><strong>{{ region.rowCount }}</strong><span>{{ region.id }} 重复区</span></div>
            <div class="metric"><small>结果状态</small><strong>{{ isOfficial ? `正式 v${preview.templateVersion}` : '草稿预览' }}</strong><span>{{ isOfficial ? preview.runId : '不固化快照' }}</span></div>
          </div>
          <div class="pipeline"><span v-for="(step, i) in preview.pipeline || []" :key="i"><i>{{ i + 1 }}</i><b>{{ step.step }}</b>{{ step.detail }}</span></div>
          <div v-if="preview.warnings?.length" class="ctx-warning"><el-icon><Document /></el-icon>{{ preview.warnings[0] }}</div>
          <section v-if="preview.lookupCells?.length" class="surface-card lookup-card">
            <div class="section-head"><h3>LOOKUP · 手填特征取指定行</h3><span>参数：{{ preview.parameters?.invoice_no || '—' }}</span></div>
            <div class="lookup-grid"><div v-for="cell in preview.lookupCells" :key="cell.code" class="lookup-item"><small>{{ cell.header }}</small><strong>{{ cell.found ? display(cell.value, cell.format) : '未找到' }}</strong><code>{{ cell.code }}</code></div></div>
          </section>
          <section class="surface-card table-card" :class="{ stale: previewStale }">
            <div class="section-head"><div><h3>重复区 <code>{{ region.id }}</code></h3><p>显示列 {{ visibleColumns.length }} 个（辅助计算列已隐藏）；累计和余额由 Dataset 上显式排序/分区计算。</p></div><span v-if="isOfficial" class="snapshot-tag">不可变快照 · {{ fmtShortDateTime(preview.finishedAt) }}</span></div>
            <div class="region-bar">
              <span class="region-bar-label">全部重复区（{{ regionIds.length }}）</span>
              <button v-for="id in regionIds" :key="id" type="button" class="region-tab" :class="{ active: id === region.id }" @click="selectedRegionId = id"><strong>{{ id }}</strong><em>{{ preview.regions[id]?.rowCount ?? 0 }} 行</em></button>
              <span class="region-target" :class="{ warn: exportRegionMismatch }">导出目标区：{{ exportRegionId || '—' }}{{ exportRegionMismatch ? '（与当前查看区不同；导出仍按草稿设定，请切换回导出目标区或到编辑器修改）' : '（与预览一致）' }}</span>
            </div>
            <div class="table-scroll"><table class="ctx-table"><thead><tr><th class="idx">#</th><th v-for="col in visibleColumns" :key="col.code">{{ col.header }}</th></tr></thead><tbody><tr v-for="(row, i) in region.rows" :key="i"><td class="idx">{{ i + 1 }}</td><td v-for="col in visibleColumns" :key="col.code" :class="{ num: ['number2','integer','percent'].includes(col.format || 'number2') }">{{ display(row[col.code], col.format || 'number2') }}</td></tr><tr v-if="!region.rows.length"><td :colspan="visibleColumns.length + 1" class="empty-row">当前期间/参数下没有匹配行。请检查发票号或报告期间。</td></tr></tbody></table></div>
          </section>
        </template>
        <section class="surface-card run-card">
          <div class="section-head"><div><h3>正式结果历史</h3><p>每次正式生成固定模板版本、Dataset 版本与参数；后续导入/修订不会改变旧快照。</p></div><span>{{ runs.length }} 条</span></div>
          <div v-if="!runs.length" class="run-empty">还没有正式结果。</div>
          <button v-for="run in runs.slice(0, 6)" :key="run.id" type="button" class="run-row" :disabled="!run.hasSnapshot" @click="openRun(run)"><span class="run-id">{{ run.id }}</span><span>{{ periodText(run.period) }}</span><span>模板 v{{ run.templateVersion }} · Dataset v{{ run.datasetVersion }}</span><el-tag size="small" :type="run.status === 'success' ? 'success' : 'danger'">{{ run.status }}</el-tag><span class="run-by">{{ run.createdBy }} · {{ fmtShortDateTime(run.finishedAt || run.startedAt) }}</span></button>
        </section>
      </main>
      <div v-else class="surface-card ctx-empty"><strong>{{ templates.length ? (visibleCount ? '请选择左侧一张上下文表样' : '当前筛选没有可预览的上下文表样') : '请选择左侧一张上下文表样' }}</strong><span v-if="visibleCount && !visibleContext.length">左侧仍有固定网格表样，点击即可进入对应设计器。</span></div>
    </div>
  </div>
</template>

<style scoped>
.ctx-page{max-width:1640px;margin:0 auto}.ctx-error{display:flex;align-items:center;gap:7px;margin-bottom:12px;padding:10px 13px;color:#9b3f4b;background:#fff3f4;border:1px solid #f1c5cc;border-radius:8px;font-size:12px}.ctx-loading,.ctx-empty{padding:48px 24px;text-align:center;color:#7f95ae;font-size:12px}.ctx-empty{display:flex;flex-direction:column;align-items:center;gap:8px}.ctx-empty strong{color:#365a7c;font-size:14px}.ctx-layout{display:grid;grid-template-columns:285px minmax(0,1fr);gap:14px;align-items:start}.ctx-list{padding:12px;position:sticky;top:132px}.list-title{display:flex;align-items:center;gap:6px;padding:3px 4px 10px;color:#315a82;font-size:12.5px}.list-title span{margin-left:auto;padding:1px 6px;color:#507ba6;font-size:10px;background:#eaf3fc;border-radius:8px}.ctx-card{display:flex;width:100%;gap:9px;padding:10px 8px;margin-bottom:7px;text-align:left;background:#fff;border:1px solid #e3ecf5;border-radius:9px;cursor:pointer;transition:all .15s}.ctx-card:hover{border-color:#a9caf4;background:#f8fbff}.ctx-card.active{border-color:#6ca5ee;background:#eff7ff;box-shadow:0 0 0 2px rgba(55,126,226,.08)}.card-icon{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;margin-top:2px;color:#2a70d4;background:#e6f1ff;border-radius:7px;flex-shrink:0}.card-body{display:flex;flex-direction:column;min-width:0;gap:3px}.card-body strong{color:#294d72;font-size:12px;line-height:1.5}.card-body code{color:#718dae;font-size:9px;overflow-wrap:anywhere}.card-body small{color:#8da0b5;font-size:9.5px}.asset-filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 13px;margin-bottom:11px}.filter-title{display:flex;align-items:center;gap:5px;color:#315a82;font-size:12px}.filter-title .el-icon{color:#2e76df}.type-tabs{display:inline-flex;padding:3px;background:#edf3fa;border-radius:8px}.type-tabs button{display:inline-flex;align-items:center;gap:5px;height:28px;padding:0 12px;color:#607b98;font-size:11px;font-weight:550;background:transparent;border:0;border-radius:6px;cursor:pointer}.type-tabs button.active{color:#1b63d5;font-weight:650;background:#fff;box-shadow:0 2px 5px rgba(26,65,115,.1)}.type-tabs em{margin:0;padding:0 4px;color:#6988a9;font-size:9.5px;font-style:normal;background:rgba(46,118,223,.08);border-radius:6px}.filter-result{margin-left:auto;color:#6e88a4;font-size:11px;white-space:nowrap}.filter-result b{color:#1b63d5}.filter-clear{padding:3px 7px;color:#3172cc;font-size:10.5px;background:#eef6ff;border:1px solid #cfe2fa;border-radius:6px;cursor:pointer}.filter-empty{margin-top:10px;padding:14px 10px;color:#738eaa;font-size:11px;line-height:1.7;text-align:center;background:#f7faff;border:1px dashed #cbdff5;border-radius:8px}.ctx-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:24px;margin-bottom:14px}.ctx-heading-main{min-width:0}.ctx-back{display:inline-flex;align-items:center;gap:4px;margin-bottom:8px;padding:0;color:#7990ac;font-size:11.5px;background:transparent;border:0;cursor:pointer;transition:color .15s ease}.ctx-back:hover{color:#1f6feb}.ctx-heading .page-title{margin:4px 0}.ctx-heading .page-desc{max-width:980px;margin:0;color:#7c93ab;font-size:11.5px;line-height:1.7}.ctx-main{min-width:0}.ctx-command{padding:16px 18px;margin-bottom:11px}.title-row{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}.eyebrow{color:#3d7bcc;font-size:9px;font-weight:650;letter-spacing:.7px}.title-row h2{margin:4px 0;color:#23476e;font-size:19px}.title-row p{margin:0;color:#7890aa;font-size:11px;line-height:1.7}.state-box{display:flex;align-items:center;gap:9px;min-width:0;padding:7px 11px;background:#fff;border:1px solid #dce8f4;border-radius:9px;box-shadow:0 3px 10px rgba(24,58,104,.03);flex-shrink:0}.state-icon{display:flex;align-items:center;justify-content:center;width:28px;height:28px;color:#7c90a8;background:#edf2f8;border-radius:8px;font-size:15px}.state-box.live .state-icon{color:#0a926d;background:#e6f8f0}.state-copy{display:flex;flex-direction:column;align-items:flex-start;line-height:1.4}.state-divider{display:block;width:1px;height:23px;background:#e3ebf4}.state-box small{color:#93a3b5;font-size:8.5px}.state-box strong{color:#3d5878;font-size:10.5px;font-weight:620;white-space:nowrap}.command-row{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin-top:14px;padding-top:12px;border-top:1px solid #edf2f8}.period-select,.param-input{display:flex;align-items:center;gap:6px;color:#6c84a0;font-size:11px}.param-input em{color:#ca5a66;font-style:normal;margin-left:2px}.flex-gap{flex:1}.metric-strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin-bottom:10px}.metric{display:flex;flex-direction:column;gap:3px;padding:11px 12px;background:#fff;border:1px solid #e0ebf5;border-radius:9px}.metric small{color:#8b9fb6;font-size:9px}.metric strong{color:#285683;font-size:16px;font-family:var(--font-number)}.metric span{color:#7f95ad;font-size:10px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pipeline{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.pipeline span{display:inline-flex;align-items:center;gap:5px;padding:5px 8px;color:#6b829e;font-size:10px;background:#f6faff;border:1px solid #e2edf8;border-radius:6px}.pipeline i{display:inline-flex;align-items:center;justify-content:center;width:15px;height:15px;color:#fff;font-size:9px;font-style:normal;background:#4b86d8;border-radius:50%}.pipeline b{color:#42678e;font-weight:600}.ctx-warning{display:flex;align-items:center;gap:6px;margin-bottom:10px;padding:8px 11px;color:#8a6322;font-size:11px;background:#fffaf0;border:1px solid #f1dfbc;border-radius:7px}.lookup-card,.table-card,.run-card{padding:14px 16px;margin-bottom:11px}.section-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:10px}.section-head h3{margin:0;color:#2d5279;font-size:13px}.section-head h3 code{font-size:10px;color:#2a70d4;background:#eaf3ff;padding:2px 5px;border-radius:4px}.section-head p{margin:4px 0 0;color:#8499b0;font-size:10.5px;line-height:1.65}.section-head>span{color:#7f96b0;font-size:10px;white-space:nowrap}.snapshot-tag{color:#1e745e!important;background:#e8f8f1;padding:3px 7px;border-radius:5px}.lookup-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.lookup-item{display:flex;flex-direction:column;gap:4px;padding:10px;background:linear-gradient(135deg,#f6faff,#fff);border:1px solid #deebf7;border-radius:8px}.lookup-item small{color:#8097b0;font-size:9.5px}.lookup-item strong{color:#244f7e;font-size:14px;font-family:var(--font-number);overflow-wrap:anywhere}.lookup-item code{color:#90a4ba;font-size:8.5px}.table-scroll{overflow:auto;max-height:590px;border:1px solid #dce8f3;border-radius:7px}.ctx-table{border-collapse:separate;border-spacing:0;width:max-content;min-width:100%;font-size:11px}.ctx-table th{position:sticky;top:0;z-index:1;padding:8px 9px;color:#315677;font-weight:650;text-align:left;white-space:nowrap;background:#edf5fd;border-right:1px solid #d7e4f0;border-bottom:1px solid #ccddeb}.ctx-table td{padding:6px 9px;color:#38536e;white-space:nowrap;border-right:1px solid #e6eef6;border-bottom:1px solid #e8eff6;font-variant-numeric:tabular-nums}.ctx-table tbody tr:nth-child(even) td{background:#f9fcff}.ctx-table tbody tr:hover td{background:#eef7ff}.ctx-table .num{text-align:right;font-family:var(--font-number)}.ctx-table .idx{width:42px;text-align:center;color:#8ca0b7;background:#f5f9fd!important}.empty-row{padding:28px!important;text-align:center;color:#8ea2b8!important}.run-card{padding-bottom:8px}.run-row{display:grid;grid-template-columns:190px 86px 1fr 72px 1fr;align-items:center;gap:10px;width:100%;padding:8px 5px;text-align:left;color:#607c9a;font-size:10.5px;background:transparent;border:0;border-top:1px solid #edf2f7;cursor:pointer}.run-row:hover:not(:disabled){background:#f6faff}.run-row:disabled{cursor:default;opacity:.6}.run-id{font-family:var(--font-number);color:#35669d;font-size:10px}.run-by{color:#8fa1b5;text-align:right}.run-empty{padding:10px 0;color:#8ea1b6;font-size:11px}@media(max-width:1150px){.ctx-layout{grid-template-columns:1fr}.ctx-list{position:static}.lookup-grid{grid-template-columns:repeat(2,1fr)}.metric-strip{grid-template-columns:repeat(2,1fr)}}
</style>
<style scoped>
.heading-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}.title-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap}.title-actions .el-button{margin-top:0}.list-divider{height:1px;margin:12px 2px 10px;background:#e9f0f6}.grid-title{color:#5c6f92}.grid-title .el-icon{color:#6a7ea4}.grid-card .card-icon{color:#586f95;background:#edf1f8}.grid-card.active{border-color:#8ba6ce;background:#f5f8fd}.mode-note{margin-top:11px;padding:9px 8px;background:#f8f9fc;border:1px solid #e6ebf4;border-radius:7px}.mode-note strong{display:block;margin-bottom:3px;color:#526b8c;font-size:10px}.mode-note p{margin:0;color:#8596ad;font-size:9.5px;line-height:1.7}@media(max-width:900px){.title-actions{flex-direction:column;align-items:flex-end}}
</style>

<style scoped>
.ctx-stale{display:flex;align-items:flex-start;gap:9px;margin-bottom:10px;padding:10px 12px;border:1px solid #efce97;border-radius:8px;background:#fff8ea;color:#855816;font-size:11.5px;line-height:1.65}
.ctx-stale strong{flex:none;color:#9a5a08}
.region-bar{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:0 0 10px;padding:8px 10px;border:1px solid #d7e7f6;border-radius:8px;background:#f6fbff}
.region-bar-label{color:#38638d;font-size:10.5px;font-weight:650}
.region-tab{display:inline-flex;align-items:center;gap:5px;padding:5px 9px;border:1px solid #cfe0f0;border-radius:6px;background:#fff;color:#476d90;font-size:10.5px;cursor:pointer}
.region-tab strong{font-weight:650}.region-tab em{color:#8ba1b7;font-style:normal;font-size:9.5px}
.region-tab.active{border-color:#4b91e2;color:#155fb5;background:#e8f4ff;box-shadow:0 0 0 2px rgba(58,135,226,.08)}
.region-target{margin-left:auto;color:#4d779e;font-size:10px;line-height:1.6}.region-target.warn{color:#a06417;font-weight:600}
.metric-strip.stale,.table-card.stale{opacity:.55;filter:grayscale(.2)}
</style>
