<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CirclePlus, Coin, Delete, Document, EditPen, Plus, RefreshRight, UploadFilled } from '@element-plus/icons-vue'
import { api, ApiError, type Dataset, type DatasetField, type DatasetRowsResponse } from '../api'
import { auth, can } from '../auth'
import { fmtShortDateTime } from '../format'

const route = useRoute()
const router = useRouter()
const isAdmin = computed(() => can(auth.state.user?.role, 'editDatasets'))
const workspaces = ref<any[]>([])
const metaDialog = ref(false)
const metaEditing = ref(false)
const metaOriginalCode = ref('')
const metaSaving = ref(false)
const metaForm = reactive<any>({ code: '', name: '', description: '', workspaceId: null, primaryKey: 'id', fields: [] })
const datasetWorkspaceFilter = ref<number | ''>('')
const datasetKeyword = ref('')
const visibleDatasets = computed(() => datasets.value.filter((item: any) => {
  if (datasetWorkspaceFilter.value !== '' && Number(item.workspaceId) !== Number(datasetWorkspaceFilter.value)) return false
  const needle = datasetKeyword.value.trim().toLowerCase()
  return !needle || `${item.name} ${item.code} ${item.description || ''}`.toLowerCase().includes(needle)
}))
const datasetFilterActive = computed(() => datasetWorkspaceFilter.value !== '' || !!datasetKeyword.value.trim())
function resetDatasetFilters() { datasetWorkspaceFilter.value = ''; datasetKeyword.value = '' }
const datasets = ref<Dataset[]>([])
const detail = ref<any>(null)
const rowsData = ref<DatasetRowsResponse | null>(null)
const loading = ref(true)
const detailLoading = ref(false)
const pageLoading = ref(false)
const PAGE_SIZE = 100
const pageOffset = ref(0)
const fileInputKey = ref(0)
let listSeq = 0
let selectSeq = 0
let rowsSeq = 0
const error = ref('')
const busy = ref(false)
const viewVersion = ref<number | null>(null)
const importMode = ref<'append' | 'upsert'>('append')
const importNote = ref('')
const selectedFile = ref<File | null>(null)
const editorVisible = ref(false)
const editorMode = ref<'append' | 'upsert'>('append')
const editorValues = reactive<Record<string, string>>({})
const editorNote = ref('')
const atCurrent = computed(() => !!detail.value && (viewVersion.value === null || viewVersion.value === detail.value.currentVersion))
const fields = computed<DatasetField[]>(() => detail.value?.fields || [])
const rowFields = computed<DatasetField[]>(() => (rowsData.value?.fields?.length ? rowsData.value.fields : fields.value))
const rows = computed<any[]>(() => rowsData.value?.rows || [])
const totalRows = computed(() => {
  const reported = Number(rowsData.value?.total)
  return Number.isFinite(reported) && reported >= 0 ? reported : rows.value.length
})
const totalPages = computed(() => Math.max(1, Math.ceil(totalRows.value / PAGE_SIZE)))
const pageNumber = computed(() => Math.min(totalPages.value, Math.floor(pageOffset.value / PAGE_SIZE) + 1))
const hasPrevPage = computed(() => pageOffset.value > 0)
const hasNextPage = computed(() => pageOffset.value + PAGE_SIZE < totalRows.value)

