<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowLeft, ArrowUp, CircleCheck, Coin, DataAnalysis, Delete, Document, Download, Plus, Promotion, RefreshRight, Tickets, View } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { currentPeriod, fmtShortDateTime, periodText, recentPeriods } from '../format'
import GuidedDataPicker from '../components/GuidedDataPicker.vue'
import { buildPreviewKey, isPreviewStale } from '../composables/previewState'
import { calendarEndForMode, calendarEndMode, type CalendarEndMode } from '../composables/contextCalendar'

const route = useRoute()
const router = useRouter()
const templateCode = ref(String(route.params.code || ''))
const scopedWorkspaceId = computed(() => Number(route.params.workspaceId) || null)
const isNew = ref(!templateCode.value)
const spec = ref<any>(emptySpec())
const detail = ref<any>(null)
const datasets = ref<any[]>([])
const datasetDetail = ref<any>(null)
const savedJson = ref('')
const loading = ref(true)
const busy = ref<'' | 'save' | 'preview' | 'publish' | 'run' | 'export' | 'validate'>('')
const errorMsg = ref('')
const issues = ref<any[]>([])
const previewResult = ref<any>(null)
const runs = ref<any[]>([])
const periods = ref<string[]>(recentPeriods(36))
const period = ref(currentPeriod())
const previewParameters = reactive<Record<string, string>>({})
const previewedKey = ref<string | null>(null)
const selectedRegionIndex = ref(0)
const calendarEndUiMode = ref<CalendarEndMode>('throughPeriod')
const selectedIndex = ref(0)
const activeExprKey = ref<'expression' | 'numerator' | 'denominator'>('expression')
const guidedOpen = ref(false)
const previewColumns = ref<any[]>([])

defineOptions({ name: 'ContextTemplateEditorView' })

const fieldOptions = computed<any[]>(() => datasetDetail.value?.fields || [])
const numericFields = computed<any[]>(() => fieldOptions.value.filter((f) => ['number2', 'integer', 'percent'].includes(f.format)))
const dateFields = computed<any[]>(() => fieldOptions.value.filter((f) => f.format === 'date'))
const parameters = computed<any[]>(() => spec.value.parameters || [])
const regions = computed<any[]>(() => spec.value.repeatRegions || [])
const region = computed<any>(() => regions.value[selectedRegionIndex.value] || regions.value[0] || { columns: [], selection: {}, orderBy: [] })
const selectedRegionId = computed(() => String(region.value.id || ''))
const columns = computed<any[]>(() => region.value.columns || [])
const selectedColumn = computed<any | null>(() => columns.value[selectedIndex.value] || null)
const binding = computed<any>(() => selectedColumn.value?.binding || {})
const selectedKind = computed(() => binding.value.kind || 'field')
const templates = ref<any[]>([])
const dirty = computed(() => JSON.stringify(spec.value) !== savedJson.value)
const previewRegion = computed<any>(() => {
  if (!previewResult.value) return null
  // 预览结果按当前选中的重复区取数，不再永远展示第一个区。
  const entry = previewResult.value.regions?.[selectedRegionId.value]
  return entry ? { id: selectedRegionId.value, ...entry } : null
})
const previewSpecFingerprint = computed(() => {
  const snapshot = clone(spec.value)
  // 仅切换导出目标区不算规则变化：导出区由 spec.export.region 持久化，但不影响已算出的所有区结果。
  if (snapshot.export) { const { region: _omit, ...rest } = snapshot.export; snapshot.export = rest }
  return JSON.stringify(snapshot)
})
const currentPreviewKey = computed(() => buildPreviewKey({ period: period.value, parameters: { ...previewParameters }, specFingerprint: previewSpecFingerprint.value }))
const previewStale = computed(() => isPreviewStale(!!previewResult.value, previewedKey.value, currentPreviewKey.value))
const isOfficial = computed(() => previewResult.value?.mode === 'official')
const isCalendar = computed(() => region.value.rowSource?.kind === 'calendar')
function syncCalendarEndMode() { calendarEndUiMode.value = calendarEndMode(region.value.rowSource?.end) }
function setCalendarEndMode(mode: CalendarEndMode) {
  calendarEndUiMode.value = mode
  if (!region.value.rowSource) region.value.rowSource = { kind: 'calendar', grain: 'month', start: `${String(period.value).slice(0, 4)}-01` }
  if (mode === 'throughPeriod') region.value.rowSource.end = 'throughPeriod'
  else region.value.rowSource.end = calendarEndForMode('fixed', region.value.rowSource.end, period.value)
}
function onCalendarEndModeChange(event: Event) {
  setCalendarEndMode(String((event.target as HTMLSelectElement).value) === 'fixed' ? 'fixed' : 'throughPeriod')
}
const calendarFieldOptions = [
  { code: 'month_start', label: '月份月初日期', format: 'date' }, { code: 'month_end', label: '月份月末日期', format: 'date' },
  { code: 'period', label: '月份文本 YYYY-MM', format: 'text' }, { code: 'year', label: '年份', format: 'integer' },
  { code: 'month', label: '月份数字', format: 'integer' }, { code: 'month_index', label: '连续月份序号', format: 'integer' },
]
const fundingMetrics = ['账面资金余额', '账面期初余额', '现金流净额', '累计支出', '累计收入', '可用资金']
const fieldRefs = computed(() => numericFields.value)
const columnRefs = computed(() => {
  const raw = new Set(numericFields.value.map((f: any) => f.code))
  return columns.value.filter((c: any) => c.code !== selectedColumn.value?.code && !raw.has(c.code) && ['number2', 'integer', 'percent'].includes(c.format || 'number2') && c.binding?.kind !== 'window')
})
const validateCount = computed(() => issues.value.length)
const kindOptions = [
  { value: 'field', label: '来源字段', hint: '直接读取当前 Dataset 行' },
  { value: 'formula', label: '行内公式 / 计算列', hint: 'DAX 风格：当前行的列与函数' },
  { value: 'constant', label: '常量', hint: '固定值或参数化默认值' },
  { value: 'period_metric', label: '期间度量', hint: '按报告期间计算，不依附于单张发票' },
  { value: 'window', label: '有序累计度量', hint: 'SUM_UPTO / RATIO_UPTO / COUNT_UPTO' },
  { value: 'calendar_field', label: '日历字段', hint: '连续月份行的月份日期、年份、月份序号等' },
  { value: 'aggregate', label: '按月聚合度量', hint: '按日期字段归月后，对逐行表达式求和/计数/平均，等价于受控 SUMX/FILTER' },
]
const visibleKindOptions = computed(() => kindOptions.filter((k) => isCalendar.value ? ['calendar_field', 'aggregate', 'formula', 'constant', 'period_metric', 'window'].includes(k.value) : ['field', 'formula', 'constant', 'period_metric', 'window'].includes(k.value)))
const orderFieldOptions = computed<any[]>(() => isCalendar.value ? calendarFieldOptions : fieldOptions.value)
const partitionOptions = computed<any[]>(() => isCalendar.value ? [{ code: 'year', label: '年度 · year（本年累计自动重置）' }, { code: 'month', label: '月份数字 · month' }, { code: 'period', label: '月份文本 · period' }] : fieldOptions.value)
const formatOptions = [
  { value: 'number2', label: '小数（两位）' }, { value: 'integer', label: '整数' }, { value: 'percent', label: '百分比' },
  { value: 'date', label: '日期' }, { value: 'text', label: '文本' },
]
const filterOps = [{ value: 'eq', label: '=' }, { value: 'ne', label: '≠' }, { value: 'gt', label: '>' }, { value: 'gte', label: '≥' }, { value: 'lt', label: '<' }, { value: 'lte', label: '≤' }, { value: 'contains', label: '包含' }, { value: 'in', label: '属于（逗号分隔）' }]