function resetImportState() {
  selectedFile.value = null
  importMode.value = 'append'
  importNote.value = ''
  fileInputKey.value += 1
}
function invalidateRows() {
  rowsSeq += 1
  pageLoading.value = false
}
function clearDetail() {
  selectSeq += 1
  invalidateRows()
  detail.value = null
  rowsData.value = null
  viewVersion.value = null
  pageOffset.value = 0
  resetImportState()
}
function normalizeRowsPayload(data: DatasetRowsResponse, fallbackCode: string): DatasetRowsResponse {
  const list = Array.isArray(data?.rows) ? data.rows : []
  const reported = Number(data?.total)
  return {
    ...data,
    code: data?.code || fallbackCode,
    fields: Array.isArray(data?.fields) ? data.fields : [],
    rows: list,
    total: Number.isFinite(reported) && reported >= list.length ? reported : list.length,
  }
}
async function loadList() {
  const token = ++listSeq
  loading.value = true; error.value = ''
  try {
    const [datasetList, workspaceList] = await Promise.all([api.datasets(), api.workspaces()])
    if (token !== listSeq) return
    datasets.value = datasetList.items
    workspaces.value = workspaceList.items
    const wanted = String(route.query.code || visibleDatasets.value[0]?.code || datasets.value[0]?.code || '')
    if (wanted) await select(wanted)
    else clearDetail()
    if (token !== listSeq) return
    if (detail.value && !visibleDatasets.value.some((item) => item.code === detail.value?.code)) {
      if (visibleDatasets.value.length) await select(visibleDatasets.value[0].code)
      else clearDetail()
    }
    if (token !== listSeq) return
    if (route.query.edit === '1' && detail.value) { openEditDataset(); await router.replace({ query: { code: detail.value.code } }) }
    else if (route.query.new === '1') { openCreateDataset(Number(route.query.workspaceId) || null); await router.replace({ query: route.query.code ? { code: String(route.query.code) } : {} }) }
  } catch (e) { if (token === listSeq) error.value = e instanceof ApiError ? e.message : '加载数据集失败' } finally { if (token === listSeq) loading.value = false }
}
async function select(code: string) {
  if (!code) return
  const token = ++selectSeq
  invalidateRows()
  error.value = ''
  viewVersion.value = null
  pageOffset.value = 0
  detail.value = null
  rowsData.value = null
  resetImportState()
  detailLoading.value = true
  try {
    const result = await api.dataset(code)
    if (token !== selectSeq) return
    detail.value = result.dataset
    await loadRows(null, 0)
    if (token !== selectSeq || detail.value?.code !== code) return
    await router.replace({ query: { ...route.query, code } })
  } catch (e) {
    if (token !== selectSeq) return
    detail.value = null
    rowsData.value = null
    error.value = e instanceof ApiError ? e.message : '读取数据集失败'
  } finally {
    if (token === selectSeq) detailLoading.value = false
  }
}
async function loadRows(version: number | null = viewVersion.value, nextOffset: number = pageOffset.value): Promise<boolean> {
  if (!detail.value) return false
  const code = detail.value.code
  const token = ++rowsSeq
  const requestedVersion = version ?? null
  pageLoading.value = true
  error.value = ''
  try {
    const data = await api.datasetRows(code, requestedVersion ?? undefined, PAGE_SIZE, nextOffset)
    if (token !== rowsSeq) return false
    if (detail.value?.code !== code || (viewVersion.value ?? null) !== requestedVersion) return false
    const normalized = normalizeRowsPayload(data, code)
    rowsData.value = normalized
    pageOffset.value = nextOffset
    if (nextOffset > 0 && normalized.rows.length === 0 && normalized.total > 0) {
      const lastOffset = Math.max(0, Math.floor((normalized.total - 1) / PAGE_SIZE) * PAGE_SIZE)
      return await loadRows(requestedVersion, lastOffset)
    }
    return true
  } catch (e) {
    if (token !== rowsSeq) return false
    if (detail.value?.code === code && (viewVersion.value ?? null) === requestedVersion) {
      rowsData.value = null
      error.value = e instanceof ApiError ? e.message : '读取事实行失败'
    }
    return false
  } finally {
    if (token === rowsSeq) pageLoading.value = false
  }
}
async function changeVersion(value: number | null) {
  if (!detail.value) return
  const next = value === null || value === undefined ? null : Number(value)
  if (next !== null && !Number.isFinite(next)) return
  viewVersion.value = next
  pageOffset.value = 0
  rowsData.value = null
  await loadRows(next, 0)
}
async function changePage(delta: number) {
  const nextOffset = pageOffset.value + delta * PAGE_SIZE
  if (nextOffset < 0 || nextOffset >= totalRows.value) return
  await loadRows(viewVersion.value, nextOffset)
}
async function refresh() {
  if (!detail.value) return
  const code = detail.value.code
  const token = selectSeq
  busy.value = true
  try {
    const next = (await api.dataset(code)).dataset
    if (token !== selectSeq || detail.value?.code !== code) return
    detail.value = next
    const ok = await loadRows(viewVersion.value, pageOffset.value)
    if (ok && token === selectSeq && detail.value?.code === code) ElMessage.success('已刷新到最新版本')
  } catch (e) {
    if (token === selectSeq && detail.value?.code === code) error.value = e instanceof ApiError ? e.message : '刷新失败'
  } finally { busy.value = false }
}
const downloadBusy = ref<'' | 'template' | 'export'>('')
const numberFormatOptions = [
  { value: 'number0', label: '数值 · 建议0位小数 number0' }, { value: 'number1', label: '数值 · 建议1位小数 number1' },
  { value: 'number2', label: '数值 · 建议2位小数 number2' }, { value: 'number3', label: '数值 · 建议3位小数 number3' },
  { value: 'number4', label: '数值 · 建议4位小数 number4（汇率等）' }, { value: 'number5', label: '数值 · 建议5位小数 number5' },
  { value: 'number6', label: '数值 · 建议6位小数 number6' }, { value: 'number7', label: '数值 · 建议7位小数 number7' }, { value: 'number8', label: '数值 · 建议8位小数 number8' },
]
function saveBlobFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function downloadDataset(kind: 'template' | 'export') {
  const target = detail.value
  if (!target) return
  const version = viewVersion.value ?? target.currentVersion
  downloadBusy.value = kind; error.value = ''
  try {
    const result = kind === 'template' ? await api.datasetImportTemplate(target.code) : await api.datasetExport(target.code, viewVersion.value ?? undefined)
    saveBlobFile(result.blob, result.filename)
    ElMessage.success(kind === 'template' ? '已下载空白表头模板（含字段说明sheet，不含历史行）' : '已导出 ' + version + ' 版本全部事实行，可在 Excel 增加/修改行后再导入')
  } catch (e) { error.value = e instanceof ApiError ? e.message : '导出失败' } finally { downloadBusy.value = '' }
}
function onFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null
  selectedFile.value = file
}
async function importFile() {
  const target = detail.value
  const file = selectedFile.value
  if (!target || !file) { ElMessage.warning('请先选择 .xlsx 或 .csv 文件'); return }
  const code = target.code
  const token = selectSeq
  busy.value = true; error.value = ''
  try {
    const response = await api.importDataset(code, file, importMode.value, importNote.value)
    const info = response.import
    ElMessage.success(info.createdVersion ? '导入成功：Dataset v' + info.version + '，新增 ' + info.added + '、修订 ' + info.updated + '、未变 ' + info.unchanged : '内容与当前版本一致，幂等跳过，没有产生新版本')
    if (token !== selectSeq || detail.value?.code !== code) return
    selectedFile.value = null; importNote.value = ''; fileInputKey.value += 1
    const next = (await api.dataset(code)).dataset
    if (token !== selectSeq || detail.value?.code !== code) return
    detail.value = next
    viewVersion.value = null; pageOffset.value = 0; rowsData.value = null
    await loadRows(null, 0)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '导入失败'; ElMessage.error(error.value) } finally { busy.value = false }
}
function openEditor(mode: 'append' | 'upsert', row: Record<string, any> | null = null) {
  editorMode.value = mode; editorNote.value = ''
  for (const field of fields.value) {
    const value = row?.[field.code]
    editorValues[field.code] = value === null || value === undefined ? '' : String(value)
  }
  editorVisible.value = true
}
async function saveRow() {
  const target = detail.value
  if (!target) return
  const code = target.code
  const token = selectSeq
  busy.value = true; error.value = ''
  try {
    const values: Record<string, any> = {}
    for (const field of fields.value) { if (editorValues[field.code] !== '') values[field.code] = editorValues[field.code] }
    const response = await api.saveDatasetRow(code, values, editorMode.value, editorNote.value)
    const info = response.import
    ElMessage.success(info.createdVersion ? '已保存为 Dataset v' + info.version : '没有变化，未产生新版本')
    editorVisible.value = false
    if (token !== selectSeq || detail.value?.code !== code) return
    const next = (await api.dataset(code)).dataset
    if (token !== selectSeq || detail.value?.code !== code) return
    detail.value = next; viewVersion.value = null; pageOffset.value = 0; rowsData.value = null
    await loadRows(null, 0)
  } catch (e) { error.value = e instanceof ApiError ? e.message : '保存失败'; ElMessage.error(error.value) } finally { busy.value = false }
}
async function removeRow(row: Record<string, any>) {
  const target = detail.value
  if (!target) return
  const code = target.code
  const token = selectSeq
  const key = row[target.primaryKey]
  try {
    await ElMessageBox.confirm('确认作废主键 ' + String(key) + '？不会物理删除历史，后续版本按删除事件不再可见。', '作废数据集行', { type: 'warning', confirmButtonText: '确认作废', cancelButtonText: '取消' })
    if (token !== selectSeq || detail.value?.code !== code) return
    busy.value = true
    const response = await api.deleteDatasetRow(code, String(key), '页面作废')
    ElMessage.success('已作废，Dataset v' + response.import.version + '，当前 ' + response.import.rowCount + ' 行')
    if (token !== selectSeq || detail.value?.code !== code) return
    const next = (await api.dataset(code)).dataset
    if (token !== selectSeq || detail.value?.code !== code) return
    detail.value = next; viewVersion.value = null; pageOffset.value = 0; rowsData.value = null
    await loadRows(null, 0)
  } catch (e: any) { if (e !== 'cancel' && e !== 'close') { error.value = e instanceof ApiError ? e.message : '作废失败'; if (error.value) ElMessage.error(error.value) } } finally { busy.value = false }
}
function openCreateDataset(preferredWorkspaceId: number | null = null) {
  metaEditing.value = false; metaOriginalCode.value = ''
  Object.assign(metaForm, { code: '', name: '', description: '', workspaceId: preferredWorkspaceId ?? workspaces.value[0]?.id ?? null, primaryKey: 'id', fields: [{ code: 'id', label: '编号', format: 'text' }, { code: 'amount', label: '金额', format: 'number2' }] })
  metaDialog.value = true
}
function openEditDataset() {
  if (!detail.value) return
  metaEditing.value = true; metaOriginalCode.value = detail.value.code
  Object.assign(metaForm, { code: detail.value.code, name: detail.value.name, description: detail.value.description || '', workspaceId: detail.value.workspaceId, primaryKey: detail.value.primaryKey, fields: JSON.parse(JSON.stringify(detail.value.fields || [])) })
  metaDialog.value = true
}
function addDatasetField() { metaForm.fields.push({ code: '', label: '', format: 'text' }) }
function removeDatasetField(index: number) { if (metaForm.fields.length > 1) metaForm.fields.splice(index, 1) }
async function saveDatasetMeta() {
  if (!metaForm.code.trim() || !metaForm.name.trim()) { ElMessage.warning('请填写数据集编码和名称'); return }
  if (!metaForm.fields.some((f: any) => f.code === metaForm.primaryKey)) { ElMessage.warning('请选择已定义字段作为主键'); return }
  metaSaving.value = true
  try {
    const payload = { code: metaForm.code.trim(), name: metaForm.name.trim(), description: metaForm.description, workspaceId: metaForm.workspaceId, primaryKey: metaForm.primaryKey, fields: metaForm.fields.map((f: any) => ({ ...f })) }
    const response = metaEditing.value ? await api.updateDataset(metaOriginalCode.value, payload) : await api.createDataset(payload)
    metaDialog.value = false
    ElMessage.success(metaEditing.value ? '数据集已更新' : '数据集已创建，可导入或手工新增事实行')
    await router.replace({ query: { ...route.query, code: response.dataset.code } })
    await loadList(); if (detail.value?.code !== response.dataset.code) await select(response.dataset.code)
  } catch (e) { ElMessage.error(e instanceof ApiError ? e.message : '保存数据集失败') }
  finally { metaSaving.value = false }
}
async function deleteDataset() {
  const target = detail.value
  if (!target) return
  const code = target.code
  const token = selectSeq
  try {
    const answer = await ElMessageBox.prompt('将永久删除数据集《' + target.name + '》（' + code + '）及其全部历史版本和事实变更日志，且不可恢复。仍被上下文表样引用时会被阻止；数据库连接不会受影响。请输入数据集编码确认：', '删除数据集', { type: 'warning', confirmButtonText: '永久删除', cancelButtonText: '取消', inputPlaceholder: code, inputValidator: (value: string) => value === code || '输入的编码与当前数据集不一致' })
    if (answer.value !== code) return
    if (token !== selectSeq || detail.value?.code !== code) return
    busy.value = true
    const result = await api.deleteDataset(code)
    ElMessage.success('已删除数据集《' + result.name + '》及 ' + result.deletedVersions + ' 个历史版本')
    if (token === selectSeq && detail.value?.code === code) clearDetail()
    await router.replace({ query: {} }); await loadList()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e instanceof ApiError ? e.message : '删除数据集失败') }
  finally { busy.value = false }
}

const fieldTypeSummary = computed(() => {
  const counts: Record<string, number> = {}
  for (const f of fields.value) counts[f.format] = (counts[f.format] || 0) + 1
  const preferred = ['text', 'date', 'integer', ...Object.keys(counts).filter((k) => k.startsWith('number')), 'percent']
  return preferred.filter((fmt) => counts[fmt]).map((fmt) => ({ format: fmt, count: counts[fmt], label: typeLabel(fmt), hint: typeHint(fmt) }))
})
function normalizedDatasetFormat(fmt: string): string {
  if (fmt.startsWith('number')) return fmt
  return fmt
}
function typeLabel(fmt: string): string {
  if (fmt === 'text') return '文本'
  if (fmt === 'date') return '日期'
  if (fmt === 'integer') return '整数'
  if (fmt === 'percent') return '比例'
  if (fmt === 'number2') return '数值'
  const m = /^number(\d+)$/.exec(fmt)
  return m ? `数值（${m[1]}位小数）` : fmt
}
function typeHint(fmt: string): string {
  if (fmt === 'text') return '任意文字，按原样保存'
  if (fmt === 'date') return 'YYYY-MM-DD 规范日期'
  if (fmt === 'integer') return '十进制整数，不截断'
  if (fmt === 'percent') return '以小数存，例如 65% → 0.65，不丢精度'
  const m = /^number(\d+)$/.exec(fmt)
  if (m) return `${m[1]}位推荐小数精度；录入更多位仍完整保留实际值，不四舍五入截断`
  return fmt
}
function typeGlyph(fmt: string): string { return fmt === 'text' ? 'ABC' : fmt === 'date' ? '📅' : fmt === 'percent' ? '%' : '#' }
function sourceLabel(src: string): string { return ({ seed: '系统基线快照', excel: 'Excel/CSV 导入', manual: '手工录入/修订' } as Record<string,string>)[src] || src }
watch([datasetWorkspaceFilter, datasetKeyword], async () => {
  if (!datasets.value.length) return
  if (detail.value && visibleDatasets.value.some((item) => item.code === detail.value?.code)) return
  if (visibleDatasets.value.length) await select(visibleDatasets.value[0].code)
  else clearDetail()
})
onMounted(loadList)
</script>