function clone<T>(value: T): T { return JSON.parse(JSON.stringify(value)) }
function backToParent() {
  if (scopedWorkspaceId.value) router.push({ name: 'workspace-context-template', params: { workspaceId: scopedWorkspaceId.value, code: templateCode.value } })
  else router.push('/context-templates')
}
function backToUsage() {
  previewResult.value = null
  backToParent()
}
function emptySpec(): any { return { schemaVersion: 1, engine: 'context', code: '', name: '', description: '', dataset: '', parameters: [], repeatRegions: [], lookupCells: [] } }
function freshSpec(ds: any, base: any = {}): any {
  const fields = ds.fields || []
  const date = fields.find((f: any) => f.format === 'date')
  const pk = fields.find((f: any) => f.code === ds.primaryKey) || fields[0]
  const numeric = fields.find((f: any) => f.code === 'confirmed_gross_rub') || fields.find((f: any) => f.format === 'number2' && f.code !== pk?.code) || fields.find((f: any) => ['number2', 'integer', 'percent'].includes(f.format))
  const cols: any[] = []
  const add = (field: any) => { if (field) cols.push({ code: field.code, header: field.label, format: field.format, width: field.format === 'date' ? 120 : 150, binding: { kind: 'field', field: field.code } }) }
  add(pk); if (date && date.code !== pk?.code) add(date); if (numeric && ![pk?.code, date?.code].includes(numeric.code)) add(numeric)
  return {
    schemaVersion: 1, engine: 'context', code: base.code || '', name: base.name || '', description: base.description || '', dataset: ds.code,
    parameters: [], lookupCells: [],
    repeatRegions: [{ id: 'rows', selection: { asOfField: date?.code || null, range: date ? 'throughPeriod' : 'all', filters: [] }, orderBy: [{ field: [ds.primaryKey].includes('seq') ? 'seq' : (fields.find((f: any) => f.code === 'seq')?.code || ds.primaryKey), direction: 'asc' }], columns: cols }],
  }
}
function applyDetail(payload: any, resetPreviewParameters = false) {
  detail.value = payload
  templateCode.value = payload.template.code
  isNew.value = false
  spec.value = clone(payload.draft)
  spec.value.parameters = spec.value.parameters || []
  spec.value.lookupCells = spec.value.lookupCells || []
  for (const r of spec.value.repeatRegions || []) { r.selection = r.selection || {}; r.selection.filters = r.selection.filters || []; r.orderBy = r.orderBy || [] }
  const exportedRegion = spec.value.export?.region
  const exportedIndex = (spec.value.repeatRegions || []).findIndex((r: any) => r?.id === exportedRegion)
  selectedRegionIndex.value = exportedIndex >= 0 ? exportedIndex : 0
  syncCalendarEndMode()
  savedJson.value = JSON.stringify(spec.value)
  periods.value = payload.periods?.length ? payload.periods : periods.value
  if (!periods.value.includes(period.value)) period.value = periods.value[0] || period.value
  // 保存/发布后的 applyDetail 默认保留用户预览参数；只有首次加载/切换模板才传 true 重置。
  syncPreviewParameters(resetPreviewParameters)
  selectedIndex.value = 0
  issues.value = []
}
function syncPreviewParameters(reset = false) {
  const live = new Set<string>()
  for (const p of parameters.value) { live.add(p.code); if (reset || previewParameters[p.code] === undefined) previewParameters[p.code] = p.default ?? '' }
  for (const key of Object.keys(previewParameters)) if (!live.has(key)) delete previewParameters[key]
}
async function loadDataset(code: string) {
  if (!code) return
  const response = await api.dataset(code)
  datasetDetail.value = response.dataset
}
async function loadAll() {
  loading.value = true; errorMsg.value = ''
  try {
    datasets.value = (await api.datasets()).items
    runs.value = []
    if (isNew.value) {
      const ds = datasets.value.find((x) => x.code === route.query.dataset) || datasets.value[0]
      if (!ds) throw new Error('还没有可用 Dataset，请先在「数据集」中导入或登记数据')
      await loadDataset(ds.code)
      spec.value = freshSpec(datasetDetail.value)
    } else {
      const payload = await api.contextTemplate(templateCode.value)
      applyDetail(payload, true)
      previewResult.value = null
      previewedKey.value = null
      await loadDataset(payload.datasetCode)
      runs.value = (await api.contextRuns(templateCode.value)).items
    }
  } catch (e) { errorMsg.value = e instanceof ApiError ? e.message : (e as Error).message || '加载失败' } finally { loading.value = false }
}
function handleError(e: any, fallback: string, silent = false) {
  errorMsg.value = e instanceof ApiError ? e.message : (e as Error).message || fallback
  if (e instanceof ApiError && e.details?.issues) issues.value = e.details.issues
  if (!silent) ElMessage.error(errorMsg.value)
}
async function onDatasetChange() {
  const target = spec.value.dataset
  if (target === datasetDetail.value?.code) return
  try {
    await ElMessageBox.confirm('切换 Dataset 会按新字段重建重复区与计算列，当前未保存的规则会丢失。仅基本信息中的表样编码/名称保留。', '切换数据集', { type: 'warning', confirmButtonText: '切换并重建', cancelButtonText: '取消' })
    const prev = datasetDetail.value?.code
    await loadDataset(target)
    spec.value = freshSpec(datasetDetail.value, { code: spec.value.code, name: spec.value.name, description: spec.value.description })
    selectedRegionIndex.value = 0; previewResult.value = null; previewedKey.value = null; selectedIndex.value = 0; issues.value = []; syncCalendarEndMode()
  } catch { spec.value.dataset = datasetDetail.value?.code || target }
}
function defaultExport() { return !spec.value.export?.templateFile }
function nextPosition() {
  const cols = columns.value.filter((c: any) => c.export !== false)
  return Math.max(0, ...cols.map((c: any) => Number(c.position || 0))) + 1
}
function uniqueCode(prefix: string) {
  const used = new Set(columns.value.map((c: any) => c.code)); let i = 1
  while (used.has(`${prefix}_${i}`)) i += 1
  return `${prefix}_${i}`
}
function addColumn(col: any, index?: number) {
  const target = region.value.columns
  const base = { export: defaultExport(), ...col }
  if (base.export !== false && spec.value.export?.templateFile) base.position = nextPosition()
  target.push(base); selectedIndex.value = target.length - 1; activeExprKey.value = 'expression'
  previewResult.value = null
}
function addField() {
  const used = new Set(columns.value.map((c: any) => c.binding?.kind === 'field' ? c.binding.field : ''))
  const field = fieldOptions.value.find((f) => !used.has(f.code)) || fieldOptions.value[0]
  if (!field) return
  addColumn({ code: uniqueCode(field.code.replace(/[^a-z0-9_]/g, '_').slice(0, 50)), header: field.label, format: field.format, width: field.format === 'date' ? 120 : 150, binding: { kind: 'field', field: field.code } })
}
function numericRefForFormula() {
  return columnRefs.value[0]?.code || (isCalendar.value ? '' : numericFields.value[0]?.code || '')
}
function addFormula() {
  const ref = numericRefForFormula()
  addColumn({ code: uniqueCode('calc'), header: '新计算列', format: 'number2', width: 160, binding: { kind: 'formula', expression: ref ? `[${ref}] * 1` : '0' } })
}
function addWindow() {
  const ref = numericRefForFormula()
  addColumn({ code: uniqueCode('sum_upto'), header: '有序累计', format: 'number2', width: 175, binding: { kind: 'window', op: 'sum', expression: ref ? `[${ref}]` : '', orderBy: clone(region.value.orderBy || [{ field: fieldOptions.value.find((f: any) => f.format === 'date')?.code || datasetDetail.value.primaryKey, direction: 'asc' }]) } })
}
function addMonthColumn() {
  const existing = columns.value.findIndex((c: any) => c.binding?.kind === 'calendar_field')
  if (existing >= 0) { selectedIndex.value = existing; return }
  addColumn({ code: uniqueCode('month'), header: '月份', format: 'date', width: 120, binding: { kind: 'calendar_field', field: 'month_start' } })
}
function addAggregate() {
  addColumn({ code: uniqueCode('monthly_sum'), header: '按月聚合', format: 'number2', width: 165, binding: { kind: 'aggregate', op: 'sum', dateField: dateFields.value[0]?.code || '', expression: '' } })
}
function addFundingMetric(metric = '账面资金余额') {
  const prefix = metric === '账面期初余额' ? 'opening_balance' : 'closing_balance'
  addColumn({ code: uniqueCode(prefix), header: metric, format: 'number2', width: 175, binding: { kind: 'period_metric', resolver: 'funding_metric', metric, scope: '本期' } })
}
async function enableCalendar() {
  if (isCalendar.value) return
  try { await ElMessageBox.confirm('切换为「按月日历」后，将按月份生成连续行，即使某月没有发票也保留该月。原事实行规则会被重置为月份列，之后可重新添加按月聚合、余额度量和累计列。', '启用按月时间分组', { type: 'warning', confirmButtonText: '启用并重置列', cancelButtonText: '取消' }) } catch { return }
  region.value.rowSource = { kind: 'calendar', grain: 'month', start: `${String(period.value).slice(0, 4)}-01`, end: 'throughPeriod' }
  region.value.selection = { range: 'all' }
  region.value.orderBy = [{ field: 'month_start', direction: 'asc' }]
  region.value.columns = [{ code: 'month', header: '月份', format: 'date', width: 120, export: true, binding: { kind: 'calendar_field', field: 'month_start' } }]
  calendarEndUiMode.value = 'throughPeriod'
  selectedIndex.value = 0; previewResult.value = null; issues.value = []; activeExprKey.value = 'expression'
}
async function useRawRows() {
  if (!isCalendar.value) return
  try { await ElMessageBox.confirm('切回「事实行」只会移除当前重复区的连续月份行、月度聚合和资金余额度量，并按 Dataset 原始字段重建当前区规则；其它重复区保持不变。', '切回事实行模式', { type: 'warning', confirmButtonText: '切回并重置当前区', cancelButtonText: '取消' }) } catch { return }
  // 只重建当前重复区，避免多重复区场景下静默丢失其它区。
  const rebuilt = freshSpec(datasetDetail.value).repeatRegions[0]
  if (region.value?.id) rebuilt.id = region.value.id
  spec.value.repeatRegions.splice(selectedRegionIndex.value, 1, rebuilt)
  syncCalendarEndMode()
  selectedIndex.value = 0; previewResult.value = null; previewedKey.value = null; issues.value = []
}
function selectRegion(index: number) {
  if (index < 0 || index >= regions.value.length) return
  selectedRegionIndex.value = index
  selectedIndex.value = 0
  activeExprKey.value = 'expression'
  syncCalendarEndMode()
  const id = regions.value[index]?.id
  if (id) {
    spec.value.export = spec.value.export || {}
    spec.value.export.region = id
  }
}
function uniqueRegionId(): string {
  const used = new Set(regions.value.map((r: any) => String(r.id || '')))
  let serial = regions.value.length + 1
  let id = `region_${serial}`
  while (used.has(id)) { serial += 1; id = `region_${serial}` }
  return id
}
function addRegion() {
  if (!datasetDetail.value) return
  const template = freshSpec(datasetDetail.value).repeatRegions[0]
  template.id = uniqueRegionId()
  spec.value.repeatRegions = [...regions.value, template]
  selectedRegionIndex.value = regions.value.length - 1
  spec.value.export = spec.value.export || {}
  spec.value.export.region = template.id
  selectedIndex.value = 0
  activeExprKey.value = 'expression'
  syncCalendarEndMode()
  previewedKey.value = null
  ElMessage.success(`已新增重复区 ${template.id}，请配置行集与列规则`)
}
function removeRegion() {
  if (regions.value.length <= 1) { ElMessage.warning('至少保留一个重复区'); return }
  const removed = regions.value[selectedRegionIndex.value]
  if (!removed) return
  spec.value.repeatRegions.splice(selectedRegionIndex.value, 1)
  selectedRegionIndex.value = Math.max(0, Math.min(selectedRegionIndex.value, regions.value.length - 1))
  spec.value.export = spec.value.export || {}
  spec.value.export.region = regions.value[selectedRegionIndex.value]?.id || ''
  if (!spec.value.export.region) delete spec.value.export.region
  selectedIndex.value = 0
  syncCalendarEndMode()
  previewedKey.value = null
}
function onRegionIdFocus(target: any) { target._oldId = target.id }
function onRegionIdBlur(target: any) {
  const old = target._oldId; delete target._oldId
  const next = String(target.id || '').trim(); target.id = next
  if (!next) { ElMessage.warning('重复区 ID 不能为空'); target.id = old || 'rows'; return }
  if (regions.value.some((item: any) => item !== target && String(item.id) === next)) { ElMessage.warning(`重复区 ID ${next} 已存在`); target.id = old; return }
  if (old && old !== next && spec.value.export?.region === old) spec.value.export.region = next
}
function moveColumn(index: number, delta: number) {
  const target = index + delta; if (target < 0 || target >= columns.value.length) return
  const [item] = region.value.columns.splice(index, 1); region.value.columns.splice(target, 0, item); selectedIndex.value = target; previewResult.value = null
}
function removeColumn(index: number) {
  region.value.columns.splice(index, 1); selectedIndex.value = Math.max(0, Math.min(selectedIndex.value, region.value.columns.length - 1)); previewResult.value = null
}
function changeKind(kind?: string) {
  const col = selectedColumn.value; if (!col) return
  kind = kind || selectedKind.value
  if (kind === 'field') col.binding = { kind: 'field', field: fieldOptions.value.find((f: any) => f.code === col.code)?.code || fieldOptions.value[0]?.code || '' }
  else if (kind === 'calendar_field') { col.binding = { kind: 'calendar_field', field: 'month_start' }; col.format = 'date' }
  else if (kind === 'aggregate') { col.binding = { kind: 'aggregate', op: 'sum', dateField: dateFields.value[0]?.code || '', expression: '' }; col.format = 'number2' }
  else if (kind === 'formula') { col.binding = { kind: 'formula', expression: numericRefForFormula() ? `[${numericRefForFormula()}] * 1` : '0' }; col.format = ['text', 'date'].includes(col.format) ? 'number2' : col.format; activeExprKey.value = 'expression' }
  else if (kind === 'constant') col.binding = { kind: 'constant', value: '' }
  else if (kind === 'period_metric') { col.binding = { kind: 'period_metric', resolver: 'pl_main_revenue', dateField: region.value.selection?.asOfField || dateFields.value[0]?.code || 'confirm_date', emit: 'last_in_group' }; col.format = 'number2' }
  else if (kind === 'window') { col.binding = { kind: 'window', op: 'sum', expression: numericRefForFormula() ? `[${numericRefForFormula()}]` : '', orderBy: clone(region.value.orderBy || []) }; col.format = ['text', 'date'].includes(col.format) ? 'number2' : col.format }
  previewResult.value = null
}
function insertRef(code: string) {
  const col = selectedColumn.value; if (!col || !['formula', 'window', 'aggregate'].includes(selectedKind.value)) return
  const b = col.binding
  let key: 'expression' | 'numerator' | 'denominator' = 'expression'
  if (selectedKind.value === 'window' && b.op === 'ratio') key = activeExprKey.value === 'denominator' ? 'denominator' : 'numerator'
  const current = String(b[key] || '').trimEnd()
  const token = `[${code}]`
  const separator = current && !/[+\-*/(]$/.test(current) ? ' ' : ''
  b[key] = current + separator + token
  previewResult.value = null
}

const guidedContextVariables = computed(() => columnRefs.value.map((c: any) => ({ code: c.code, name: c.header || c.code, description: c.binding?.expression || '', format: c.format, scope: 'computed', scopeLabel: '已定义计算列' })))
const guidedContextExpression = computed(() => {
  const col = selectedColumn.value; if (!col) return ''
  const b = col.binding || {}
  if (['formula', 'aggregate'].includes(b.kind)) return String(b.expression || '')
  if (b.kind === 'window') return b.op === 'ratio' ? String(activeExprKey.value === 'denominator' ? b.denominator || '' : b.numerator || '') : String(b.expression || '')
  return ''
})
function openContextGuideForNew() { addFormula(); guidedOpen.value = true }
function openContextGuide() { if (!selectedColumn.value) return; guidedOpen.value = true }
function applyContextGuidedPick(payload: any) {
  const col = selectedColumn.value; if (!col || !payload?.expression) return
  const b = col.binding
  let key: 'expression' | 'numerator' | 'denominator' = 'expression'
  if (selectedKind.value === 'window' && b.op === 'ratio') key = activeExprKey.value === 'denominator' ? 'denominator' : 'numerator'
  const before = String(b[key] || '').trim()
  b[key] = payload.expression
  if (['number2', 'integer', 'percent'].includes(payload.format) && (!before || /^\[[a-z0-9_]+\]\s*\*\s*1$/i.test(before))) col.format = payload.format
  previewResult.value = null
  ElMessage.success(`已从“${payload.label}”取数并自动写入公式；可点击校验与预览确认结果`)
}
function onCodeFocus(col: any) { col._oldCode = col.code }
function onCodeBlur(col: any) {
  const old = col._oldCode; delete col._oldCode
  const next = String(col.code || '').trim(); col.code = next
  if (!/^[a-z][a-z0-9_]{1,59}$/.test(next)) { ElMessage.warning('列编码需小写字母开头，只含小写字母/数字/下划线，2–60位'); col.code = old; return }
  if (next !== old && columns.value.some((c: any) => c.code === next && c !== col)) { ElMessage.warning(`列编码 ${next} 已存在`); col.code = old; return }
  if (next === old) return
  // 重复区可引用共同列定义：编码改名时遍历全部重复区，避免其它区留下旧引用。
  for (const r of spec.value.repeatRegions || []) for (const c of r.columns || []) for (const key of ['expression', 'numerator', 'denominator']) {
    const value = c.binding?.[key] as string | undefined
    if (value) c.binding[key] = value.replace(new RegExp(`\\[${old}\\]`, 'g'), `[${next}]`).replace(new RegExp(`\\{\\{\\s*${old}\\s*\\}\\}`, 'g'), `[${next}]`)
  }
}
function addParameter() {
  const used = new Set(parameters.value.map((p: any) => p.code)); let code = 'param_1', i = 1
  while (used.has(code)) { i += 1; code = `param_${i}` }
  spec.value.parameters.push({ code, label: '筛选参数', required: false, default: '' }); syncPreviewParameters()
}
function removeParameter(index: number) {
  const code = spec.value.parameters[index]?.code
  spec.value.parameters.splice(index, 1)
  for (const f of region.value.selection.filters || []) if (f.param === code) { delete f.param; f.value = f.value ?? '' }
  syncPreviewParameters()
}
function addFilter() {
  const target = region.value.selection.filters; target.push({ field: dateFields.value[0]?.code || fieldOptions.value[0]?.code || '', op: 'eq', value: '' })
}
function setFilterMode(condition: any, mode: string) {
  if (mode === 'param') { condition.param = parameters.value[0]?.code || ''; delete condition.value }
  else { delete condition.param; condition.value = condition.value ?? '' }
}
function addOrder(list: any[]) { const used = new Set(list.map((o: any) => o.field)); list.push({ field: fieldOptions.value.find((f: any) => !used.has(f.code))?.code || fieldOptions.value[0]?.code || '', direction: 'asc' }) }
function cleanSpec() {
  const out = clone(spec.value)
  out.code = String(out.code || '').trim().toLowerCase(); out.name = String(out.name || '').trim(); out.description = String(out.description || '').trim()
  for (const r of out.repeatRegions || []) {
    delete r._oldId
    for (const f of r.selection?.filters || []) { for (const key of Object.keys(f)) if (key.startsWith('_')) delete f[key]; if (f.param === undefined) delete f.param; if (f.value === undefined) delete f.value }
    for (const c of r.columns || []) { delete c._oldCode }
  }
  return out
}
async function validateNow(silent = false) {
  busy.value = 'validate'; errorMsg.value = ''
  try {
    const response = await api.validateContextSpec(cleanSpec()); issues.value = response.validation.issues || []
    if (!response.validation.ok) { errorMsg.value = `发现 ${issues.value.length} 个规则问题`; if (!silent) ElMessage.warning(errorMsg.value) }
    else if (!silent) ElMessage.success('字段规则静态校验通过')
    return response.validation.ok
  } catch (e) { handleError(e, '校验失败', silent); return false } finally { busy.value = '' }
}
async function saveDraft(silent = false) {
  const clean = cleanSpec()
  if (!/^[a-z][a-z0-9_]{2,60}$/.test(clean.code)) { errorMsg.value = '表样编码需小写字母开头，只含小写字母/数字/下划线，长度3–60。'; if (!silent) ElMessage.error(errorMsg.value); return false }
  if (!clean.name) { errorMsg.value = '请填写表样名称。'; if (!silent) ElMessage.error(errorMsg.value); return false }
  busy.value = 'save'; errorMsg.value = ''
  try {
    let payload: any
    if (!detail.value) {
      const response = await api.createContextTemplate({ code: clean.code, name: clean.name, description: clean.description, workspaceId: datasetDetail.value.workspaceId, spec: clean })
      payload = response.template
      applyDetail(payload); await loadDataset(payload.datasetCode)
      // 首次保存后仅规范化地址栏，不触发同组件的路由重建，避免正在进行的预览被重新加载清空。
      window.history.replaceState(window.history.state, '', `/context-templates/${encodeURIComponent(payload.template.code)}/edit`)
    } else {
      const response = await api.saveContextDraft(templateCode.value, { spec: clean, baseRevision: detail.value.draftRevision }); payload = response.template; applyDetail(payload)
    }
    previewResult.value = null; previewedKey.value = null; issues.value = []
    if (!silent) ElMessage.success(`草稿已保存 · r${detail.value.draftRevision}${detail.value.publishedVersion ? `（已发布 v${detail.value.publishedVersion} 不变）` : ''}`)
    return true
  } catch (e) { handleError(e, '保存草稿失败', silent); return false } finally { busy.value = '' }
}
async function runPreview() {
  if (dirty.value || !detail.value) { if (!(await saveDraft(true))) return }
  // 保存后立即固化本次请求期间与参数；预览期间控件再变化会让 key 不再匹配并标为失效。
  const requestKey = currentPreviewKey.value
  const requestPayload = { period: period.value, parameters: { ...previewParameters } }
  busy.value = 'preview'; errorMsg.value = ''
  try {
    const response = await api.previewContext(templateCode.value, {
      period: requestPayload.period,
      parameters: requestPayload.parameters,
    })
    previewResult.value = response
    previewedKey.value = requestKey
    ElMessage.success(`预览成功 · ${previewRegion.value?.rowCount ?? 0} 行 · Dataset v${response.datasetVersion}`)
  } catch (e) { handleError(e, '预览失败') } finally { busy.value = '' }
}
async function publishTemplate() {
  if (dirty.value || !detail.value) { if (!(await saveDraft(true))) return }
  busy.value = 'publish'; errorMsg.value = ''
  try {
    const response = await api.publishContextTemplate(templateCode.value, detail.value.draftRevision)
    applyDetail(response.template); previewResult.value = null; previewedKey.value = null
    ElMessage.success(`已发布 v${detail.value.publishedVersion}。现在可生成正式结果快照。`)
  } catch (e) { handleError(e, '发布失败') } finally { busy.value = '' }
}
async function generateOfficial() {
  if (!detail.value?.publishedVersion) { ElMessage.warning('请先发布一个版本'); return }
  if (dirty.value) { ElMessage.warning('草稿有未保存修改；正式结果按已发布版本生成，请先保存并发布新版本'); return }
  busy.value = 'run'; errorMsg.value = ''
  const requestKey = currentPreviewKey.value
  const requestPeriod = period.value
  const requestParameters = { ...previewParameters }
  try {
    const response = await api.runContext(templateCode.value, requestPeriod, requestParameters)
    previewResult.value = response.result
    // 正式快照与本次控件绑定；之后修改期间/参数/规则会立即使其失效，不能再用旧 runId 导出。
    previewedKey.value = requestKey
    runs.value = (await api.contextRuns(templateCode.value)).items
    ElMessage.success(`正式快照已保存 · 模板 v${response.result.templateVersion} / Dataset v${response.result.datasetVersion}`)
  } catch (e) { handleError(e, '生成正式结果失败') } finally { busy.value = '' }
}
async function exportExcel() {
  if (!detail.value) { ElMessage.warning('请先保存草稿'); return }
  if (dirty.value) { ElMessage.warning('请先保存草稿再导出'); return }
  if (previewStale.value) { ElMessage.warning('预览已失效：报告期间、参数或规则已变化，请重新预览后再导出'); return }
  busy.value = 'export'; errorMsg.value = ''
  try {
    const payload: any = { period: period.value, parameters: { ...previewParameters } }
    if (previewResult.value?.mode === 'official' && previewResult.value.runId) payload.runId = previewResult.value.runId
    const { blob, filename } = await api.downloadContextExcel(templateCode.value, payload)
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    ElMessage.success(`已导出 ${filename}`)
  } catch (e) { handleError(e, '导出失败') } finally { busy.value = '' }
}
function display(value: any, fmt: string) {
  if (value === null || value === undefined || value === '') return '—'
  if (fmt === 'percent') return `${(Number(value) * 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
  if (fmt === 'number2') { const n = Number(value); return Number.isFinite(n) ? n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : String(value) }
  if (fmt === 'integer') { const n = Number(value); return Number.isFinite(n) ? n.toLocaleString('en-US') : String(value) }
  return String(value)
}
function bindingSummary(col: any) {
  const b = col.binding || {}
  if (b.kind === 'field') return `字段 · ${b.field}`
  if (b.kind === 'calendar_field') return `日历 · ${b.field || 'month_start'}`
  if (b.kind === 'aggregate') return `Σ月 · ${b.op || 'sum'}(${b.expression || '全部行'}) · 按${b.dateField || '日期'}`
  if (b.kind === 'formula') return `ƒx ${b.expression || '未填写'}`
  if (b.kind === 'constant') return `常量 · ${b.value ?? ''}`
  if (b.kind === 'period_metric') return b.resolver === 'funding_metric' ? `期间度量 · 资金 ${b.metric || ''} · ${b.scope || '本期'}` : '期间度量 · PL 当月主营收入'
  if (b.kind === 'window') return ({ sum: 'Σ↑ SUM_UPTO', ratio: '÷ RATIO_UPTO', count: '# COUNT_UPTO' } as any)[b.op] || '累计度量'
  return ''
}
function bindingAccent(kind: string) { return ({ field: 'field', formula: 'formula', constant: 'constant', period_metric: 'period', window: 'window', calendar_field: 'constant', aggregate: 'aggregate' } as any)[kind] || 'field' }
onBeforeRouteLeave(async () => { if (!dirty.value) return true; try { await ElMessageBox.confirm('当前表样有未保存的规则修改，离开后会丢失。确定离开吗？', '离开表样编辑器', { type: 'warning', confirmButtonText: '离开', cancelButtonText: '继续编辑' }); return true } catch { return false } })
onMounted(loadAll)
</script>

<template>
  <div class="ce-page page-wrap">
    <div class="ce-topline"><button type="button" class="ce-back" @click="backToParent"><el-icon><ArrowLeft /></el-icon>{{ scopedWorkspaceId ? '返回上下文表样' : '返回表样工作台' }}</button></div>
    <div v-if="loading" class="surface-card ce-loading">正在打开上下文表样设计器…</div>
    <div v-else-if="errorMsg && !spec.dataset" class="surface-card ce-loading error"><strong>无法打开编辑器</strong><span>{{ errorMsg }}</span><el-button @click="loadAll">重试</el-button></div>
    <template v-else>
      <div class="ce-heading"><div><div class="page-kicker">CONTEXT TEMPLATE DESIGNER</div><h1 class="page-title">{{ isNew ? '新建上下文表样' : spec.name || '编辑上下文表样' }}</h1><p class="page-desc">选 Dataset → 定重复区 → 为每列选择字段或计算方法 → 预览 → 草稿 → 发布 → 正式快照。累计基于源表上下文，不依赖输出上一行。</p></div><div class="ce-state"><span class="state-pill" :class="{ dirty, live: detail?.publishedVersion }">{{ dirty ? '有未保存修改' : detail ? '草稿已保存' : '新建草稿' }}</span><small v-if="detail">草稿 r{{ detail.draftRevision }} · 已发布 v{{ detail.publishedVersion || '—' }}</small><small v-else>填写规则后保存为第一版草稿</small></div></div>
      <div class="surface-card ce-actions"><div class="action-status"><span v-if="busy" class="working"><el-icon class="is-loading"><RefreshRight /></el-icon>{{ busy === 'save' ? '保存中…' : busy === 'preview' ? '计算预览…' : busy === 'publish' ? '校验并发布…' : busy === 'run' ? '生成正式快照…' : busy === 'validate' ? '校验规则…' : '导出中…' }}</span><span v-else-if="issues.length" class="issue-count">发现 {{ issues.length }} 个问题</span><span v-else class="ready"><el-icon><CircleCheck /></el-icon>规则编辑就绪</span></div><div class="action-buttons"><el-button plain :loading="busy === 'validate'" :disabled="busy !== '' && busy !== 'validate'" @click="validateNow(false)"><el-icon><CircleCheck /></el-icon>校验字段规则</el-button><el-button plain :loading="busy === 'save'" :disabled="busy !== '' && busy !== 'save'" @click="saveDraft(false)"><el-icon><Document /></el-icon>保存草稿</el-button><el-button type="primary" plain :loading="busy === 'preview'" :disabled="busy !== '' && busy !== 'preview'" @click="runPreview"><el-icon><View /></el-icon>预览结果</el-button><el-button type="warning" plain :loading="busy === 'publish'" :disabled="busy !== '' && busy !== 'publish' || isNew" @click="publishTemplate"><el-icon><Promotion /></el-icon>发布为新版本</el-button><el-button type="primary" :loading="busy === 'run'" :disabled="busy !== '' && busy !== 'run' || !detail?.publishedVersion" @click="generateOfficial"><el-icon><CircleCheck /></el-icon>生成正式快照</el-button><el-button plain :loading="busy === 'export'" :disabled="busy !== '' && busy !== 'export' || isNew || previewStale" @click="exportExcel"><el-icon><Download /></el-icon>导出 Excel</el-button></div></div>
      <div v-if="errorMsg || issues.length" class="ce-feedback"><div v-if="errorMsg" class="ce-error"><el-icon><Document /></el-icon><span>{{ errorMsg }}</span><button type="button" @click="errorMsg = ''">×</button></div><div v-if="issues.length" class="issue-list"><button v-for="(item, i) in issues.slice(0, 6)" :key="i" type="button" :title="item.path" @click="errorMsg = item.message"><code>{{ item.code }}</code>{{ item.message }}<small>{{ item.path }}</small></button></div></div>

      <section class="surface-card step-card"><div class="step-head"><span>01</span><div><h3>基本信息与数据资产</h3><p>Dataset 决定可用字段；表样只保存规则，不复制事实数据。</p></div></div><div class="basic-grid"><label><span>表样编码 <em>*</em></span><input v-model="spec.code" :disabled="!isNew" placeholder="例如 cost_budget_detail" /><small>小写字母开头，3–60位；创建后不可修改。</small></label><label><span>表样名称 <em>*</em></span><input v-model="spec.name" placeholder="客户能识别的报表名称" /></label><label class="wide"><span>说明</span><input v-model="spec.description" placeholder="这并张表回答什么业务问题、适用于什么期间" /></label><label><span>Dataset 数据资产 <em>*</em></span><select v-model="spec.dataset" :disabled="!datasetDetail" @change="onDatasetChange"><option v-for="ds in datasets" :key="ds.code" :value="ds.code">{{ ds.name }} · {{ ds.code }} · {{ ds.fieldCount }}字段 · v{{ ds.currentVersion }}</option></select><small v-if="datasetDetail">主键 <code>{{ datasetDetail.primaryKey }}</code> · 工作区 #{{ datasetDetail.workspaceId }} · 版本固定于正式运行</small></label></div></section>

      <section class="surface-card step-card"><div class="step-head"><span>02</span><div><h3>重复区与筛选上下文</h3><p>重复区决定展示哪些事实行、按什么排序。窗口累计始终读取完整范围（as-of 期末），筛选只改变展示行。</p></div><div class="region-id"><label>重复区 ID<input v-model="region.id" placeholder="rows" @focus="onRegionIdFocus(region)" @blur="onRegionIdBlur(region)" /></label></div></div>
        <div class="region-bar">
          <span class="region-bar-label">重复区（{{ regions.length }}）</span>
          <button v-for="(r, i) in regions" :key="i" type="button" class="region-tab" :class="{ active: i === selectedRegionIndex }" @click="selectRegion(i)"><strong>{{ r.id || `区 ${i + 1}` }}</strong><em>{{ (r.columns || []).length }} 列</em></button>
          <button type="button" class="region-add" @click="addRegion"><el-icon><Plus /></el-icon>新增重复区</button>
          <button v-if="regions.length > 1" type="button" class="region-remove" @click="removeRegion">删除当前区</button>
          <span class="region-hint">当前预览/导出区：<b>{{ region.id }}</b>（切换重复区会同时设为导出区，保存草稿后生效）</span>
        </div>
        <div class="context-grid">
          <div class="subcard"><div class="sub-head"><strong>行集范围</strong><small>ROWS(context)</small></div><div class="source-mode"><button type="button" :class="{ active: !isCalendar }" @click="useRawRows">事实行模式</button><button type="button" :class="{ active: isCalendar }" @click="enableCalendar">按月日历 · 连续月份</button><span>{{ isCalendar ? 'CALENDAR(month)' : 'FACT ROWS' }}</span></div><template v-if="!isCalendar">
<div class="form-grid"><label><span>取行方式</span><select v-model="region.selection.range"><option value="throughPeriod">截至期末全历史（项目开累）</option><option value="currentPeriod">仅当前报告期间（本月明细）</option><option value="all">全部事实行（不按期间截断）</option></select></label><label><span>业务日期字段</span><select v-model="region.selection.asOfField"><option :value="null">（无日期字段）</option><option v-for="f in fieldOptions" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label><label><span>排序字段</span><select v-if="region.orderBy[0]" v-model="region.orderBy[0].field"><option v-for="f in fieldOptions" :key="f.code" :value="f.code">{{ f.label }}（{{ f.code }}）</option></select><small>多字段排序由 API/高级定义支持；常用主排序在此编辑。</small></label><label><span>方向</span><select v-if="region.orderBy[0]" v-model="region.orderBy[0].direction"><option value="asc">升序 ASC</option><option value="desc">降序 DESC</option></select></label></div>
            <div class="param-head"><strong>报表参数</strong><small>与事实表分离，例如手填发票号</small><button type="button" @click="addParameter"><el-icon><Plus /></el-icon>添加参数</button></div><div v-if="!parameters.length" class="empty-hint">没有参数：完全按期间自动取行即可。</div><div v-for="(p, i) in parameters" :key="i" class="param-row"><input v-model="p.code" placeholder="编码，如 invoice_no" @change="syncPreviewParameters()" /><input v-model="p.label" placeholder="显示名，如 发票号" /><input v-model="p.default" placeholder="默认值（可选）" /><label class="check"><input v-model="p.required" type="checkbox" />必填</label><button type="button" title="删除参数" @click="removeParameter(i)"><el-icon><Delete /></el-icon></button></div>
            </template>
            <template v-else>
              <div class="calendar-banner"><strong>时间分组 · 每月一行</strong><p>不再逐张发票输出，而是从起始月到结束月生成连续月份行；无发票/无收款的月份也会保留，金额显式为 0。月份行提供 <code>month_start / month_end / period / year / month / month_index</code>，可供公式引用或作为年度累计分区。</p></div>
              <div class="form-grid calendar-settings"><label><span>起始月份 *</span><input v-model="region.rowSource.start" placeholder="YYYY-MM，例如 2021-10" /></label><label><span>结束月份</span><select :value="calendarEndUiMode" @change="onCalendarEndModeChange"><option value="throughPeriod">跟随报告期末（推荐）</option><option value="fixed">固定结束月份</option></select></label><label v-if="calendarEndUiMode === 'fixed'"><span>固定结束月份</span><input v-model="region.rowSource.end" placeholder="YYYY-MM，例如 2026-06" /></label><label class="granularity-field"><span>时间粒度</span><el-select :model-value="'month'" disabled class="granularity-select" aria-label="时间粒度（固定为按月连续无缺口）"><el-option label="按月 · 连续无缺口" value="month" /></el-select><small>日历按月展开，无票据月份保留为 0</small></label></div>
              <p class="calendar-hint">预览期间为 {{ period }}；较早的起始月保留历史，较晚的结束月自动跟随报告期。跨期资金余额缺失时预览会提示而不静默按 0。</p>
            </template>
          </div>
<template v-if="!isCalendar">
          <div class="subcard"><div class="sub-head"><strong>展示行筛选 <small>可选</small></strong><button type="button" @click="addFilter"><el-icon><Plus /></el-icon>添加筛选</button></div><div v-if="!region.selection.filters.length" class="empty-hint">不额外筛选：输出范围内全部行。<br />需要“手填发票号取一行”时，添加等值条件并选择“报表参数”。</div><div v-for="(f, i) in region.selection.filters" :key="i" class="filter-row"><select v-model="f.field"><option v-for="x in fieldOptions" :key="x.code" :value="x.code">{{ x.label }} · {{ x.code }}</option></select><select v-model="f.op"><option v-for="op in filterOps" :key="op.value" :value="op.value">{{ op.label }}</option></select><select :value="f.param ? 'param' : 'literal'" @change="setFilterMode(f, ($event.target as HTMLSelectElement).value)"><option value="literal">字面值</option><option value="param" :disabled="!parameters.length">报表参数</option></select><select v-if="f.param !== undefined" v-model="f.param"><option v-for="p in parameters" :key="p.code" :value="p.code">{{ p.label || p.code }}</option></select><input v-else v-model="f.value" placeholder="比较值" /><button type="button" title="删除条件" @click="region.selection.filters.splice(i, 1)"><el-icon><Delete /></el-icon></button></div><div class="dax-note"><strong>上下文提示</strong><p><code>ROWS</code> 只决定展示哪些行。<code>SUM_UPTO</code> / <code>RATIO_UPTO</code> 的分母/累计基数来自通过日期截止的全部事实行，即使只展示本月2行或手填某一张票，累计仍按项目历史计算。</p></div></div>
          </template>
          <div v-else class="subcard"><div class="sub-head"><strong>时间上下文与度量</strong><small>CALENDAR · ITERATOR · WINDOW</small></div>
            <div class="calendar-guide"><div><b>1</b><p><strong>日历列</strong><span>月份 / 年 / 月序号来自时间轴，不依赖原始事实行。</span></p></div><div><b>2</b><p><strong>按月聚合</strong><span>按确认日期或收款日期归月，对每条源行的表达式求值后 SUM / COUNT / AVG。</span></p></div><div><b>3</b><p><strong>期间度量</strong><span>可直接引用资金模型的账面资金余额、期初余额等，自动取当前月份的值。</span></p></div><div><b>4</b><p><strong>有序累计</strong><span>年度累计按 <code>year</code> 分区自动重置；开累不分区。顺序始终按月升序，不读取上一输出行。</span></p></div></div>
            <div class="dax-note"><strong>倒挤与聚合示例</strong><p><code>SUMX(FILTER(rows, month(date)=...), [eff_received_gross] * [receipt_rate_frozen])</code> → 本月收款。<br /><code>[opening_balance] + [received_current] - [closing_balance]</code> → 本月付款。</p></div>
          </div>
        </div>
      </section>

      <section class="surface-card step-card rule-section"><div class="step-head"><span>03</span><div><h3>字段与计算规则</h3><p>左表是重复区的输出/辅助列；右侧为客户化规则面板。公式兼容 DAX 风格 <code>[列编码]</code>，支持 <code>IF / DIVIDE / ROUND / ABS / MIN / MAX</code> 与四则比较。</p></div></div>
        <div class="rules-layout">
          <div class="column-panel"><div class="column-toolbar"><strong>{{ columns.length }} 列</strong><div><template v-if="!isCalendar"><button type="button" @click="addField"><el-icon><Plus /></el-icon>来源字段</button></template><template v-else><button type="button" @click="addMonthColumn"><el-icon><Plus /></el-icon>月份列</button><button type="button" @click="addAggregate"><el-icon><Plus /></el-icon>按月聚合</button><button type="button" @click="addFundingMetric('账面资金余额')"><el-icon><Plus /></el-icon>余额度量</button></template><button type="button" @click="addFormula"><el-icon><Plus /></el-icon>行内公式</button><button type="button" class="guided-context-button" @click="openContextGuideForNew"><el-icon><Coin /></el-icon>取数向导 · 新建计算列</button><button type="button" @click="addWindow"><el-icon><Plus /></el-icon>累计度量</button></div></div><div class="column-list"><div v-for="(col, i) in columns" :key="i" class="column-item" :class="{ active: i === selectedIndex, hidden: col.export === false }" @click="selectedIndex = i"><span class="drag-index">{{ i + 1 }}</span><div class="col-main"><div><strong>{{ col.header || '未命名' }}</strong><code>{{ col.code }}</code><em :class="bindingAccent(col.binding?.kind)">{{ ({ field: '字段', formula: 'ƒx 公式', constant: '常量', period_metric: '期间', window: '累计', calendar_field: '日历', aggregate: '月聚合' } as any)[col.binding?.kind] }}</em></div><small>{{ bindingSummary(col) }}</small></div><div class="col-ops" @click.stop><button type="button" title="上移" :disabled="i === 0" @click="moveColumn(i, -1)"><el-icon><ArrowUp /></el-icon></button><button type="button" title="下移" :disabled="i === columns.length - 1" @click="moveColumn(i, 1)"><el-icon><ArrowDown /></el-icon></button><button type="button" title="删除列" @click="removeColumn(i)"><el-icon><Delete /></el-icon></button></div></div><div v-if="!columns.length" class="empty-hint">还没有列。使用上方按钮添加来源字段或计算列。</div></div>
          </div>
          <div v-if="selectedColumn" class="rule-inspector"><div class="inspector-head"><div><small>正在编辑第 {{ selectedIndex + 1 }} 列</small><strong>{{ selectedColumn.header || selectedColumn.code }}</strong></div><el-tag size="small" :type="selectedKind === 'window' ? 'warning' : selectedKind === 'formula' ? 'success' : 'info'">{{ kindOptions.find((k) => k.value === selectedKind)?.label }}</el-tag></div>
            <div class="inspector-grid"><label><span>列编码</span><input v-model="selectedColumn.code" @focus="onCodeFocus(selectedColumn)" @blur="onCodeBlur(selectedColumn)" /></label><label><span>显示表头</span><input v-model="selectedColumn.header" placeholder="输出到表样的列名" /></label><label><span>展示格式</span><select v-model="selectedColumn.format"><option v-for="f in formatOptions" :key="f.value" :value="f.value">{{ f.label }}</option></select></label><label><span>列宽 px</span><input v-model.number="selectedColumn.width" type="number" min="60" max="360" /></label></div>
            <div class="binding-tabs"><button v-for="k in visibleKindOptions" :key="k.value" type="button" :class="{ active: selectedKind === k.value }" :title="k.hint" @click="changeKind(k.value)">{{ ({ field: '字段', formula: '行内公式', constant: '常量', period_metric: '期间度量', window: '累计度量', calendar_field: '日历字段', aggregate: '按月聚合' } as any)[k.value] }}</button><label class="export-check"><input v-model="selectedColumn.export" type="checkbox" :true-value="true" :false-value="false" />参与导出</label></div>
            <div v-if="selectedKind === 'calendar_field'" class="binding-body"><p class="body-hint">从连续时间轴取值，即使当月没有发票也生成一行。建议首列使用「月份月初日期」，格式为日期。</p><label class="wide-field"><span>日历字段</span><select v-model="selectedColumn.binding.field"><option v-for="f in calendarFieldOptions" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label></div>
            <div v-else-if="selectedKind === 'aggregate'" class="binding-body"><div class="window-banner aggregate-banner"><strong>按月迭代聚合 · SUMX / FILTER 的受控等价</strong><p>用「归月日期字段」把 Dataset 源行归到当前月份，在每条源记录的行上下文逐行求值 expression，再做 SUM / COUNT / AVG / MIN / MAX。无源行时 SUM 为 0，AVG 为空；展示月份不会改变聚合范围。</p></div><div class="form-grid"><label><span>聚合操作</span><select v-model="selectedColumn.binding.op"><option value="sum">SUM · 求和</option><option value="count">COUNT · 计行数</option><option value="average">AVERAGE · 平均</option><option value="min">MIN · 最小</option><option value="max">MAX · 最大</option></select></label><label><span>归月日期字段</span><select v-model="selectedColumn.binding.dateField"><option v-for="f in dateFields" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label></div><label class="wide-field expr-margin"><span>逐行表达式（源记录行上下文）</span><textarea v-model="selectedColumn.binding.expression" class="expr-area dax" rows="3" spellcheck="false" placeholder="例如：[eff_received_gross] * [receipt_rate_frozen]" @focus="activeExprKey = 'expression'" /></label><div class="ref-groups"><div><small>插入 Dataset 数值来源字段</small><div class="ref-chips"><button v-for="f in fieldRefs" :key="f.code" type="button" :title="f.label" @click="insertRef(f.code)">{{ f.label }}</button></div></div></div><p class="body-hint">例：收款按收款日期归月，表达式 <code>[eff_received_gross] * [receipt_rate_frozen]</code>；确认含税按确认日期归月，表达式 <code>[confirmed_gross_rub] * [confirm_rate_frozen]</code>，不含税用 <code>[eff_net] * [confirm_rate_frozen]</code>。</p></div>
            <div v-else-if="selectedKind === 'field'" class="binding-body"><p class="body-hint">从当前 Dataset 的语义字段直接取值；字段目录的类型、单位与原始列保持一致。</p><label class="wide-field"><span>Dataset 字段</span><select v-model="selectedColumn.binding.field"><option v-for="f in fieldOptions" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }} · {{ f.format }}</option></select></label></div>
            <div v-else-if="selectedKind === 'formula'" class="binding-body"><div class="expr-label"><span>行内公式 <small>当前行的字段 / 已定义计算列与函数</small></span><span><code>IF</code><code>DIVIDE</code><code>ROUND</code><code>ABS</code><code>MIN</code><code>MAX</code></span></div><button type="button" class="guided-context-inline" @click="openContextGuide"><el-icon><Coin /></el-icon><span><strong>不会写公式？打开取数向导</strong><small>选择业务字段、换算方式及与现有表达式的加减乘除，自动写入，不需要输入字段编码。</small></span><b>选择数据 →</b></button><textarea v-model="selectedColumn.binding.expression" class="expr-area dax" rows="4" spellcheck="false" placeholder="例如：ROUND([确认进度（含税）] * [确认汇率], 2)&#10;或：IF([余额] &gt; 0, [余额], 0)&#10;实际使用列编码：[confirmed_gross_rub] * [confirm_rate_frozen]" @focus="activeExprKey = 'expression'" /><div class="ref-groups"><div v-if="!isCalendar"><small>插入来源数值字段</small><div class="ref-chips"><button v-for="f in fieldRefs" :key="f.code" type="button" :title="f.label" @click="insertRef(f.code)">{{ f.label }}</button></div></div><div v-if="columnRefs.length"><small>插入已定义的计算列（自动处理前向引用/环校验）</small><div class="ref-chips"><button v-for="c in columnRefs" :key="c.code" type="button" :title="c.header" @click="insertRef(c.code)">{{ c.header || c.code }}</button></div></div></div><p class="body-hint">分式请用 <code>DIVIDE(分子, 分母)</code>，分母为 0 返回空值「—」；/ 直接除零会报错。修改列编码会自动替换其它公式对它的引用。</p></div>
            <div v-else-if="selectedKind === 'constant'" class="binding-body"><label class="wide-field"><span>常量值</span><input v-model="selectedColumn.binding.value" placeholder="文本或数字，按展示格式解析" /></label><p class="body-hint">固定值不随 Dataset 行变化，例如合同约定收款比例 90%。</p></div>
            <div v-else-if="selectedKind === 'period_metric'" class="binding-body">
              <template v-if="binding.resolver === 'funding_metric'"><div class="metric-card funding-card"><span class="metric-icon"><el-icon><Coin /></el-icon></span><div><strong>资金模型 · {{ binding.metric || '请选择指标' }} · {{ binding.scope || '本期' }}</strong><p>按当前日历行的月份读取平台全局资金情况表的“本期”指标，不复制到 Dataset。账面期初余额 = 当月月初余额，账面资金余额 = 当月月末余额；本月付款可由「期初余额 + 本月收款 − 期末余额」倒挤。</p></div></div><div class="form-grid metric-config"><label><span>资金指标</span><select v-model="binding.metric"><option v-for="m in fundingMetrics" :key="m" :value="m">{{ m }}</option></select></label><label><span>取值口径</span><select v-model="binding.scope"><option value="本期">本期 · 当月金额</option><option value="项目开累">项目开累 · 累计金额</option></select></label></div><p class="body-hint">资金期间度量是跨数据域的上下文度量，由当前月份驱动。若某月资金表未导入，预览将给出 warning 并显示「—」，不会静默当 0。</p></template>
              <template v-else><div class="metric-card"><span class="metric-icon"><el-icon><DataAnalysis /></el-icon></span><div><strong>当月主营业务收入（PL）</strong><p>按月份取 Entries 凭证损益，属于报告期间度量，不是发票事实字段。按日历输出时每月一行直接承载；原始发票行的兼容模式仍输出在该月最后一张发票行。</p></div></div><label class="wide-field"><span>承载日期字段（原始事实行兼容模式）</span><select v-model="binding.dateField" :disabled="isCalendar"><option v-for="f in dateFields" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label><p v-if="isCalendar" class="body-hint">当前是日历行，直接使用月份取值，无需“最后一行承载”。若要引用资金余额，请在工具栏点「余额度量」再选择具体指标。</p></template>
            </div>
            <div v-else-if="selectedKind === 'window'" class="binding-body"><div class="window-banner"><strong>有序累计度量</strong><p>等价于按项目分区的窗口函数：<code>SUM([表达式]) OVER (ORDER BY 排序字段 ROWS UNBOUNDED PRECEDING)</code>，再按报告期末截断并映射到当前行（发票或月份）。它不读取上一“输出行”，所以隐藏行/筛选后口径不变。</p></div><div class="form-grid"><label><span>累计操作</span><select v-model="selectedColumn.binding.op"><option value="sum">SUM_UPTO · 有序累计</option><option value="ratio">RATIO_UPTO · 累计比率</option><option value="count">COUNT_UPTO · 有序计数</option></select></label><label><span>累计排序字段</span><select v-if="selectedColumn.binding.orderBy?.[0]" v-model="selectedColumn.binding.orderBy[0].field"><option v-for="f in orderFieldOptions" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label><label><span>累计方向</span><select v-if="selectedColumn.binding.orderBy?.[0]" v-model="selectedColumn.binding.orderBy[0].direction"><option value="asc">升序 ASC</option><option value="desc">降序 DESC</option></select></label></div><template v-if="selectedColumn.binding.op === 'ratio'"><div class="ratio-grid"><label><span>分子表达式（逐行求值后累计）</span><textarea v-model="selectedColumn.binding.numerator" class="expr-area dax" rows="2" spellcheck="false" placeholder="[received_total]" @focus="activeExprKey = 'numerator'" /></label><label><span>分母表达式</span><textarea v-model="selectedColumn.binding.denominator" class="expr-area dax" rows="2" spellcheck="false" placeholder="[booked_gross]" @focus="activeExprKey = 'denominator'" /></label></div><p class="body-hint">累计比率 = Σ分子 ÷ Σ分母；分母累计为0返回「—」。可用于计量收款比、营业收现率、预算执行率等。</p></template><template v-else><label class="wide-field"><span>{{ selectedColumn.binding.op === 'count' ? '计数条件表达式（留空=计所有行）' : '逐行表达式（对范围内每行求值，再累计）' }}</span><textarea v-model="selectedColumn.binding.expression" class="expr-area dax" rows="3" spellcheck="false" placeholder="例如：[receivable_progress] - [received_total]" @focus="activeExprKey = 'expression'" /></label></template><div class="ref-groups"><div v-if="!isCalendar"><small>插入数值来源字段（事实行模式）</small><div class="ref-chips"><button v-for="f in fieldRefs" :key="f.code" type="button" @click="insertRef(f.code)">{{ f.label }}</button></div></div><div><small>插入行内计算列（先按当前行计算，再累计）</small><div class="ref-chips"><button v-for="c in columnRefs" :key="c.code" type="button" @click="insertRef(c.code)">{{ c.header || c.code }}</button></div></div></div><label class="wide-field partition"><span>分区字段（可选，多选）</span><select v-model="selectedColumn.binding.partitionBy" multiple><option v-for="f in partitionOptions" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select><small>不选=全表一个分区（例如项目开累）；选合同/项目字段可重置分区。</small></label></div>
            <div class="inspector-foot"><span>列 ID <code>{{ selectedColumn.code }}</code> · {{ selectedColumn.width }} px · {{ selectedColumn.export === false ? '仅辅助计算，不导出' : '参与导出' }}</span></div>
          </div>
          <div v-else class="rule-inspector empty"><el-icon :size="26"><Tickets /></el-icon><strong>选择左侧一列编辑规则</strong><span>或从上方添加来源字段、行内公式、有序累计度量。</span></div>
        </div>
      </section>

      <section class="surface-card step-card preview-card"><div class="step-head"><span>04</span><div><h3>校验、草稿预览与发布</h3><p>预览按当前草稿现场计算，不固化快照；发布固定字段规则版本，之后生成正式结果并固定 Dataset 版本。</p></div><div class="preview-controls"><label>报告期间<el-select v-model="period" size="small" style="width:132px"><el-option v-for="p in periods" :key="p" :label="periodText(p)" :value="p" /></el-select></label><label v-for="p in parameters" :key="p.code">{{ p.label || p.code }}<el-input v-model="previewParameters[p.code]" size="small" clearable style="width:180px" placeholder="预览参数值" /></label><el-button type="primary" size="small" :loading="busy === 'preview'" @click="runPreview">预览草稿</el-button></div></div>
        <div v-if="previewStale" class="preview-stale"><strong>预览已失效</strong><span>报告期间、预览参数或规则草稿已变化，旧结果仅供对照，不能用于导出。请重新点击「预览草稿」。</span></div>
        <div v-if="!previewResult" class="editor-empty"><el-icon :size="26"><View /></el-icon><strong>还没有预览结果</strong><span>点击「预览草稿」会先保存未保存修改，再按真实 Dataset 数据检查并展示每一列的结果。</span></div><template v-else><div class="preview-meta" :class="{ stale: previewStale }"><span>期间 <b>{{ previewResult.period || '—' }}</b></span><span>重复区 <b>{{ region.id }}</b></span><span><b>{{ previewRegion?.rowCount ?? 0 }}</b> 输出行</span><span><b>{{ previewRegion?.scopeRowCount ?? 0 }}</b> 读取范围行</span><span>Dataset <b>{{ previewResult.datasetCode }} v{{ previewResult.datasetVersion }}</b></span><span v-if="isOfficial" class="official">正式快照 v{{ previewResult.templateVersion }} · {{ previewResult.runId }}</span><span v-else>草稿预览·未发布/不影响正式结果</span></div><div v-if="previewResult.warnings?.length" class="preview-warn">{{ previewResult.warnings.join('；') }}</div><div class="preview-table-wrap" :class="{ stale: previewStale }"><table class="preview-table"><thead><tr><th class="idx">#</th><th v-for="c in previewRegion?.columns || []" :key="c.code">{{ c.header }}<code>{{ c.code }}</code></th></tr></thead><tbody><tr v-for="(row, i) in previewRegion?.rows || []" :key="i"><td class="idx">{{ i + 1 }}</td><td v-for="c in previewRegion.columns" :key="c.code" :class="{ num: ['number2','integer','percent'].includes(c.format) }">{{ display(row[c.code], c.format) }}</td></tr><tr v-if="!previewRegion?.rows?.length"><td :colspan="(previewRegion?.columns?.length || 0) + 1" class="empty-row">当前期间/参数下没有行。可调整取行范围、筛选或参数默认值。</td></tr></tbody></table></div></template>
      </section>
      <section v-if="!isNew && runs.length" class="surface-card step-card history"><div class="step-head"><span>05</span><div><h3>正式快照历史</h3><p>查看最近正式运行固定的模板版本与 Dataset 版本。</p></div></div><button v-for="run in runs.slice(0, 5)" :key="run.id" type="button" class="run-item" @click="backToUsage"><code>{{ run.id }}</code><span>{{ periodText(run.period) }}</span><span>模板 v{{ run.templateVersion }} · Dataset v{{ run.datasetVersion }}</span><em>{{ run.createdBy }} · {{ fmtShortDateTime(run.finishedAt || run.startedAt) }}</em></button></section>
    </template>
    <GuidedDataPicker v-model="guidedOpen" mode="context" :period="period" :existing-formula="guidedContextExpression" :dataset-code="datasetDetail?.code || spec.dataset" :dataset-fields="fieldOptions" :variables="guidedContextVariables" @insert="applyContextGuidedPick" />
  </div>
</template>

<style scoped>
.ce-page{max-width:1580px;margin:0 auto}.ce-topline{display:flex;align-items:center;gap:12px;margin-bottom:8px}.ce-back{display:inline-flex;align-items:center;gap:4px;padding:0;color:#7990ac;font-size:11.5px;font-weight:400;background:transparent;border:0;cursor:pointer;transition:color .15s ease}.ce-back:hover{color:#1f6feb}.ce-breadcrumb{display:none}.ce-loading{display:flex;flex-direction:column;align-items:center;gap:9px;padding:70px 20px;color:#8197ae;font-size:12px}.ce-loading.error strong{color:#984752}.ce-heading{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:11px}.ce-heading .page-title{margin:4px 0}.ce-heading .page-desc{max-width:980px;margin:0;color:#7c93ab;font-size:11.5px;line-height:1.7}.ce-state{display:flex;flex-direction:column;align-items:flex-end;gap:4px;flex-shrink:0}.state-pill{padding:4px 9px;color:#1d755f;font-size:10.5px;font-weight:650;background:#eaf8f2;border:1px solid #cfeadd;border-radius:12px}.state-pill.dirty{color:#8a5f19;background:#fff7e9;border-color:#f1dcb5}.state-pill.live{box-shadow:inset 0 0 0 1px rgba(32,139,112,.1)}.ce-state small{color:#8da1b6;font-size:9.5px}.ce-actions{position:sticky;top:72px;z-index:14;display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;padding:9px 13px;border-radius:10px;box-shadow:0 4px 14px rgba(34,73,111,.07)}.action-status{display:flex;align-items:center;gap:6px;color:#6f88a3;font-size:10.5px}.working{display:inline-flex;align-items:center;gap:5px;color:#2a6ecf}.ready{display:inline-flex;align-items:center;gap:4px;color:#1d806a}.issue-count{color:#a76222;font-weight:650}.action-buttons{display:flex;align-items:center;gap:6px;flex-wrap:wrap;justify-content:flex-end}.action-buttons .el-button+.el-button{margin-left:0}.action-buttons .el-button{height:29px;padding:0 9px;font-size:10.5px}.ce-feedback{margin-bottom:10px}.ce-error{display:flex;align-items:flex-start;gap:7px;padding:9px 12px;color:#9b3f4b;font-size:11.5px;line-height:1.6;background:#fff3f4;border:1px solid #f0c7ce;border-radius:8px}.ce-error button{margin-left:auto;padding:0 3px;color:#b46a74;font-size:16px;background:transparent;border:0;cursor:pointer}.issue-list{display:flex;flex-direction:column;gap:4px;margin-top:5px}.issue-list button{display:flex;align-items:center;gap:7px;padding:6px 9px;text-align:left;color:#8c5b26;font-size:10.5px;background:#fffaf1;border:1px solid #f1e0c0;border-radius:6px;cursor:pointer}.issue-list button:hover{background:#fff5e4}.issue-list code{padding:1px 4px;color:#a16c2c;font-size:8.5px;background:#fff0d7;border-radius:3px}.issue-list small{margin-left:auto;color:#b39778;font-family:var(--font-number);font-size:8.5px}.step-card{padding:15px 17px;margin-bottom:11px}.step-head{display:flex;align-items:flex-start;gap:10px;margin-bottom:13px}.step-head>span:first-child{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;color:#fff;font-family:var(--font-number);font-size:10px;font-weight:700;background:linear-gradient(135deg,#2f7be8,#1e61bb);border-radius:8px;flex-shrink:0;box-shadow:0 3px 7px rgba(47,123,232,.2)}.step-head h3{margin:0;color:#294e75;font-size:14px}.step-head p{margin:3px 0 0;color:#8197ae;font-size:10.5px;line-height:1.65}.step-head p code{padding:1px 4px;color:#396ead;font-family:var(--font-number);font-size:9.5px;background:#edf5ff;border-radius:3px}.step-head>div{flex:1;min-width:0}.region-id{flex:0 0 210px!important}.region-id label{display:flex;align-items:center;gap:6px;color:#6f88a2;font-size:10px}.region-id input{width:125px;padding:5px 7px;color:#2f4f73;font-size:11px;background:#fbfdff;border:1px solid #d7e4f0;border-radius:5px}.basic-grid,.form-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:11px}.basic-grid label,.form-grid label,.inspector-grid label,.wide-field,.ratio-grid label{display:flex;flex-direction:column;gap:4px;color:#5e7b98;font-size:10.5px}.basic-grid label.wide{grid-column:span 2}.basic-grid em,.wide-field em{color:#c55463;font-style:normal}.basic-grid input,.basic-grid select,.form-grid select,.region-id input,.param-row input,.filter-row select,.filter-row input,.inspector-grid input,.inspector-grid select,.binding-body input,.binding-body select,.wide-field input,.wide-field select,.ratio-grid textarea,.expr-area{box-sizing:border-box;width:100%;padding:6px 8px;color:#2d4e71;font:inherit;font-size:11px;background:#fbfdff;border:1px solid #d8e5f1;border-radius:6px;outline:none;transition:border .15s,box-shadow .15s}.basic-grid input:focus,.basic-grid select:focus,.form-grid select:focus,.inspector-grid input:focus,.inspector-grid select:focus,.expr-area:focus,.param-row input:focus,.filter-row input:focus,.filter-row select:focus{border-color:#76a9ed;box-shadow:0 0 0 2px rgba(57,126,230,.09);background:#fff}.basic-grid input:disabled{color:#8095ac;background:#f2f6fa}.basic-grid small,.wide-field small,.form-grid small{color:#91a4b8;font-size:9px;line-height:1.5}.basic-grid small code{color:#3a70b5;font-size:9px}.context-grid{display:grid;grid-template-columns:1.15fr .85fr;gap:12px}.subcard{padding:12px;background:#fafcff;border:1px solid #e1ecf6;border-radius:9px}.sub-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:9px}.sub-head strong{color:#365e88;font-size:11.5px}.sub-head small{color:#8da1b7;font-size:9px;font-weight:400;margin-left:4px}.sub-head button,.param-head button,.column-toolbar button{display:inline-flex;align-items:center;gap:3px;padding:4px 7px;color:#2167c9;font-size:9.5px;font-weight:550;background:#edf6ff;border:1px solid #cfe3fa;border-radius:5px;cursor:pointer}.sub-head button:hover,.param-head button:hover,.column-toolbar button:hover{background:#e1f0ff}.param-head{display:flex;align-items:center;gap:6px;margin:13px 0 6px}.param-head strong{color:#365e88;font-size:11.5px}.param-head button{margin-left:auto}.empty-hint{padding:9px 10px;color:#8da1b6;font-size:10px;line-height:1.7;background:#f7faff;border:1px dashed #d6e3f0;border-radius:6px}.param-row{display:grid;grid-template-columns:1fr 1fr 1fr auto 24px;gap:5px;align-items:center;margin-bottom:5px}.param-row input{padding:5px 6px;font-size:10px}.check{display:inline-flex!important;flex-direction:row!important;align-items:center;gap:3px;color:#64809c;font-size:9.5px}.check input{width:auto}.param-row>button,.filter-row>button,.col-ops button,.column-item>.col-ops button{display:inline-flex;align-items:center;justify-content:center;width:23px;height:24px;padding:0;color:#8099b2;background:transparent;border:0;border-radius:4px;cursor:pointer}.param-row>button:hover,.filter-row>button:hover,.col-ops button:hover:not(:disabled){color:#bd5863;background:#fff2f3}.filter-row{display:grid;grid-template-columns:1.25fr .7fr .9fr 1fr 24px;gap:5px;align-items:center;margin-bottom:5px}.filter-row select,.filter-row input{padding:5px 6px;font-size:10px}.dax-note{margin-top:11px;padding:9px 10px;background:#f2f8ff;border:1px solid #dceafa;border-radius:7px}.dax-note strong{color:#2d609e;font-size:10px}.dax-note p{margin:4px 0 0;color:#6885a4;font-size:9.8px;line-height:1.75}.dax-note code{padding:1px 4px;color:#1f5fbc;font-family:var(--font-number);font-size:9px;background:#e4f0ff;border-radius:3px}.rules-layout{display:grid;grid-template-columns:minmax(340px,.84fr) minmax(0,1.16fr);gap:12px;align-items:start}.column-panel{border:1px solid #dce8f3;border-radius:9px;overflow:hidden;background:#fff}.column-toolbar{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:8px 9px;background:#f3f8fd;border-bottom:1px solid #dce8f3}.column-toolbar strong{color:#3a5f87;font-size:11px}.column-toolbar>div{display:flex;gap:4px;flex-wrap:wrap}.column-list{max-height:700px;overflow:auto;padding:6px}.column-item{display:flex;gap:6px;align-items:center;padding:7px 5px;margin-bottom:3px;border:1px solid transparent;border-radius:7px;cursor:pointer}.column-item:hover{background:#f6faff}.column-item.active{background:#edf6ff;border-color:#93bdf2;box-shadow:inset 3px 0 0 #2c78e1}.column-item.hidden{opacity:.67}.drag-index{width:18px;color:#93a7bd;font-family:var(--font-number);font-size:8.5px;text-align:center;flex-shrink:0}.col-main{flex:1;min-width:0}.col-main>div{display:flex;align-items:center;gap:5px;min-width:0}.col-main strong{overflow:hidden;color:#2f5175;font-size:11px;text-overflow:ellipsis;white-space:nowrap}.col-main code{color:#8a9fb6;font-family:var(--font-number);font-size:8.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.col-main em{margin-left:auto;padding:1px 4px;font-size:8px;font-style:normal;border-radius:3px;white-space:nowrap}.col-main em.field{color:#527798;background:#edf4fb}.col-main em.formula{color:#08785f;background:#e4f8f1}.col-main em.constant{color:#7b738b;background:#f1eff6}.col-main em.period{color:#8a5c14;background:#fff3dd}.col-main em.window{color:#5c48a2;background:#eee9ff}.col-main small{display:block;margin-top:3px;overflow:hidden;color:#8298b0;font-family:var(--font-number);font-size:9px;text-overflow:ellipsis;white-space:nowrap}.col-ops{display:flex;flex-shrink:0}.col-ops button{width:20px!important;height:22px!important;font-size:10px}.col-ops button:disabled{opacity:.28;cursor:default}.rule-inspector{min-height:520px;padding:13px;background:linear-gradient(160deg,#fbfdff,#f7fbff);border:1px solid #d9e7f4;border-radius:10px}.rule-inspector.empty{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:7px;color:#8ea2b8;font-size:11px}.rule-inspector.empty strong{color:#4c6d8f;font-size:12px}.inspector-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;padding-bottom:9px;border-bottom:1px solid #e4eef7}.inspector-head>div{display:flex;flex-direction:column;gap:2px}.inspector-head small{color:#8fa3b8;font-size:9px}.inspector-head strong{color:#2c517a;font-size:14px}.inspector-grid{display:grid;grid-template-columns:1.2fr 1.5fr .9fr .65fr;gap:8px}.binding-tabs{display:flex;align-items:center;gap:4px;flex-wrap:wrap;margin:12px 0;padding:5px;background:#eef5fc;border-radius:7px}.binding-tabs button{padding:5px 8px;color:#6682a0;font-size:10px;background:transparent;border:0;border-radius:5px;cursor:pointer}.binding-tabs button.active{color:#1f63c6;font-weight:650;background:#fff;box-shadow:0 1px 3px rgba(39,94,157,.1)}.export-check{display:inline-flex;align-items:center;gap:4px;margin-left:auto;padding-right:4px;color:#63809d;font-size:9.5px}.export-check input{width:auto}.binding-body{padding:11px;background:#fff;border:1px solid #e0ecf6;border-radius:8px}.body-hint{margin:8px 0 0;color:#8298af;font-size:9.5px;line-height:1.75}.body-hint code{padding:1px 4px;color:#316bb6;font-family:var(--font-number);font-size:9px;background:#edf5ff;border-radius:3px}.wide-field{margin-bottom:8px}.expr-label{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:5px;color:#4e6c8b;font-size:10.5px}.expr-label small{color:#91a4b8;font-size:9px;margin-left:5px}.expr-label span:last-child{display:flex;gap:3px}.expr-label code{padding:1px 4px;color:#566a84;font-family:var(--font-number);font-size:8px;background:#eef4fa;border-radius:3px}.expr-area{font-family:"Cascadia Code",Consolas,var(--font-number)!important;font-size:10.5px!important;line-height:1.75;resize:vertical}.expr-area.dax{color:#244e80;background:#f8fbff;border-color:#cbdcf0}.ref-groups{margin-top:9px}.ref-groups>div{margin-bottom:7px}.ref-groups small{display:block;margin-bottom:4px;color:#8197ae;font-size:9px}.ref-chips{display:flex;gap:4px;flex-wrap:wrap;max-height:90px;overflow:auto}.ref-chips button{padding:3px 6px;color:#2e65a9;font-family:var(--font-number);font-size:8.5px;background:#f0f6fd;border:1px solid #d7e7f7;border-radius:4px;cursor:pointer}.ref-chips button:hover{color:#fff;background:#397fda;border-color:#397fda}.inspector-foot{margin-top:10px;padding-top:8px;color:#96a8ba;font-size:9px;border-top:1px solid #e9f0f6}.inspector-foot code{color:#4777ad;font-family:var(--font-number)}.metric-card{display:flex;gap:10px;padding:11px;margin-bottom:10px;background:linear-gradient(135deg,#fffaf0,#fff);border:1px solid #f0dfbe;border-radius:8px}.metric-icon{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;color:#a36c15;background:#ffefd1;border-radius:8px;flex-shrink:0}.metric-card strong{color:#6d501d;font-size:12px}.metric-card p{margin:4px 0 0;color:#8f7a58;font-size:10px;line-height:1.7}.window-banner{padding:10px 11px;margin-bottom:10px;background:linear-gradient(135deg,#f5f1ff,#fbf9ff);border:1px solid #ddd2f4;border-radius:8px}.window-banner strong{color:#554295;font-size:11.5px}.window-banner p{margin:4px 0 0;color:#766a94;font-size:10px;line-height:1.75}.window-banner code{font-family:var(--font-number);font-size:9px;color:#5a45a1;background:#ebe4fb;padding:1px 4px;border-radius:3px}.ratio-grid{display:grid;grid-template-columns:1fr 1fr;gap:9px}.binding-body .form-grid{grid-template-columns:1.2fr 1fr .7fr}.partition{margin-top:10px}.partition select{min-height:54px}.rule-section .step-head p code{font-size:9px}.preview-card .step-head{align-items:center;flex-wrap:wrap}.preview-controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}.preview-controls label{display:flex;align-items:center;gap:4px;color:#647e99;font-size:10px}.preview-controls .el-button{margin-left:0}.editor-empty{display:flex;flex-direction:column;align-items:center;gap:7px;padding:35px 15px;color:#899eb5;font-size:10.5px;background:#f9fcff;border:1px dashed #cfdeec;border-radius:8px}.editor-empty strong{color:#496987;font-size:12px}.preview-meta{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;margin-bottom:8px;padding:8px 10px;color:#728ca7;font-size:10px;background:#f5f9fe;border:1px solid #e0ebf6;border-radius:7px}.preview-meta b{color:#275e9f;font-family:var(--font-number)}.preview-meta .official{padding:2px 6px;color:#1a755f;background:#e6f8f1;border-radius:4px}.preview-warn{margin-bottom:8px;padding:7px 10px;color:#8a6528;font-size:10px;background:#fffaf0;border:1px solid #f0dfbd;border-radius:6px}.preview-table-wrap{max-height:390px;overflow:auto;border:1px solid #d9e6f1;border-radius:7px}.preview-table{width:max-content;min-width:100%;border-collapse:separate;border-spacing:0;font-size:10px}.preview-table th{position:sticky;top:0;z-index:1;padding:7px 8px;color:#315778;text-align:left;white-space:nowrap;background:#edf5fd;border-right:1px solid #d7e4f0;border-bottom:1px solid #ccdeec}.preview-table th code{display:block;margin-top:2px;color:#8aa1bb;font-size:7.5px;font-weight:400}.preview-table td{padding:5px 8px;color:#3b5671;white-space:nowrap;border-right:1px solid #e8eff6;border-bottom:1px solid #eaf1f6}.preview-table .num{text-align:right;font-family:var(--font-number)}.preview-table .idx{width:36px;text-align:center;color:#95a8bc;background:#f7fafd!important}.preview-table tbody tr:nth-child(even) td{background:#fafcff}.preview-table tbody tr:hover td{background:#f0f8ff}.empty-row{padding:25px!important;text-align:center;color:#8da2b8!important}.history .run-item{display:flex;gap:11px;align-items:center;width:100%;padding:7px 5px;color:#65809c;font-size:10px;text-align:left;background:transparent;border:0;border-top:1px solid #eef3f8;cursor:pointer}.history .run-item:hover{background:#f6faff}.run-item code{color:#2f6ab0}.run-item em{margin-left:auto;color:#94a6b8;font-style:normal}@media(max-width:1180px){.context-grid,.rules-layout{grid-template-columns:1fr}.rule-inspector{min-height:0}.ce-actions{position:static;align-items:flex-start;flex-direction:column}.action-buttons{justify-content:flex-start}.basic-grid{grid-template-columns:repeat(2,1fr)}.ce-heading{flex-direction:column}.ce-state{align-items:flex-start}.inspector-grid{grid-template-columns:1fr 1fr}.preview-card .step-head{align-items:flex-start}.preview-controls{justify-content:flex-start}}

/* 第六轮：时间分组、月度聚合与资金期间度量 */
.source-mode{display:flex;align-items:center;gap:4px;margin-bottom:9px;padding:4px;background:#edf5fc;border-radius:7px}.source-mode button{padding:5px 9px;color:#67829f;font-size:10px;background:transparent;border:0;border-radius:5px;cursor:pointer}.source-mode button.active{color:#1d63c5;font-weight:650;background:#fff;box-shadow:0 1px 3px rgba(35,86,150,.12)}.source-mode span{margin-left:auto;padding-right:5px;color:#8199b4;font-family:var(--font-number);font-size:8px;letter-spacing:.4px}.calendar-banner{padding:10px 11px;margin-bottom:10px;background:linear-gradient(135deg,#eef8ff,#f8fcff);border:1px solid #cee4f6;border-radius:8px}.calendar-banner strong{color:#245f9f;font-size:11.5px}.calendar-banner p{margin:4px 0 0;color:#6686a6;font-size:9.8px;line-height:1.75}.calendar-banner code{padding:1px 3px;color:#2564ad;font-family:var(--font-number);font-size:8.8px;background:#e2f0fd;border-radius:3px}.calendar-hint{margin:8px 0 0;color:#8097ae;font-size:9.5px;line-height:1.7}.calendar-settings input:disabled{color:#516d8c;background:#eff5fb}.calendar-guide{display:flex;flex-direction:column;gap:6px}.calendar-guide>div{display:flex;align-items:flex-start;gap:7px;padding:7px 8px;background:#fff;border:1px solid #e1ebf5;border-radius:6px}.calendar-guide b{display:inline-flex;align-items:center;justify-content:center;flex:0 0 18px;height:18px;color:#fff;font-family:var(--font-number);font-size:8px;background:#3d7dcc;border-radius:5px}.calendar-guide p{display:flex;flex-direction:column;gap:2px;margin:0}.calendar-guide strong{color:#365e88;font-size:10px}.calendar-guide span{color:#8095ad;font-size:9.5px;line-height:1.6}.calendar-guide code{padding:0 3px;color:#2e68ad;font-family:var(--font-number);font-size:8.5px;background:#edf5ff;border-radius:3px}.col-main em.aggregate{color:#225f9e;background:#e5f1ff}.aggregate-banner{background:linear-gradient(135deg,#eef7ff,#fbfdff);border-color:#cfe2f4}.aggregate-banner strong{color:#245b9a}.aggregate-banner p{color:#6683a2}.expr-margin{display:block;margin-top:10px}.funding-card{background:linear-gradient(135deg,#f0fbf8,#fcfffe);border-color:#c7e9df}.funding-card .metric-icon{color:#157965;background:#d9f5ed}.funding-card strong{color:#175f53}.funding-card p{color:#5f817a}.metric-config{grid-template-columns:1fr 1fr!important;margin-bottom:6px}
.granularity-field .granularity-select{width:100%}
.granularity-field .granularity-select :deep(.el-select__wrapper){min-height:31px;padding:0 9px;background:#f8fbfe;border:1px solid #d7e4f1;border-radius:6px;box-shadow:none;font-size:11px;cursor:default}
.granularity-field .granularity-select :deep(.el-select__wrapper.is-disabled){background:#f8fbfe;color:#557494;cursor:default}
.granularity-select :deep(.el-select__selected-item){color:#4d6e90;font-weight:500}
.granularity-select :deep(.el-select__suffix){color:#8aa4bf}
.granularity-field>small{color:#90a6bc;font-size:9.5px;line-height:1.4}
.guided-context-button{color:#fff!important;background:#2e7be6!important;border-color:#2e7be6!important;font-weight:600}.guided-context-inline{display:flex;align-items:center;gap:8px;width:100%;margin:4px 0 9px;padding:9px 10px;border:1px solid #9dc8f4;border-radius:8px;background:#eff7ff;color:#2468b6;text-align:left;cursor:pointer}.guided-context-inline:hover{background:#e4f2ff;border-color:#61a5ec}.guided-context-inline>span{display:flex;flex-direction:column;gap:2px;flex:1}.guided-context-inline strong{font-size:11px}.guided-context-inline small{color:#6889a8;font-size:9.5px;line-height:1.55}.guided-context-inline b{font-size:10px;white-space:nowrap}
</style>
<style scoped>
.region-bar{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:0 0 10px;padding:8px 10px;border:1px solid #d7e7f6;border-radius:8px;background:#f6fbff}
.region-bar-label{color:#38638d;font-size:10.5px;font-weight:650}
.region-tab{display:inline-flex;align-items:center;gap:5px;padding:5px 9px;border:1px solid #cfe0f0;border-radius:6px;background:#fff;color:#476d90;font-size:10.5px;cursor:pointer}
.region-tab strong{font-weight:650}.region-tab em{color:#8ba1b7;font-style:normal;font-size:9.5px}
.region-tab.active{border-color:#4b91e2;color:#155fb5;background:#e8f4ff;box-shadow:0 0 0 2px rgba(58,135,226,.08)}
.region-add,.region-remove{display:inline-flex;align-items:center;gap:3px;padding:5px 8px;border:1px solid #bcd8f2;border-radius:6px;background:#fff;color:#2169bb;font-size:10px;cursor:pointer}
.region-remove{border-color:#f0c5cc;color:#a54859}
.region-hint{margin-left:auto;color:#7792ad;font-size:9.8px}.region-hint b{color:#245f98}
.preview-stale{display:flex;align-items:flex-start;gap:8px;margin-bottom:9px;padding:9px 11px;border:1px solid #efce97;border-radius:8px;background:#fff8ea;color:#855816;font-size:11px;line-height:1.65}.preview-stale strong{flex:none;color:#9a5a08}
.preview-meta.stale{opacity:.5}.preview-table-wrap.stale{opacity:.45;filter:grayscale(.25)}
</style>