<template>
  <div class="ds-page page-wrap">
    <div class="page-heading"><div><div class="page-kicker">VERSIONED DATASETS</div><h1 class="page-title">数据集</h1><p class="page-desc">表样直接使用、可持续追加或修订的事实表。每次实际变更生成不可变版本，正式表样固定版本，补录历史不会改写旧快照。</p></div><div class="ds-heading-actions"><el-button v-if="isAdmin" type="primary" @click="openCreateDataset()"><el-icon><Plus /></el-icon>新建数据集</el-button></div></div>
    <div class="ds-filters"><div class="ds-filter-title"><el-icon><Coin /></el-icon><strong>筛选数据集</strong></div><el-select v-model="datasetWorkspaceFilter" size="small" style="width: 190px" aria-label="按工作区筛选数据集"><el-option label="全部工作区" value="" /><el-option v-for="w in workspaces" :key="w.id" :label="w.name" :value="w.id" /></el-select><el-input v-model="datasetKeyword" clearable size="small" placeholder="搜索数据集名称、编码或说明" aria-label="搜索数据集" style="width: 260px" /><span class="ds-filter-result">显示 <b>{{ visibleDatasets.length }}</b> / {{ datasets.length }} 个</span><button v-if="datasetFilterActive" type="button" @click="resetDatasetFilters">清除筛选</button></div>
    <div v-if="error" class="ds-error"><el-icon><Document /></el-icon><span>{{ error }}</span></div>
    <div v-if="loading" class="surface-card ds-loading">正在加载数据集…</div>
    <div v-else class="ds-layout">
      <aside class="surface-card ds-list"><div class="list-title"><el-icon><Coin /></el-icon><strong>数据资产</strong><span>{{ datasets.length }}</span></div><button v-for="item in visibleDatasets" :key="item.code" type="button" class="ds-card" :class="{ active: detail?.code === item.code }" @click="select(item.code)"><span class="ds-icon"><Coin /></span><span><strong>{{ item.name }}</strong><code>{{ item.code }}</code><small>当前 v{{ item.currentVersion }} · {{ item.fieldCount }} 字段</small></span></button></aside>
      <div v-if="!visibleDatasets.length" class="surface-card ds-loading">没有符合筛选条件的数据集{{ datasetFilterActive ? '，请清除筛选或更改关键词' : '' }}。</div>
      <div v-if="detailLoading && !detail" class="surface-card ds-loading">正在读取数据集…</div>
      <main v-if="detail" class="ds-main">
        <section class="surface-card ds-head">
          <div><span class="eyebrow">DATASET / FACTS</span><h2>{{ detail.name }}</h2><p>{{ detail.description || '未填写说明' }}</p><div class="meta"><span>主键 <code>{{ detail.primaryKey }}</code></span><span>当前版本 <b>v{{ detail.currentVersion }}</b></span><span>字段 {{ fields.length }}</span><span>归属 {{ workspaces.find(w => w.id === detail.workspaceId)?.name || '全局 / 未指定' }}</span><span>创建人 {{ detail.createdBy }}</span></div></div>
          <div class="ds-head-side"><div class="version-box"><small>查看版本</small><el-select :model-value="viewVersion ?? detail.currentVersion" style="width:145px" size="small" @change="changeVersion"><el-option v-for="v in detail.versions" :key="v.version" :label="`v${v.version} · ${v.row_count} 行 · ${v.source_type}`" :value="v.version" /></el-select><el-button text size="small" :loading="busy" @click="refresh"><el-icon><RefreshRight /></el-icon>刷新最新</el-button></div><div v-if="isAdmin" class="ds-meta-actions"><el-button plain size="small" @click="openEditDataset"><el-icon><EditPen /></el-icon>编辑数据集</el-button><el-button type="danger" plain size="small" :disabled="busy" @click="deleteDataset"><el-icon><Delete /></el-icon>删除数据集</el-button></div></div>
        </section>
        <div v-if="!atCurrent" class="history-banner"><el-icon><Document /></el-icon>正在查看历史版本 v{{ viewVersion }}；只读回放，不提供导入/修订。<el-button text size="small" @click="changeVersion(null)">回到当前版本</el-button></div>
        <section class="surface-card version-panel"><div class="version-head"><div><strong>版本历史 · {{ detail.versions.length }} 个不可变快照</strong><p>每次实际导入、修订或作废产生一个版本，旧版本永久保留但不会自动清理。点击任一版本卡（或右上“查看版本”下拉），下方事实行立即切换为该版本只读回放；新导入只影响最新版本。</p></div><span v-if="atCurrent" class="current-hint">当前查看最新 v{{ detail.currentVersion }}</span><span v-else class="history-hint">正在回放 v{{ viewVersion }} · 只读</span></div><div class="version-strip"><div v-for="v in detail.versions" :key="v.version" class="version-item" :class="{ current: v.version === detail.currentVersion, active: (viewVersion ?? detail.currentVersion) === v.version }" role="button" tabindex="0" :title="'点击查看 v'+v.version+' 的事实行'" @click="changeVersion(v.version)" @keydown.enter="changeVersion(v.version)"><div class="version-item-head"><strong>v{{ v.version }}</strong><el-tag size="small" :type="v.version === detail.currentVersion ? 'success' : 'info'">{{ v.version === detail.currentVersion ? '当前最新' : '历史快照' }}</el-tag></div><span>{{ v.row_count }} 行 · {{ sourceLabel(v.source_type) }}</span><small>+{{ v.added_count }} 新增 · {{ v.updated_count }} 修订 · {{ v.unchanged_count }} 未变 · {{ v.deleted_count }} 作废</small><em>{{ v.createdBy }} · {{ fmtShortDateTime(v.createdAt) }}</em><p v-if="v.note">{{ v.note }}</p><span class="version-click">点击预览此版本 →</span></div></div></section>
        <section v-if="isAdmin && atCurrent" class="surface-card ds-actions">
          <div class="action-block"><div class="block-title"><el-icon><UploadFilled /></el-icon><div><strong>Excel / CSV 导入与回填</strong><small>首行表头可用字段编码或显示名，空行忽略。数值按文本原样校验并保留实际精度。</small></div></div>
            <div class="io-tools"><el-button plain size="small" :loading="downloadBusy === 'template'" @click="downloadDataset('template')">下载空白模板（仅表头）</el-button><el-button plain size="small" :loading="downloadBusy === 'export'" @click="downloadDataset('export')">导出当前版本 v{{ viewVersion ?? detail.currentVersion }} 全部数据</el-button></div>
            <p class="io-guide"><b>怎么选：</b>录入全新数据或只追加新行，用“空白模板”，导入选“只追加 append”；要维护已有记录或重新导回，用“导出当前版本”生成回填文件，在 Excel 中向下追加或修订已有行，再导入并选“允许修订 upsert”。导出不会产生新版本；导出文件含可见字段编码表头及“字段说明”辅助sheet，主sheet 请勿改表头。</p>
            <div class="action-row"><input :key="fileInputKey" type="file" accept=".xlsx,.csv" @change="onFile" /><select v-model="importMode"><option value="append">只追加 append</option><option value="upsert">允许修订 upsert</option></select><input v-model="importNote" class="note-input" placeholder="批次说明（例如：2027-01 发票补录）" /><el-button type="primary" size="small" :loading="busy" @click="importFile">校验并导入</el-button></div><div v-if="selectedFile" class="file-picked">已选择：{{ selectedFile.name }}（{{ Math.ceil(selectedFile.size / 1024) }} KB）</div></div>
          <div class="action-divider"></div>
          <div class="action-block manual"><div class="block-title"><el-icon><CirclePlus /></el-icon><div><strong>手工录入 / 修订</strong><small>新增只允许新主键；修订先在表格中选择一行，再修改值并保存为 upsert 新版本。</small></div></div><el-button plain size="small" @click="openEditor('append')"><el-icon><CirclePlus /></el-icon>新增一行</el-button></div>
        </section>
        <section class="surface-card fields-card"><div class="section-head"><div><h3>字段目录</h3><p>值是规范存储格式：日期 YYYY-MM-DD、数字十进制字符串、比例以小数存（65% → 0.65）。</p></div><span>{{ fields.length }} fields</span></div><div class="field-type-summary"><div v-for="item in fieldTypeSummary" :key="item.format" class="field-type-card"><span class="type-glyph" :class="item.format">{{ typeGlyph(item.format) }}</span><div><strong>{{ item.label }}</strong><small>{{ item.hint }}</small></div><b>{{ item.count }}</b></div></div><div class="field-directory"><table><thead><tr><th>#</th><th>字段名称</th><th>字段编码</th><th>类型</th><th>存储与精度</th></tr></thead><tbody><tr v-for="(f, i) in fields" :key="f.code"><td class="idx">{{ i + 1 }}</td><td class="field-name">{{ f.label }}</td><td><code>{{ f.code }}</code></td><td><span class="field-type-badge" :class="f.format">{{ typeLabel(f.format) }}</span></td><td class="field-hint">{{ typeHint(f.format) }}</td></tr></tbody></table></div></section>
        <section class="surface-card rows-card">
          <div class="section-head"><div><h3>事实行 · Dataset v{{ rowsData?.version ?? '—' }}</h3><p v-if="rowsData">第 {{ pageNumber }} / {{ totalPages }} 页 · 本页 {{ rows.length }} 行 / 共 {{ totalRows }} 行。历史版本按变更日志重放，同主键的旧值仍可追溯。</p><p v-else>{{ pageLoading ? '正在加载事实行…' : '暂无事实行数据。' }}</p></div></div>
          <div class="table-scroll"><table class="ds-table"><thead><tr><th class="idx">#</th><th v-for="f in rowFields" :key="f.code">{{ f.label }}<code>{{ f.code }}</code></th><th v-if="isAdmin && atCurrent">操作</th></tr></thead><tbody>
            <tr v-if="!rows.length"><td :colspan="rowFields.length + 1 + (isAdmin && atCurrent ? 1 : 0)" class="ds-rows-empty">{{ pageLoading ? '正在加载事实行…' : '本页没有事实行。' }}</td></tr>
            <tr v-for="(row, i) in rows" :key="row[detail.primaryKey]"><td class="idx">{{ pageOffset + i + 1 }}</td><td v-for="f in rowFields" :key="f.code" :class="{ num: ['integer','percent'].includes(f.format) || f.format.startsWith('number') }">{{ row[f.code] === null || row[f.code] === undefined || row[f.code] === '' ? '—' : row[f.code] }}</td><td v-if="isAdmin && atCurrent" class="ops"><button type="button" title="修订此行" @click="openEditor('upsert', row)"><el-icon><Document /></el-icon></button><button type="button" class="danger" title="作废此行" @click="removeRow(row)"><el-icon><Delete /></el-icon></button></td></tr>
          </tbody></table></div>
          <div class="ds-pager"><span>第 <b>{{ pageNumber }}</b> / {{ totalPages }} 页 · 共 {{ totalRows }} 行 · 每页 {{ PAGE_SIZE }} 条</span><div class="ds-pager-actions"><el-button size="small" :disabled="!hasPrevPage || pageLoading" @click="changePage(-1)">上一页</el-button><el-button size="small" :disabled="!hasNextPage || pageLoading" @click="changePage(1)">下一页</el-button></div></div>
        </section>

      </main>
      <div v-else-if="detailLoading" class="surface-card ds-loading">正在读取数据集…</div>
      <div v-else-if="visibleDatasets.length" class="surface-card ds-loading">请选择数据集。</div>
    </div>
    <el-dialog v-model="editorVisible" :title="editorMode === 'append' ? '新增事实行 · 只追加' : '修订事实行 · 生成新版本'" width="760px" :close-on-click-modal="false" append-to-body align-center class="ds-scroll-dialog ds-row-dialog"><div class="editor-grid"><label v-for="f in fields" :key="f.code" :class="{ required: f.code === detail?.primaryKey }"><span>{{ f.label }}<code>{{ f.code }} · {{ f.format }}</code></span><input v-model="editorValues[f.code]" :disabled="editorMode === 'upsert' && f.code === detail?.primaryKey" :placeholder="f.format === 'date' ? 'YYYY-MM-DD' : ''" /></label></div><label class="editor-note">修订/新增说明<input v-model="editorNote" placeholder="例如：客商确认金额更正、补录某月发票" /></label><template #footer><el-button @click="editorVisible = false">取消</el-button><el-button type="primary" :loading="busy" @click="saveRow">{{ editorMode === 'append' ? '追加为新版本' : '保存修订为新版本' }}</el-button></template></el-dialog>
    <el-dialog v-model="metaDialog" :title="metaEditing ? '编辑数据集' : '新建数据集'" width="880px" :close-on-click-modal="false" append-to-body align-center class="ds-scroll-dialog ds-meta-dialog">
      <div class="ds-meta-form">
        <div class="ds-meta-grid"><label><span>数据集编码 *</span><input v-model="metaForm.code" :disabled="metaEditing" placeholder="例如 monthly_progress" /><small>小写字母开头，3–60位；创建后不可修改。</small></label><label><span>数据集名称 *</span><input v-model="metaForm.name" placeholder="用户能理解的数据名称" /></label><label><span>归属工作区</span><select v-model="metaForm.workspaceId"><option v-for="w in workspaces" :key="w.id" :value="w.id">{{ w.name }}</option></select><small>控制成员可访问范围；上下文表样可跨工作区消费该事实集。</small></label><label><span>主键字段 *</span><select v-model="metaForm.primaryKey" :disabled="metaEditing && detail?.currentVersion > 0"><option v-for="f in metaForm.fields.filter((f:any) => f.code)" :key="f.code" :value="f.code">{{ f.label || f.code }}（{{ f.code }}）</option></select><small>一行由主键唯一标识，导入、修订、作废都按此键追溯。</small></label></div>
        <label class="ds-meta-wide"><span>说明</span><textarea v-model="metaForm.description" rows="2" placeholder="这张事实表记录什么、数据从哪里来、如何被表样使用"></textarea></label>
        <div class="ds-schema-head"><div><strong>字段结构</strong><small>已有事实版本的数据集为保护历史快照会锁定主键与字段结构，仍可修改名称、说明和归属工作区。</small></div><el-button v-if="!(metaEditing && detail?.currentVersion > 0)" plain size="small" @click="addDatasetField"><el-icon><Plus /></el-icon>添加字段</el-button></div>
        <div class="ds-schema-table"><div class="ds-schema-row ds-schema-title"><span>字段编码</span><span>显示名称</span><span>类型</span><span></span></div><div v-for="(f, index) in metaForm.fields" :key="index" class="ds-schema-row"><input v-model="f.code" :disabled="metaEditing && detail?.currentVersion > 0" placeholder="如 amount" /><input v-model="f.label" :disabled="metaEditing && detail?.currentVersion > 0" placeholder="显示名称" /><select v-model="f.format" :disabled="metaEditing && detail?.currentVersion > 0"><option value="text">文本 text</option><option value="date">日期 date</option><option value="integer">整数 integer</option><option v-for="opt in numberFormatOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option><option value="percent">比例 percent（以小数存）</option></select><button type="button" :disabled="metaForm.fields.length <= 1 || (metaEditing && detail?.currentVersion > 0)" title="删除字段" @click="removeDatasetField(index)">×</button></div></div>
        <p v-if="metaEditing && detail?.currentVersion > 0" class="ds-lock-tip">当前已有 v{{ detail.currentVersion }} 事实数据：字段结构和主键已锁定；名称、说明与归属工作区仍可编辑。</p>
      </div>
      <template #footer><el-button @click="metaDialog=false">取消</el-button><el-button type="primary" :loading="metaSaving" @click="saveDatasetMeta">{{ metaEditing ? '保存数据集信息' : '创建数据集' }}</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.ds-page{max-width:1640px;margin:0 auto}.ds-error{display:flex;align-items:center;gap:7px;margin-bottom:12px;padding:10px 13px;color:#9b3f4b;background:#fff3f4;border:1px solid #f1c5cc;border-radius:8px;font-size:12px}.ds-loading{padding:48px 24px;text-align:center;color:#8196ad;font-size:12px}.ds-layout{display:grid;grid-template-columns:270px minmax(0,1fr);gap:14px;align-items:start}.ds-list{padding:12px;position:sticky;top:132px}.list-title{display:flex;align-items:center;gap:6px;padding:3px 4px 10px;color:#315a82;font-size:12.5px}.list-title span{margin-left:auto;padding:1px 6px;color:#507ba6;font-size:10px;background:#eaf3fc;border-radius:8px}.ds-card{display:flex;width:100%;gap:9px;padding:11px 9px;text-align:left;background:#fff;border:1px solid #e2ecf5;border-radius:9px;cursor:pointer}.ds-card.active{border-color:#6ca5ee;background:#eff7ff;box-shadow:0 0 0 2px rgba(55,126,226,.08)}.ds-icon{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;color:#2770d3;background:#e7f2ff;border-radius:7px}.ds-card>span:last-child{display:flex;flex-direction:column;gap:3px;min-width:0}.ds-card strong{color:#2a4e73;font-size:12px}.ds-card code,.ds-card small{color:#7f95ae;font-size:9.5px;overflow-wrap:anywhere}.ds-main{min-width:0}.ds-head{display:flex;justify-content:space-between;gap:16px;padding:16px 18px;margin-bottom:10px}.eyebrow{color:#3d7bcc;font-size:9px;font-weight:650;letter-spacing:.8px}.ds-head h2{margin:4px 0;color:#23476e;font-size:19px}.ds-head p{margin:0;max-width:880px;color:#7890aa;font-size:11px;line-height:1.7}.meta{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:10px;color:#7e95af;font-size:10px}.meta code{color:#2a70d4}.meta b{color:#1f6e5c}.version-box{display:flex;flex-direction:column;align-items:flex-end;gap:4px;flex-shrink:0}.version-box small{color:#8ba0b6;font-size:9px}.history-banner{display:flex;align-items:center;gap:7px;margin-bottom:9px;padding:8px 11px;color:#805e22;background:#fff9ee;border:1px solid #f0dfbb;border-radius:7px;font-size:11px}.history-banner .el-button{margin-left:auto}.version-strip{display:flex;gap:8px;overflow-x:auto;padding:11px 12px;margin-bottom:10px}.version-item{display:flex;flex-direction:column;gap:3px;min-width:220px;padding:10px 11px;background:#f9fcff;border:1px solid #e3edf7;border-radius:8px;cursor:pointer}.version-item.active{border-color:#75aaf0;background:#eff7ff}.version-item.current{box-shadow:inset 3px 0 0 #24a184}.version-item strong{color:#285581;font-size:13px}.version-item span{color:#506f90;font-size:11px}.version-item small{color:#7890a9;font-size:9.5px}.version-item em{color:#90a3b7;font-size:9px;font-style:normal}.version-item p{margin:4px 0 0;color:#687f9b;font-size:10px}.ds-actions{display:flex;gap:16px;padding:14px 16px;margin-bottom:10px}.action-block{flex:1;min-width:0}.action-block.manual{flex:0 0 255px;display:flex;flex-direction:column;justify-content:space-between}.action-divider{width:1px;background:#e6eef6}.block-title{display:flex;align-items:flex-start;gap:7px;margin-bottom:9px;color:#3974c5}.block-title>div{display:flex;flex-direction:column;gap:3px}.block-title strong{color:#2c527a;font-size:12px}.block-title small{color:#8297ae;font-size:10px;line-height:1.6}.action-row{display:flex;gap:7px;align-items:center;flex-wrap:wrap;font-size:11px}.action-row select,.action-row input[type=file],.note-input{padding:5px 7px;color:#385778;font-size:11px;background:#fbfdff;border:1px solid #d8e5f1;border-radius:5px}.note-input{width:125px}.file-picked{margin-top:6px;color:#27816d;font-size:10px}.section-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:10px}.section-head h3{margin:0;color:#2d5279;font-size:13px}.section-head p{margin:4px 0 0;color:#8499b0;font-size:10.5px;line-height:1.65}.section-head>span{color:#8299b1;font-size:10px;white-space:nowrap}.fields-card,.rows-card{padding:14px 16px;margin-bottom:10px}.field-chips{display:flex;flex-wrap:wrap;gap:5px}.field-chips span{display:inline-flex;align-items:center;gap:4px;padding:3px 6px;color:#5e7a98;font-size:9.5px;background:#f5f9fe;border:1px solid #e1edf8;border-radius:5px}.field-chips code{color:#276dc9;font-size:9px}.field-chips i{color:#8b9eb3;font-style:normal;font-size:8.5px}.table-scroll{max-height:610px;overflow:auto;border:1px solid #dce8f3;border-radius:7px}.ds-table{border-collapse:separate;border-spacing:0;width:max-content;min-width:100%;font-size:10.5px}.ds-table th{position:sticky;top:0;z-index:1;padding:7px 9px;text-align:left;color:#355b7e;white-space:nowrap;background:#edf5fd;border-right:1px solid #d8e5f1;border-bottom:1px solid #ceddea}.ds-table th code{display:block;margin-top:2px;color:#829ebc;font-size:8px;font-weight:400}.ds-table td{padding:6px 9px;color:#3c5874;white-space:nowrap;border-right:1px solid #e8eff6;border-bottom:1px solid #e9f0f6}.ds-table .num{text-align:right;font-family:var(--font-number);font-variant-numeric:tabular-nums}.ds-table .idx{width:40px;text-align:center;color:#90a4ba;background:#f5f9fd!important}.ds-table tbody tr:nth-child(even) td{background:#fafcff}.ds-table tbody tr:hover td{background:#eff7ff}.ops{display:flex;gap:3px}.ops button{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;color:#3b79cd;background:#f4f9ff;border:1px solid #d5e6f8;border-radius:4px;cursor:pointer}.ops button.danger{color:#bf5a63;background:#fff6f6;border-color:#f1d6d9}.editor-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:9px;max-height:480px;overflow:auto;padding:2px}.editor-grid label{display:flex;flex-direction:column;gap:4px;color:#486785;font-size:10.5px}.editor-grid label span{display:flex;flex-direction:column;gap:2px}.editor-grid label code{color:#8a9fb5;font-size:8.5px}.editor-grid label.required>span::after{content:' *';color:#c85867}.editor-grid input,.editor-note input{width:100%;box-sizing:border-box;padding:6px 7px;color:#2e4f72;font-size:11px;background:#fbfdff;border:1px solid #d7e3ef;border-radius:5px}.editor-note{display:flex;flex-direction:column;gap:4px;margin-top:10px;color:#486785;font-size:10.5px}@media(max-width:1050px){.ds-layout{grid-template-columns:1fr}.ds-list{position:static}.ds-actions{flex-direction:column}.action-divider{width:auto;height:1px}.action-block.manual{flex:auto}.editor-grid{grid-template-columns:1fr 1fr}}
.ds-heading-actions{display:flex;align-items:center;gap:8px}.ds-head-side{display:flex;flex-direction:column;align-items:flex-end;gap:8px}.ds-meta-actions{display:flex;gap:6px}.concept-guide{display:grid;grid-template-columns:minmax(0,1fr) 92px minmax(0,1fr);align-items:stretch;gap:10px;margin-bottom:12px}.concept-item{display:flex;gap:10px;padding:11px 14px;background:#fff;border:1px solid #dce8f4;border-radius:10px}.concept-item.data{border-left:3px solid #2e7be6}.concept-item.source{border-left:3px solid #8ba0b8}.concept-icon{display:flex;align-items:center;justify-content:center;flex:none;width:32px;height:32px;color:#276ccf;background:#eaf4ff;border-radius:8px}.concept-item.source .concept-icon{color:#5e7898;background:#eef3f8}.concept-item strong{display:block;color:#294c70;font-size:12px}.concept-item strong em{margin-left:6px;color:#738ba5;font-size:10px;font-style:normal;font-weight:500}.concept-item p{margin:4px 0 0;color:#7289a3;font-size:10.5px;line-height:1.75}.concept-bridge{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:#7d95af;font-size:9px}.concept-bridge i{margin:0;color:#3a82e3;font-size:20px;font-style:normal;font-weight:300;line-height:1}.ds-meta-form{display:flex;flex-direction:column;gap:11px}.ds-meta-grid{display:grid;grid-template-columns:1fr 1fr;gap:11px 14px}.ds-meta-form label{display:flex;flex-direction:column;gap:4px;color:#53718f;font-size:11px}.ds-meta-form label small,.ds-schema-head small{color:#8aa0b8;font-size:10px;line-height:1.55}.ds-meta-form input,.ds-meta-form select,.ds-meta-form textarea{box-sizing:border-box;width:100%;padding:7px 9px;color:#294d72;font:inherit;font-size:12px;background:#fff;border:1px solid #d6e3f0;border-radius:6px}.ds-meta-form input:disabled,.ds-meta-form select:disabled{color:#6e839a;background:#f4f7fb}.ds-schema-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:2px}.ds-schema-head strong{display:block;color:#315a82;font-size:12px;margin-bottom:2px}.ds-schema-table{border:1px solid #e1ebf4;border-radius:8px;overflow:hidden}.ds-schema-row{display:grid;grid-template-columns:1.1fr 1.5fr 1fr 34px;gap:7px;align-items:center;padding:5px 7px;border-top:1px solid #edf2f7}.ds-schema-row.ds-schema-title{border-top:0;background:#f3f8fd;color:#6f89a5;font-size:10px;font-weight:600}.ds-schema-row input,.ds-schema-row select{padding:5px 7px;font-size:11px}.ds-schema-row button{height:25px;color:#b05a67;font-size:15px;background:#fff5f6;border:1px solid #f1d5da;border-radius:5px;cursor:pointer}.ds-schema-row button:disabled{opacity:.35;cursor:default}.ds-lock-tip{margin:0;padding:8px 10px;color:#7b612b;font-size:10.5px;background:#fffaed;border:1px solid #f0e2bd;border-radius:7px}@media(max-width:900px){.concept-guide{grid-template-columns:1fr}.concept-bridge{flex-direction:row;gap:8px}.concept-bridge i{transform:rotate(90deg)}.ds-meta-grid{grid-template-columns:1fr}}

.ds-filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 13px;margin-bottom:11px;background:#fff;border:1px solid #dce8f4;border-radius:10px}.ds-filter-title{display:flex;align-items:center;gap:5px;color:#315a82;font-size:12px}.ds-filter-title .el-icon{color:#2e76df}.ds-filter-result{margin-left:auto;color:#6e88a4;font-size:11px}.ds-filter-result b{color:#1b63d5}.ds-filters button{padding:3px 7px;color:#3172cc;font-size:10.5px;background:#eef6ff;border:1px solid #cfe2fa;border-radius:6px;cursor:pointer}
.field-type-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:8px;margin:10px 0 11px}.field-type-card{display:flex;align-items:center;gap:8px;padding:9px 10px;background:#f8fbff;border:1px solid #dfeaf5;border-radius:8px}.type-glyph{display:inline-flex;align-items:center;justify-content:center;width:31px;height:31px;flex:none;color:#276dc9;font-size:10px;font-weight:700;background:#e8f2ff;border-radius:7px}.type-glyph.date{font-size:14px}.type-glyph.number{color:#8a5d16;background:#fff2d9}.type-glyph.percent{color:#176d59;background:#e5f7ef}.field-type-card div{display:flex;flex-direction:column;min-width:0}.field-type-card strong{color:#315777;font-size:11px}.field-type-card small{color:#7c94ad;font-size:9px;line-height:1.45;white-space:normal}.field-type-card b{margin-left:auto;padding:2px 6px;color:#3c6fa7;font-size:10px;background:#eaf3fc;border-radius:8px}.field-directory{max-height:330px;overflow:auto;border:1px solid #dfe9f3;border-radius:8px}.field-directory table{width:100%;border-collapse:collapse;font-size:11px}.field-directory th{position:sticky;top:0;z-index:1;padding:8px 10px;text-align:left;color:#587797;font-size:10px;font-weight:600;background:#edf5fd;border-bottom:1px solid #d5e2ef}.field-directory td{padding:7px 10px;color:#466481;border-bottom:1px solid #eef3f8}.field-directory tr:last-child td{border-bottom:0}.field-directory tbody tr:hover td{background:#f8fbff}.field-directory .idx{width:44px;color:#91a4b8}.field-directory .field-name{font-weight:600;color:#294e73}.field-directory code{color:#276dc9;font-size:10.5px}.field-type-badge{display:inline-block;padding:1px 7px;color:#2a67ac;font-size:9.5px;white-space:nowrap;background:#edf5ff;border-radius:8px}.field-type-badge.number{color:#8a5d16;background:#fff3dc}.field-type-badge.percent{color:#176d59;background:#e6f7ef}.field-type-badge.date{color:#6450a4;background:#f1edff}.field-hint{color:#7890a9;font-size:10px}.version-panel{padding:12px 14px;margin-bottom:10px}.version-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:9px}.version-head strong{display:block;color:#315a82;font-size:12.5px}.version-head p{margin:3px 0 0;color:#7c93ab;font-size:10.5px;line-height:1.7}.current-hint,.history-hint{flex:none;padding:3px 8px;color:#19755e;font-size:10px;background:#e9f8f1;border-radius:10px}.history-hint{color:#875b19;background:#fff3d8}.version-item-head{display:flex;align-items:center;justify-content:space-between;gap:8px}.version-click{color:#2d74d4!important;font-size:9.5px!important;margin-top:2px}.version-panel .version-strip{padding:0;margin:0;background:transparent;border:0;overflow-x:auto}
.io-tools{display:flex;gap:7px;flex-wrap:wrap;margin-top:8px}.io-guide{margin:8px 0 0;padding:8px 10px;color:#58789a;font-size:10.5px;line-height:1.75;background:#f3f9ff;border:1px solid #dcebf9;border-radius:7px}.io-guide b{color:#2a619e;font-weight:650}
.ds-rows-empty{padding:26px 12px!important;text-align:center;color:#8298af;font-size:11px}
.ds-pager{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 14px;border-top:1px solid #e8eff6;background:#fbfdff;border-radius:0 0 10px 10px;color:#7189a3;font-size:11px}
.ds-pager b{color:#1f63b6}
.ds-pager-actions{display:flex;align-items:center;gap:6px;flex-shrink:0}
@media (max-width: 900px) {
  .ds-layout{grid-template-columns:1fr}
  .ds-list{position:static}
  .ds-head{flex-direction:column}
  .ds-head-side{align-items:flex-start}
  .ds-meta-grid{grid-template-columns:1fr}
  .ds-pager{flex-wrap:wrap}
}
</style>
<style>
/* Element Plus teleports dialogs to body：锚定视口居中，内容超高时只滚动对话框主体，头部与底部按钮始终可见。 */
.ds-scroll-dialog.el-dialog{margin:20px auto !important;max-height:calc(100vh - 40px);display:flex;flex-direction:column;overflow:hidden;border-radius:12px}
.ds-scroll-dialog .el-dialog__header{flex-shrink:0;padding:18px 22px 10px}
.ds-scroll-dialog .el-dialog__body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:8px 22px 14px}
.ds-scroll-dialog .el-dialog__footer{flex-shrink:0;padding:12px 22px 18px;border-top:1px solid #edf2f7;background:#fff}
.el-overlay-dialog{overflow:hidden}
</style>
