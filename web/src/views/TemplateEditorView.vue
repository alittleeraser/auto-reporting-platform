<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft,
  Brush,
  Check,
  CircleCheck,
  Close,
  Coin,
  Collection,
  DArrowLeft,
  DArrowRight,
  Delete,
  Document,
  Download,
  EditPen,
  Grid,
  InfoFilled,
  Lock,
  Plus,
  RefreshLeft,
  RefreshRight,
  Tickets,
  View,
  Warning,
  WarningFilled,
} from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { auth } from '../auth'
import TemplateSheet from '../components/template-editor/TemplateSheet.vue'
import GuidedDataPicker from '../components/GuidedDataPicker.vue'
import PeriodSelect from '../components/PeriodSelect.vue'
import { cellAt, clone, formatDraftInput } from '../components/template-editor/model'
import { colName, columnIndex, offsetCopiedFormula, remapFormulaRefs, shiftFormulaForInsert } from '../components/template-editor/gridReferences'
import { cellExpressionEntries, cellExpressions, expressionRefs, expressionUsesVariable, mapCellExpressions, rewriteVariableReferences } from '../components/template-editor/expressionOps'
import { buildPreviewKey, isPreviewStale } from '../composables/previewState'
import { LEDGER_BOOK } from '../composables/guidedPickerLogic'
import { fmtShortDateTime, periodText } from '../format'

type Mode = 'design' | 'preview'
const route = useRoute()
const router = useRouter()
const code = computed(() => String(route.params.code || 'project_monthly_summary'))
function backToWorkspace() {
  const workspaceId = detail.value?.workspaceId || Number(route.params.workspaceId)
  router.push(workspaceId ? { name: 'workspace-detail', params: { workspaceId } } : '/workspaces')
}
async function deleteCurrentTemplate() {
  if (!detail.value || !isPlatformAdmin.value) return
  const target = detail.value
  const codeValue = String(target.template.code)
  const workspaceId = target.template.workspaceId || target.workspaceId || Number(route.params.workspaceId)
  try {
    const answer = await ElMessageBox.prompt(
      `将永久删除固定表样《${target.template.name}》（${codeValue}）。其草稿、${target.publishedVersion ? `已发布 v${target.publishedVersion} 等全部版本` : '版本记录'}、手填缓存和正式运行快照都会一并删除，且不可恢复。外部数据源与数据集不受影响。请输入表样编码确认：`,
      '删除固定表样',
      { type: 'warning', confirmButtonText: '永久删除', cancelButtonText: '取消', inputPlaceholder: codeValue, inputValidator: (value: string) => value === codeValue || '输入的编码与当前表样不一致' },
    )
    if (answer.value !== codeValue) return
  } catch { return }
  busy.value = 'delete'
  try {
    const result = await api.deleteTemplate(codeValue)
    savedJson.value = JSON.stringify(spec.value)
    ElMessage.success(`已删除固定表样《${result.name}》（${result.deletedVersions} 个历史版本、${result.deletedRuns} 条运行记录）`)
    router.replace(workspaceId ? { name: 'workspace-detail', params: { workspaceId } } : '/workspaces')
  } catch (error) {
    ElMessage.error(error instanceof ApiError ? error.message : '删除表样失败')
  } finally { busy.value = '' }
}
const isPlatformAdmin = computed(() => auth.state.user?.role === 'admin')
// 编辑器里的编辑/发布能力向管理员和编辑用户开放；永久删除仅平台管理员。
const isAdmin = computed(() => ['admin', 'editor'].includes(String(auth.state.user?.role || '')))

const loading = ref(true)
const loadError = ref('')
const detail = ref<any>(null)
const spec = ref<any>({ rows: 0, cols: 0, colWidths: [], merges: [], cells: {}, variables: [] })
const savedJson = ref('')
const publicVars = ref<any[]>([])
const mode = ref<Mode>('design')
// 设计期间专用于手填值读写/草稿预览/正式生成；查看历史快照只改 previewPeriod 展示期间。
const designPeriod = ref('')
const previewPeriod = ref('')
const previewedKey = ref<string | null>(null)
const viewingSnapshot = ref(false)
const previewResult = ref<any>(null)
const previewSpec = ref<any>(null)
const busy = ref<'' | 'save' | 'preview' | 'publish' | 'run' | 'export' | 'delete'>('')
const actionError = ref('')
const templateInfoDialog = reactive({ visible: false, name: '', description: '', saving: false, error: '' })
const snapshotOpen = ref(false)
const snapshotsLoading = ref(false)
const snapshots = ref<any[]>([])

const anchor = reactive({ r: 0, c: 0 })
const focus = reactive({ r: 0, c: 0 })
const dragging = ref(false)
// 设计态撤销/重做：以完整草稿快照记录，连续输入合并成一次历史步骤。
const undoStack = ref<string[]>([])
const redoStack = ref<string[]>([])
let historyBaseline = ''
let historyTimer: ReturnType<typeof setTimeout> | null = null
let historyRestoring = false
const canUndo = computed(() => undoStack.value.length > 0)
const canRedo = computed(() => redoStack.value.length > 0)
function resetHistory() {
  if (historyTimer) clearTimeout(historyTimer)
  historyBaseline = JSON.stringify(spec.value)
  undoStack.value = []
  redoStack.value = []
}
function flushHistory() {
  if (historyTimer) { clearTimeout(historyTimer); historyTimer = null }
  if (!historyBaseline || historyRestoring) return
  const current = JSON.stringify(spec.value)
  if (current === historyBaseline) return
  undoStack.value.push(historyBaseline)
  if (undoStack.value.length > 60) undoStack.value.shift()
  redoStack.value = []
  historyBaseline = current
}
watch(spec, () => {
  if (historyRestoring || !historyBaseline || mode.value !== 'design') return
  if (historyTimer) clearTimeout(historyTimer)
  historyTimer = setTimeout(flushHistory, 280)
}, { deep: true })
function restoreHistory(target: string) {
  historyRestoring = true
  if (historyTimer) { clearTimeout(historyTimer); historyTimer = null }
  spec.value = JSON.parse(target)
  historyBaseline = target
  anchor.r = Math.min(anchor.r, spec.value.rows - 1); anchor.c = Math.min(anchor.c, spec.value.cols - 1)
  focus.r = Math.min(focus.r, spec.value.rows - 1); focus.c = Math.min(focus.c, spec.value.cols - 1)
  formatPainter.value = null
  setTimeout(() => { historyRestoring = false }, 0)
}
function undoEdit() {
  if (!isAdminDesign.value) return
  flushHistory()
  if (!undoStack.value.length) return
  const current = JSON.stringify(spec.value)
  const target = undoStack.value.pop() as string
  redoStack.value.push(current)
  restoreHistory(target)
  ElMessage.success('已撤销上一步编辑')
}
function redoEdit() {
  if (!isAdminDesign.value) return
  flushHistory()
  if (!redoStack.value.length) return
  const current = JSON.stringify(spec.value)
  const target = redoStack.value.pop() as string
  undoStack.value.push(current)
  restoreHistory(target)
  ElMessage.success('已重做编辑')
}
const sheetRef = ref<InstanceType<typeof TemplateSheet> | null>(null)
const inspectorTab = ref<'cell' | 'variables'>('cell')
const inspectorCollapsed = ref(false)
const bindingPickerOpen = ref(false)
const guidedPickerOpen = ref(false)
const variableGuidedPickerOpen = ref(false)
const textValueGuidedPickerOpen = ref(false)
const textValueGuidedIndex = ref<number | null>(null)
const pickerSearch = ref('')

const varDialog = reactive({
  visible: false,
  kind: 'local-create', // local-create | local-edit | public-create | public-edit
  editingCode: '',
  promotionSource: '',
})
const varForm = reactive({ code: '', name: '', description: '', expression: '', format: 'wan' })
const varError = ref('')
const varSaving = ref(false)
const ledgerCatalog = ref<any>({ books: [], metrics: [], auxDims: [] })
const ledgerDialog = reactive({ visible: false, target: 'variable' as 'variable' | 'cell' | 'textValue' })
const ledgerValueIndex = ref<number | null>(null)
const ledgerForm = reactive({
  account: '',
  accountLabel: '',
  metric: 'END_DEBIT',
  start: '',
  end: '',
  exact: false,
  currency: '',
  divideWan: true,
})
const ledgerAccountSearch = ref('')
const ledgerAccounts = ref<any[]>([])
const ledgerAccountsLoading = ref(false)
const ledgerError = ref('')
const ledgerAux = ref<Array<{ dim: string; value: string }>>([])
let ledgerSearchTimer: any = null
let ledgerSearchSeq = 0
const inputItems = reactive<Record<string, any>>({})
const inputDirtyKeys = ref<string[]>([])
const inputSaving = ref(false)
const inputError = ref('')
const loadedInputPeriod = ref('')
let inputLoadSeq = 0

const dirty = computed(() => !!detail.value && JSON.stringify(spec.value) !== savedJson.value)
const periods = computed<string[]>(() => detail.value?.periods || [])
const activeSpec = computed<any>(() =>
  mode.value === 'preview' && previewSpec.value ? previewSpec.value : spec.value,
)
const selection = computed(() => ({
  r1: Math.min(anchor.r, focus.r),
  c1: Math.min(anchor.c, focus.c),
  r2: Math.max(anchor.r, focus.r),
  c2: Math.max(anchor.c, focus.c),
}))
const selectionWidth = computed(() => selection.value.r2 - selection.value.r1 + 1)
const selectionHeight = computed(() => selection.value.c2 - selection.value.c1 + 1)
const selectedKey = computed(() => `${selection.value.r1}:${selection.value.c1}`)
const isAdminDesign = computed(() => isAdmin.value && mode.value === 'design')
const formatPainter = ref<Record<string, any> | null>(null)
const borderLine = ref('thin')
const borderColor = ref('#7c93ab')
const borderMenuOpen = ref(false)
const borderLineOptions = [
  { value: 'thin', label: '细实线' },
  { value: 'medium', label: '中粗线' },
  { value: 'dashed', label: '虚线' },
  { value: 'dotted', label: '点线' },
  { value: 'double', label: '双线' },
]
watch(mode, () => {
  formatPainter.value = null
  borderMenuOpen.value = false
})

const mergedByTop = computed(() => {
  const map = new Map<string, any>()
  for (const merge of activeSpec.value.merges || []) map.set(`${merge.r1}:${merge.c1}`, merge)
  return map
})
const hiddenCells = computed(() => {
  const set = new Set<string>()
  for (const merge of activeSpec.value.merges || []) {
    for (let r = merge.r1; r <= merge.r2; r += 1) {
      for (let c = merge.c1; c <= merge.c2; c += 1) {
        if (r !== merge.r1 || c !== merge.c1) set.add(`${r}:${c}`)
      }
    }
  }
  return set
})
const selectionLabel = computed(() => {
  const start = `${colName(selection.value.c1)}${selection.value.r1 + 1}`
  const end = `${colName(selection.value.c2)}${selection.value.r2 + 1}`
  return start === end ? start : `${start}:${end}`
})
const selectedCell = computed<any>(() => cellAt(activeSpec.value, selection.value.r1, selection.value.c1))
const selectedCellKind = computed(() => selectedCell.value.kind)
const selectedPreviewValue = computed<any>(() => previewResult.value?.values?.[selectedKey.value] || null)
const previewMode = computed<'preview' | 'official' | null>(() => previewResult.value?.mode || null)
const currentPreviewKey = computed(() => buildPreviewKey({
  period: designPeriod.value,
  specFingerprint: JSON.stringify(spec.value),
}))
// 历史快照是不可变结果，不按当前草稿判断过期；其余预览必须与当前期间+草稿指纹一致。
const previewStale = computed(() => isPreviewStale(!!previewResult.value, previewedKey.value, currentPreviewKey.value) && !viewingSnapshot.value)
const previewedSpecMatches = computed(
  () => !!previewResult.value && !viewingSnapshot.value && previewedKey.value === currentPreviewKey.value,
)

const formulaText = computed({
  get() {
    const cell = selectedCell.value
    if (mode.value === 'preview') {
      if (cell.kind === 'bound' || cell.kind === 'formula') return `= ${selectedPreviewValue.value?.text ?? '—'}`
      if (cell.kind === 'input') return `= ${selectedPreviewValue.value?.text ?? '—'}`
      if (cell.kind === 'textTemplate') return selectedPreviewValue.value?.text ?? '—'
      return cell.value || ''
    }
    if (cell.kind === 'bound') return `= {{${cell.variable || '未选择变量'}}}`
    if (cell.kind === 'formula') return `=${cell.formula || ''}`
    if (cell.kind === 'input') return inputItems[selectedKey.value]?.text || inputItems[selectedKey.value]?.value || '待手填'
    if (cell.kind === 'textTemplate') {
      return (cell.parts || [])
        .map((part: any) => (part.type === 'text' ? part.text : `〔数值 · ${textFormatLabel(part.format)}〕`))
        .join('') || '（空白动态文字）'
    }
    return cell.value || ''
  },
  set(value: string) {
    if (!isAdminDesign.value || selectedCell.value.kind === 'bound') return
    if (selectedCell.value.kind === 'formula') {
      updateCell(selection.value.r1, selection.value.c1, (cell) => {
        cell.kind = 'formula'
        cell.formula = value.replace(/^\s*=/, '')
      })
      return
    }
    updateCell(selection.value.r1, selection.value.c1, (cell) => {
      cell.kind = 'static'
      cell.value = value
    })
  },
})
const formulaFormat = computed({
  get() {
    return selectedCell.value.kind === 'formula' || selectedCell.value.kind === 'input'
      ? selectedCell.value.format || 'number2'
      : 'number2'
  },
  set(value: string) {
    if (!isAdminDesign.value) return
    updateCell(selection.value.r1, selection.value.c1, (cell) => {
      if (cell.kind === 'formula' || cell.kind === 'input') cell.format = value
    })
  },
})
const inputDirty = computed(() => inputDirtyKeys.value.length > 0)
const selectedInputText = computed({
  get() {
    return inputItems[selectedKey.value]?.value ?? ''
  },
  set(value: string) {
    if (!isAdmin.value || selectedCellKind.value !== 'input') return
    setInputDraft(selectedKey.value, value)
  },
})

const baseMetrics = computed<any[]>(() => detail.value?.catalog?.metrics || [])
const formatOptions = computed<any[]>(() =>
  detail.value?.catalog?.formats || [],
)
const textValueFormats = computed<any[]>(() =>
  [
    ...formatOptions.value.filter((item: any) => ['number2', 'percent', 'integer'].includes(item.value)),
    { value: 'text', label: '文字 / 条件' },
  ],
)
function textFormatLabel(fmt: string): string {
  return { number2: '小数（两位）', percent: '百分比（两位）', integer: '整数', text: '文字 / 条件' }[fmt] || '小数（两位）'
}
const metricByCode = computed(() => {
  const map = new Map<string, any>()
  for (const item of baseMetrics.value) map.set(item.code, item)
  return map
})
const publicByCode = computed(() => {
  const map = new Map<string, any>()
  for (const item of publicVars.value) map.set(item.code, item)
  return map
})
const localByCode = computed(() => {
  const map = new Map<string, any>()
  for (const item of spec.value.variables || []) map.set(item.code, item)
  return map
})

const pickerGroups = computed(() => {
  const needle = pickerSearch.value.trim().toLowerCase()
  const filter = (items: any[]) =>
    items.filter((item) => !needle || `${item.name} ${item.code}`.toLowerCase().includes(needle))
  const groups = [
    {
      key: 'local',
      title: '表内变量',
      tone: 'teal',
      items: filter((spec.value.variables || []).map((item: any) => ({ ...item, scope: 'local' }))),
    },
    {
      key: 'public',
      title: '公共变量',
      tone: 'blue',
      items: filter(publicVars.value.map((item: any) => ({ ...item, scope: 'public' }))),
    },
    {
      key: 'data',
      title: '数据层指标',
      tone: 'sky',
      items: filter(baseMetrics.value.filter((item: any) => item.layer === 'data')),
    },
    {
      key: 'process',
      title: '加工层指标',
      tone: 'violet',
      items: filter(baseMetrics.value.filter((item: any) => item.layer === 'process')),
    },
  ]
  return groups.filter((group) => group.items.length)
})

const variableDialogTitle = computed(() => {
  const map: Record<string, string> = {
    'local-create': '新建表内变量',
    'local-edit': '编辑表内变量',
    'public-create': varDialog.promotionSource ? '提升为公共变量' : '新建公共变量',
    'public-edit': '编辑公共变量 · 生成新版本',
  }
  return map[varDialog.kind] || '变量'
})
const isPublicDialog = computed(() => varDialog.kind.startsWith('public'))
const isEditingVariable = computed(() => varDialog.kind.endsWith('-edit'))
const variableDialogGroups = computed(() => {
  const groups: any[] = []
  const numericMetrics = baseMetrics.value.filter((item: any) => item.formula)
  groups.push({
    key: 'data',
    title: '数据层指标',
    items: numericMetrics.filter((item: any) => item.layer === 'data'),
  })
  groups.push({
    key: 'process',
    title: '加工层指标',
    items: numericMetrics.filter((item: any) => item.layer === 'process'),
  })
  const publics = publicVars.value.filter((item: any) => !(varDialog.kind === 'public-edit' && item.code === varDialog.editingCode))
  if (publics.length) groups.push({ key: 'public', title: '公共变量', items: publics })
  if (!isPublicDialog.value) {
    const locals = (spec.value.variables || []).filter((item: any) => item.code !== varDialog.editingCode)
    if (locals.length) groups.push({ key: 'local', title: '表内变量', items: locals })
  }
  return groups
})

const ledgerMetrics = computed<any[]>(() => ledgerCatalog.value.metrics || [])
const ledgerAuxDims = computed<any[]>(() => ledgerCatalog.value.auxDims || [])
const selectedLedgerMetric = computed<any>(() =>
  ledgerMetrics.value.find((item: any) => item.code === ledgerForm.metric),
)
const ledgerStartEnabled = computed(() => {
  const code = ledgerForm.metric
  return code.startsWith('PERIOD_') || code.startsWith('RANGE_') || code.startsWith('BEGIN_')
})
const ledgerEndEnabled = computed(() => {
  const code = ledgerForm.metric
  return !code.startsWith('BEGIN_')
})
const generatedLedgerExpression = computed(() => {
  if (!LEDGER_BOOK || !ledgerForm.account || !ledgerForm.metric) return ''
  // 系统只保留 示范账套：BAL 第一个参数固定 "M"，不再提供账套切换。
  let expr = `BAL(${JSON.stringify(LEDGER_BOOK)}, ${JSON.stringify(ledgerForm.account)}, ${JSON.stringify(ledgerForm.metric)}`
  if (ledgerForm.start && ledgerStartEnabled.value) expr += `, start=${JSON.stringify(ledgerForm.start)}`
  if (ledgerForm.end && ledgerEndEnabled.value) expr += `, end=${JSON.stringify(ledgerForm.end)}`
  if (ledgerForm.exact) expr += ', exact=True'
  if (ledgerForm.currency.trim()) expr += `, currency=${JSON.stringify(ledgerForm.currency.trim())}`
  const aux: Record<string, string> = {}
  for (const row of ledgerAux.value) {
    if (row.dim && row.value.trim()) aux[row.dim] = row.value.trim()
  }
  if (Object.keys(aux).length) {
    const pairs = Object.entries(aux).map(([key, value]) => `${JSON.stringify(key)}: ${JSON.stringify(value)}`)
    expr += `, aux={${pairs.join(', ')}}`
  }
  expr += ')'
  return ledgerForm.divideWan ? `(${expr} / 10000)` : expr
})

function variableName(varCode: string): string {
  return metricByCode.value.get(varCode)?.name || publicByCode.value.get(varCode)?.name || localByCode.value.get(varCode)?.name || varCode || '未选择变量'
}

function variableCodeMeta(varCode: string): any {
  if (!varCode) return null
  const metric = metricByCode.value.get(varCode)
  if (metric) {
    return {
      code: varCode,
      name: metric.name,
      scope: metric.layer === 'data' ? 'data' : 'process',
      scopeLabel: metric.layer === 'data' ? '数据层指标' : '加工层指标',
      description: metric.description,
      format: metric.format,
      expression: null,
      version: null,
    }
  }
  const local = localByCode.value.get(varCode)
  if (local) return { ...local, scope: 'local', scopeLabel: '表内变量', version: null }
  const pub = publicByCode.value.get(varCode)
  if (pub) return { ...pub, scope: 'public', scopeLabel: '公共变量' }
  return null
}

function formatLabel(fmt: string): string {
  return (detail.value?.catalog?.formats || []).find((item: any) => item.value === fmt)?.label || fmt
}

function humanizeExpression(expression?: string | null): string {
  if (!expression) return '直接引用'
  return expression.replace(/\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g, (_match, ref) => `[${variableName(ref)}]`)
}

function selectSlot(slot: any, extend = false) {
  if (!extend) {
    anchor.r = slot.r
    anchor.c = slot.c
  }
  focus.r = slot.r + slot.rowSpan - 1
  focus.c = slot.c + slot.colSpan - 1
  bindingPickerOpen.value = false
}

function onCellMouseDown(slot: any, event: MouseEvent) {
  if (event.button !== 0) return
  if (isAdminDesign.value && formatPainter.value) {
    event.preventDefault()
    const painterStyle = clone(formatPainter.value)
    updateCell(slot.r, slot.c, (cell) => {
      if (Object.keys(painterStyle).length) cell.style = clone(painterStyle)
      else delete cell.style
    })
    formatPainter.value = null
    ElMessage.success('已应用格式')
    return
  }
  selectSlot(slot, event.shiftKey)
  dragging.value = mode.value === 'design'
}

function onCellEnter(slot: any) {
  if (!dragging.value || mode.value !== 'design') return
  focus.r = slot.r + slot.rowSpan - 1
  focus.c = slot.c + slot.colSpan - 1
}

function onWindowMouseUp() {
  dragging.value = false
}

function onCellDoubleClick(slot: any) {
  if (!isAdminDesign.value) return
  const cell = cellAt(activeSpec.value, slot.r, slot.c)
  if (cell.kind === 'static') sheetRef.value?.beginInlineEdit(slot)
  else {
    inspectorTab.value = 'cell'
    bindingPickerOpen.value = cell.kind === 'bound'
  }
}

function commitInlineEdit(r: number, c: number, value: string) {
  updateCell(r, c, (cell) => {
    cell.kind = 'static'
    cell.value = value
  })
}

function updateCell(r: number, c: number, updater: (cell: any) => void) {
  if (!isAdminDesign.value) return
  const key = `${r}:${c}`
  const cell = clone(spec.value.cells[key] || { kind: 'static', value: '' })
  updater(cell)
  if (cell.kind === 'static') {
    delete cell.variable
    if (!cell.value && (!cell.style || Object.keys(cell.style).length === 0)) {
      delete spec.value.cells[key]
      return
    }
  }
  if (cell.style && Object.keys(cell.style).length === 0) delete cell.style
  spec.value.cells[key] = cell
}

function setCellKind(kind: 'static' | 'bound' | 'formula' | 'input' | 'textTemplate') {
  if (!isAdminDesign.value) return
  updateCell(selection.value.r1, selection.value.c1, (cell) => {
    if (kind === 'bound') {
      cell.kind = 'bound'
      cell.variable = cell.variable || ''
      delete cell.value
      delete cell.formula
      delete cell.format
    } else if (kind === 'formula') {
      cell.kind = 'formula'
      cell.formula = cell.formula || ''
      cell.format = cell.format || 'number2'
      delete cell.value
      delete cell.variable
    } else if (kind === 'input') {
      cell.kind = 'input'
      cell.format = cell.format || 'number2'
      delete cell.value
      delete cell.variable
      delete cell.formula
    } else if (kind === 'textTemplate') {
      cell.kind = 'textTemplate'
      cell.parts = Array.isArray(cell.parts) && cell.parts.length ? cell.parts : [{ type: 'text', text: '' }]
      delete cell.value
      delete cell.variable
      delete cell.formula
      delete cell.format
    } else {
      cell.kind = 'static'
      cell.value = cell.value || ''
      delete cell.variable
      delete cell.formula
      delete cell.format
    }
  })
  bindingPickerOpen.value = kind === 'bound'
}

function insertFormulaVariable(code: string) {
  if (!isAdminDesign.value || !code) return
  const meta = metricByCode.value.get(code)
  const textVariable = meta?.valueType === 'text'
  const variableFormat = meta?.format || publicByCode.value.get(code)?.format || localByCode.value.get(code)?.format || 'number2'
  updateCell(selection.value.r1, selection.value.c1, (cell) => {
    cell.kind = 'formula'
    delete cell.value
    delete cell.variable
    const token = `{{${code}}}`
    const current = String(cell.formula || '').trim()
    const pureVariable = /^(?:local|pub|data|proc)_[a-z0-9_]+$/.test(current)
    cell.formula = current && !pureVariable ? `${current} ${token}` : token
    if (!current || pureVariable) cell.format = textVariable ? 'text' : variableFormat
  })
  bindingPickerOpen.value = false
}

const guidedVariables = computed(() => {
  const rows: any[] = []
  for (const v of publicVars.value) rows.push({ code: v.code, name: v.name, description: v.description || '', expression: v.expression, format: v.format, version: v.version, scope: v.scope || 'public', scopeLabel: v.scope === 'project' ? '项目变量' : '公共变量' })
  for (const v of spec.value.variables || []) rows.push({ code: v.code, name: v.name || v.code, description: v.description || '', expression: v.expression, format: v.format, scope: 'local', scopeLabel: '表内变量' })
  for (const m of baseMetrics.value) if (m.valueType !== 'text') rows.push({ code: m.code, name: m.name || m.code, description: m.description || '', expression: '', format: m.format || 'number2', scope: 'builtin', scopeLabel: m.layer === 'process' ? '加工层内置指标' : '数据层内置指标' })
  return rows
})
const guidedExistingFormula = computed(() => selectedCellKind.value === 'formula' ? formulaText.value : '')
const variableGuidedExistingFormula = computed(() => varDialog.visible ? varForm.expression : '')
const variableGuidedVariables = computed(() => {
  const excluded = new Set<string>([varForm.code, varDialog.editingCode].filter(Boolean) as string[])
  return guidedVariables.value.filter((item: any) => !excluded.has(item.code) && (!isPublicDialog.value || ['public', 'builtin'].includes(item.scope)))
})
function openGuidedPicker() { if (!isAdminDesign.value) return; guidedPickerOpen.value = true }
function openVariableGuidedPicker() { if (!isAdminDesign.value) return; variableGuidedPickerOpen.value = true }
const textValueGuidedExistingFormula = computed(() => {
  if (!textValueGuidedPickerOpen.value || textValueGuidedIndex.value === null) return ''
  const part = selectedCell.value.parts?.[textValueGuidedIndex.value]
  return part && part.type === 'value' ? String(part.expression || '') : ''
})
function openTextValueGuidedPicker(index: number) {
  if (!isAdminDesign.value) return
  const part = selectedCell.value.parts?.[index]
  if (!part || part.type !== 'value') return
  textValueGuidedIndex.value = index
  textValueGuidedPickerOpen.value = true
}
function applyTextValueGuidedPick(payload: any) {
  if (!isAdminDesign.value || !payload?.expression) return
  const index = textValueGuidedIndex.value
  const part = index === null ? null : selectedCell.value.parts?.[index]
  if (!part || part.type !== 'value') {
    ElMessage.warning('当前数值段已变化，请重新打开取数向导。')
    return
  }
  let expression = String(payload.expression).trim()
  if (payload.sourceGroup === 'dataset_query') {
    const queries = spec.value.datasetQueries || []
    const usedQueries = new Set(queries.map((q: any) => q.code))
    let serial = queries.filter((q: any) => String(q.code || '').startsWith('dq_')).length + 1
    let queryCode = `dq_${String(serial).padStart(3, '0')}`
    while (usedQueries.has(queryCode)) { serial += 1; queryCode = `dq_${String(serial).padStart(3, '0')}` }
    spec.value.datasetQueries = [...queries, { ...payload.queryDefinition, code: queryCode }]
    expression = expression.replaceAll('dq_live_preview', queryCode)
  }
  part.expression = expression
  if (['wan', 'percent', 'integer', 'number2'].includes(payload.format)) part.format = payload.format
  actionError.value = ''
  ElMessage.success(`已从“${payload.label || '取数向导'}”取数并写入数值段`)
}
function applyVariableGuidedPick(payload: any) {
  if (!isAdminDesign.value || !payload?.expression) return
  let expression = String(payload.expression).trim()
  if (payload.sourceGroup === 'dataset_query') {
    const queries = spec.value.datasetQueries || []
    const usedQueries = new Set(queries.map((q: any) => q.code))
    let serial = queries.filter((q: any) => String(q.code || '').startsWith('dq_')).length + 1
    let queryCode = `dq_${String(serial).padStart(3, '0')}`
    while (usedQueries.has(queryCode)) { serial += 1; queryCode = `dq_${String(serial).padStart(3, '0')}` }
    spec.value.datasetQueries = [...queries, { ...payload.queryDefinition, code: queryCode }]
    expression = expression.replaceAll('dq_live_preview', queryCode)
  }
  varForm.expression = expression
  varError.value = ''
  ElMessage.success(`已从“${payload.label || '取数向导'}”取数并写入变量表达式`)
}
function applyGuidedPick(payload: any) {
  if (!isAdminDesign.value || !payload?.rawExpression) return
  let token = String(payload.rawExpression).trim()
  if (payload.sourceGroup === 'dataset_query') {
    const queries = spec.value.datasetQueries || []
    const usedQueries = new Set(queries.map((q: any) => q.code))
    let qserial = queries.filter((q: any) => String(q.code || '').startsWith('dq_')).length + 1
    let queryCode = `dq_${String(qserial).padStart(3, '0')}`
    while (usedQueries.has(queryCode)) { qserial += 1; queryCode = `dq_${String(qserial).padStart(3, '0')}` }
    const definition = { ...payload.queryDefinition, code: queryCode }
    spec.value.datasetQueries = [...queries, definition]
    // 保留向导生成的万元换算/条件IF/分式等包装，只把临时预览查询编码换成正式具名编码。
    token = String(payload.rawExpression).replaceAll('dq_live_preview', queryCode)
  }
  if (payload.sourceGroup !== 'variables' || payload.forceHelper) {
    // 单元格公式引擎只直接支持坐标运算、SUM/BAL和表内变量引用；函数型取数统一沉淀为有业务名称的表内取数变量。
    const vars = spec.value.variables || []
    let helper = vars.find((v: any) => String(v.expression || '').trim() === token)
    if (!helper) {
      const used = new Set<string>([...vars.map((v: any) => v.code), ...publicVars.value.map((v: any) => v.code), ...baseMetrics.value.map((m: any) => m.code)])
      let serial = vars.filter((v: any) => String(v.code || '').startsWith('local_get_')).length + 1
      let helperCode = `local_get_${String(serial).padStart(3, '0')}`
      while (used.has(helperCode)) { serial += 1; helperCode = `local_get_${String(serial).padStart(3, '0')}` }
      const fmt = ['wan', 'percent', 'integer', 'number2'].includes(payload.format) ? payload.format : 'number2'
      const label = String(payload.label || '业务取数').slice(0, 60)
      helper = { code: helperCode, name: `${label}（取数）`.slice(0, 80), description: `由业务取数向导生成：${payload.subtitle || label}；口径 ${token}`.slice(0, 300), expression: token, format: fmt, valueType: 'number' }
      spec.value.variables = [...vars, helper]
    }
    token = `{{${helper.code}}}`
  }
  const old = String(payload.existingFormula || '').trim().replace(/^=/, '')
  let finalFormula = token
  if (old && payload.combine !== 'replace') {
    if (payload.combine === 'add') finalFormula = `(${old}) + (${token})`
    else if (payload.combine === 'subtract') finalFormula = `(${old}) - (${token})`
    else if (payload.combine === 'multiply') finalFormula = `(${old}) * (${token})`
    else if (payload.combine === 'divide') finalFormula = `(${old}) / (${token})`
  }
  updateCell(selection.value.r1, selection.value.c1, (cell) => {
    cell.kind = 'formula'; delete cell.value; delete cell.variable; delete cell.textValue
    cell.formula = finalFormula
    cell.format = ['wan', 'percent', 'integer', 'number2', 'text'].includes(payload.format) ? payload.format : 'number2'
  })
  bindingPickerOpen.value = false
  ElMessage.success(`已从“${payload.label}”取数并自动写入公式；已生成表内取数变量，无需手工维护编码`)
}

function bindVariable(varCode: string) {
  if (!isAdminDesign.value) return
  updateCell(selection.value.r1, selection.value.c1, (cell) => {
    cell.kind = 'bound'
    cell.variable = varCode
    delete cell.value
  })
  bindingPickerOpen.value = false
}

function clearBinding() {
  setCellKind('static')
}

function setInputDraft(key: string, raw: string) {
  const cell = activeSpec.value.cells?.[key]
  const fmt = cell?.format || 'number2'
  inputItems[key] = {
    ...(inputItems[key] || {}),
    value: raw,
    text: formatDraftInput(raw, fmt),
    source: String(raw).trim() ? 'period' : 'empty',
    updatedBy: inputItems[key]?.updatedBy || '',
    updatedAt: inputItems[key]?.updatedAt || null,
  }
  if (!inputDirtyKeys.value.includes(key)) inputDirtyKeys.value = [...inputDirtyKeys.value, key]
  inputError.value = ''
}

function applyInputResponse(response: any) {
  for (const key of Object.keys(inputItems)) delete inputItems[key]
  Object.assign(inputItems, response?.items || {})
  inputDirtyKeys.value = []
}

async function loadInputs() {
  const seq = ++inputLoadSeq
  const requestedPeriod = designPeriod.value
  inputError.value = ''
  if (!requestedPeriod) {
    applyInputResponse({ items: {} })
    loadedInputPeriod.value = ''
    return
  }
  try {
    const response = await api.templateInputs(code.value, requestedPeriod)
    // 只接受最后一次请求且期间仍一致的响应，防止旧期间响应覆盖新期间手填值。
    if (seq !== inputLoadSeq || requestedPeriod !== designPeriod.value) return
    applyInputResponse(response)
    loadedInputPeriod.value = requestedPeriod
  } catch (error) {
    if (seq !== inputLoadSeq || requestedPeriod !== designPeriod.value) return
    applyInputResponse({ items: {} })
    loadedInputPeriod.value = requestedPeriod
    inputError.value = error instanceof ApiError ? error.message : '读取手填值失败。'
  }
}

async function persistInputs(silent = false): Promise<boolean> {
  if (!inputDirtyKeys.value.length) return true
  if (inputSaving.value) return false
  const savePeriod = designPeriod.value
  inputSaving.value = true
  inputError.value = ''
  try {
    const values: Record<string, string> = {}
    for (const key of inputDirtyKeys.value) values[key] = String(inputItems[key]?.value ?? '')
    const response = await api.saveTemplateInputs(code.value, savePeriod, values)
    // 保存响应只回填到发起保存的期间；期间已切换时交给新的 loadInputs 重新读取。
    if (designPeriod.value === savePeriod) {
      applyInputResponse(response)
      loadedInputPeriod.value = savePeriod
    }
    if (!silent) ElMessage.success(`${savePeriod} 手填值已保存；预览/生成会使用新值`)
    return true
  } catch (error) {
    inputError.value = error instanceof ApiError ? error.message : '保存手填值失败。'
    ElMessage.error(inputError.value)
    return false
  } finally {
    inputSaving.value = false
  }
}

async function saveInputsAction() {
  const ok = await persistInputs()
  if (ok && mode.value === 'preview') await runPreview()
}

function mutateTextParts(mutator: (parts: any[]) => void) {
  if (!isAdminDesign.value) return
  updateCell(selection.value.r1, selection.value.c1, (cell) => {
    if (cell.kind !== 'textTemplate') return
    const parts = clone(cell.parts || [])
    mutator(parts)
    cell.parts = parts
  })
  actionError.value = ''
}

function addTextPart() {
  mutateTextParts((parts) => {
    const last = parts[parts.length - 1]
    if (last && last.type === 'text' && !String(last.text || '').trim()) return
    parts.push({ type: 'text', text: '' })
  })
}

function addValuePart() {
  mutateTextParts((parts) => {
    parts.push({ type: 'value', expression: '', format: 'number2' })
  })
}

function removeTextPart(index: number) {
  if ((selectedCell.value.parts || []).length <= 1) {
    ElMessage.warning('动态文字至少需要保留一段；可以直接修改当前段内容')
    return
  }
  mutateTextParts((parts) => {
    parts.splice(index, 1)
  })
}

function moveTextPart(index: number, delta: number) {
  mutateTextParts((parts) => {
    const target = index + delta
    if (target < 0 || target >= parts.length) return
    const [moved] = parts.splice(index, 1)
    parts.splice(target, 0, moved)
  })
}

function insertTextTemplateToken(index: number, code: string) {
  if (!code) return
  const part = selectedCell.value.parts?.[index]
  if (!part || part.type !== 'value') return
  const expression = String(part.expression || '').trimEnd()
  const token = `{{${code}}}`
  if (!expression) part.expression = token
  else if (/[+\-*/]\s*$/.test(expression) || expression.endsWith('(')) part.expression = `${expression}${expression.endsWith(' ') || expression.endsWith('(') ? '' : ' '}${token}`
  else part.expression = `${expression} + ${token}`
  actionError.value = ''
}

function textValueOrdinal(index: number): number {
  const parts = selectedCell.value.parts || []
  let ordinal = 0
  for (let i = 0; i <= index && i < parts.length; i += 1) {
    if (parts[i].type === 'value') ordinal += 1
  }
  return ordinal
}

function styleOfSelected(): Record<string, any> {
  return selectedCell.value.style || {}
}

function applyStyle(patch: Record<string, any>) {
  if (!isAdminDesign.value) return
  const { r1, r2, c1, c2 } = selection.value
  for (let r = r1; r <= r2; r += 1) {
    for (let c = c1; c <= c2; c += 1) {
      if (hiddenCells.value.has(`${r}:${c}`)) continue
      updateCell(r, c, (cell) => {
        const next = { ...(cell.style || {}) }
        for (const [key, value] of Object.entries(patch)) {
          if (value === null || value === undefined || value === '') delete next[key]
          else next[key] = value
        }
        if (Object.keys(next).length) cell.style = next
        else delete cell.style
      })
    }
  }
}

function onFontColor(event: Event) {
  applyStyle({ color: (event.target as HTMLInputElement).value })
}

function onBorderColor(event: Event) {
  borderColor.value = (event.target as HTMLInputElement).value
}

function toggleFormatPainter() {
  if (formatPainter.value) {
    formatPainter.value = null
    return
  }
  formatPainter.value = clone(selectedCell.value.style || {})
  ElMessage.info('格式刷已取源：点击目标单元格应用样式')
}

function applyBorderPreset(preset: string) {
  if (!isAdminDesign.value) return
  const { r1, r2, c1, c2 } = selection.value
  for (let r = r1; r <= r2; r += 1) {
    for (let c = c1; c <= c2; c += 1) {
      if (hiddenCells.value.has(`${r}:${c}`)) continue
      updateCell(r, c, (cell) => {
        const style = { ...(cell.style || {}) }
        const borders = { ...(style.borders || {}) }
        if (preset === 'none') {
          for (const side of ['top', 'right', 'bottom', 'left']) borders[side] = 'none'
        } else if (preset === 'all') {
          for (const side of ['top', 'right', 'bottom', 'left']) borders[side] = borderLine.value
        } else if (preset === 'outer') {
          if (r === r1) borders.top = borderLine.value
          if (r === r2) borders.bottom = borderLine.value
          if (c === c1) borders.left = borderLine.value
          if (c === c2) borders.right = borderLine.value
        } else if (preset === 'bottom') {
          if (r === r2) borders.bottom = borderLine.value
        } else if (preset === 'top') {
          if (r === r1) borders.top = borderLine.value
        } else if (preset === 'left') {
          if (c === c1) borders.left = borderLine.value
        } else if (preset === 'right') {
          if (c === c2) borders.right = borderLine.value
        }
        style.borders = borders
        style.borderColor = borderColor.value
        if (Object.keys(style).length) cell.style = style
        else delete cell.style
      })
    }
  }
  borderMenuOpen.value = false
}

function toggleBold() {
  applyStyle({ bold: !styleOfSelected().bold })
}

function toggleItalic() {
  applyStyle({ italic: !styleOfSelected().italic })
}

const bgPalette = [
  { value: '', label: '无填充' },
  { value: '#eaf3ff', label: '浅蓝' },
  { value: '#e8f8f2', label: '浅绿' },
  { value: '#fff6e8', label: '浅橙' },
  { value: '#f3f6fa', label: '浅灰' },
  { value: '#ffffff', label: '白色' },
]

function isMergedSelection(): boolean {
  return (spec.value.merges || []).some(
    (merge: any) =>
      merge.r1 === selection.value.r1 &&
      merge.c1 === selection.value.c1 &&
      merge.r2 === selection.value.r2 &&
      merge.c2 === selection.value.c2,
  )
}

function mergeSelection() {
  if (!isAdminDesign.value) return
  const { r1, r2, c1, c2 } = selection.value
  if (r1 === r2 && c1 === c2) {
    ElMessage.warning('请先拖选或按住 Shift 点选至少两个单元格')
    return
  }
  const exact = (spec.value.merges || []).find(
    (item: any) => item.r1 === r1 && item.c1 === c1 && item.r2 === r2 && item.c2 === c2,
  )
  if (exact) {
    spec.value.merges = spec.value.merges.filter((item: any) => item !== exact)
    ElMessage.success('已取消合并，原左上角内容保留')
    return
  }
  const conflicts = (spec.value.merges || []).some(
    (item: any) => !(item.r2 < r1 || item.r1 > r2 || item.c2 < c1 || item.c1 > c2),
  )
  if (conflicts) {
    ElMessage.warning('所选区域与已有合并区域相交，请先取消相关合并')
    return
  }
  for (let r = r1; r <= r2; r += 1) {
    for (let c = c1; c <= c2; c += 1) {
      if (r !== r1 || c !== c1) delete spec.value.cells[`${r}:${c}`]
    }
  }
  spec.value.merges.push({ r1, c1, r2, c2 })
  ElMessage.success('已合并所选单元格，内容与样式以左上角为准')
}

function deleteSelectedLines(axis: 'row' | 'col') {
  if (!isAdminDesign.value) return
  const start = axis === 'row' ? selection.value.r1 : selection.value.c1
  const end = axis === 'row' ? selection.value.r2 : selection.value.c2
  const count = end - start + 1
  const size = axis === 'row' ? spec.value.rows : spec.value.cols
  if (count >= size) { ElMessage.warning(`至少保留 1 ${axis === 'row' ? '行' : '列'}，不能删除整张网格`); return }
  const intersects = (spec.value.merges || []).filter((m: any) => axis === 'row' ? m.r1 <= end && m.r2 >= start : m.c1 <= end && m.c2 >= start)
  const partialMerge = intersects.some((m: any) => axis === 'row' ? (m.r1 < start || m.r2 > end) : (m.c1 < start || m.c2 > end))
  if (partialMerge) { ElMessage.warning(`选中${axis === 'row' ? '行' : '列'}穿过合并单元格；请整块包含合并区再删除，避免版式破损`); return }
  let broken = 0
  for (const [key, raw] of Object.entries(spec.value.cells || {})) {
    const [r, c] = key.split(':').map(Number)
    if (axis === 'row' ? r >= start && r <= end : c >= start && c <= end) continue
    // 公式格与动态文字数值段中的坐标引用都参与删除前检查，避免静默引用错格或越界。
    const hitsRemoved = cellExpressionEntries(raw as any).some((entry) => remapFormulaRefs(entry.expression, axis, start, end, -count) === null)
    if (hitsRemoved) broken += 1
  }
  if (broken) { ElMessage.warning(`选中${axis === 'row' ? '行' : '列'}仍被 ${broken} 个单元格的公式或动态文字引用；请先调整这些引用后再删除`); return }
  const next = clone(spec.value)
  const mapped: Record<string, any> = {}
  for (const [key, raw] of Object.entries(next.cells || {})) {
    const [r, c] = key.split(':').map(Number)
    if (axis === 'row' ? r >= start && r <= end : c >= start && c <= end) continue
    const nr = axis === 'row' && r > end ? r - count : r
    const nc = axis === 'col' && c > end ? c - count : c
    const cell = clone(raw) as any
    mapCellExpressions(cell, (expression) => remapFormulaRefs(expression, axis, start, end, -count))
    mapped[`${nr}:${nc}`] = cell
  }
  next.cells = mapped
  next.merges = (next.merges || []).filter((m: any) => !intersects.includes(m)).map((m: any) => {
    const out = { ...m }
    if (axis === 'row') { if (out.r1 > end) out.r1 -= count; if (out.r2 > end) out.r2 -= count }
    else { if (out.c1 > end) out.c1 -= count; if (out.c2 > end) out.c2 -= count }
    return out
  })
  if (axis === 'row') next.rows -= count
  else {
    next.colWidths = (next.colWidths || []).filter((_: any, i: number) => i < start || i > end)
    if (next.colWidths.length < next.cols - count) while (next.colWidths.length < next.cols - count) next.colWidths.push(120)
    next.cols -= count
  }
  spec.value = next
  if (axis === 'row') {
    anchor.r = Math.min(start, next.rows - 1); focus.r = anchor.r
    anchor.c = Math.min(selection.value.c1, next.cols - 1); focus.c = Math.min(selection.value.c2, next.cols - 1)
  } else {
    anchor.r = Math.min(selection.value.r1, next.rows - 1); focus.r = Math.min(selection.value.r2, next.rows - 1)
    anchor.c = Math.min(start, next.cols - 1); focus.c = anchor.c
  }
  formatPainter.value = null
  ElMessage.success(`已删除${axis === 'row' ? `第 ${start + 1}–${end + 1} 行` : `第 ${colName(start)}–${colName(end)} 列`}，共 ${count} ${axis === 'row' ? '行' : '列'}；可撤销`)
}

const copiedRange = ref<any>(null)
function cellDisplayText(cell: any): string {
  if (!cell) return ''
  if (cell.kind === 'static') return String(cell.value ?? '')
  if (cell.kind === 'formula') return `=${cell.formula || ''}`
  if (cell.kind === 'input') return String(cell.value ?? '')
  if (cell.kind === 'textTemplate') return (cell.parts || []).map((p: any) => p.type === 'text' ? p.text || '' : `{{${p.expression || ''}}}`).join('')
  return ''
}
function copySelection(cut = false) {
  if (!isAdminDesign.value) return
  const { r1, c1, r2, c2 } = selection.value
  const height = r2 - r1 + 1, width = c2 - c1 + 1
  const cells: Record<string, any> = {}
  const lines: string[] = []
  for (let dr = 0; dr < height; dr += 1) {
    const line: string[] = []
    for (let dc = 0; dc < width; dc += 1) {
      const raw = spec.value.cells[`${r1 + dr}:${c1 + dc}`]
      if (raw) cells[`${dr}:${dc}`] = clone(raw)
      line.push(cellDisplayText(raw).replace(/[\t\r\n]+/g, ' '))
    }
    lines.push(line.join('\t'))
  }
  copiedRange.value = { r1, c1, height, width, cells, text: lines.join('\n') }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) navigator.clipboard.writeText(copiedRange.value.text).catch(() => {})
  if (cut) { deleteSelectedContent(); ElMessage.success(`已剪切 ${height}×${width} 区域，可在目标单元格粘贴`) }
  else ElMessage.success(`已复制 ${height}×${width} 区域，可粘贴到本表或其他表`)
}
function clearTargetArea(target: any, top: number, left: number, height: number, width: number) {
  for (const key of Object.keys(target.cells || {})) {
    const [r, c] = key.split(':').map(Number)
    if (r >= top && r < top + height && c >= left && c < left + width) delete target.cells[key]
  }
  target.merges = (target.merges || []).filter((m: any) => m.r2 < top || m.r1 >= top + height || m.c2 < left || m.c1 >= left + width)
}
function pasteSelection() {
  if (!isAdminDesign.value || !copiedRange.value) { if (isAdminDesign.value) ElMessage.warning('请先复制一个单元格区域'); return }
  const clip = copiedRange.value
  const top = selection.value.r1, left = selection.value.c1
  if (top + clip.height > 100 || left + clip.width > 32) { ElMessage.warning('粘贴超出当前网格上限（100行×32列）'); return }
  const next = clone(spec.value)
  clearTargetArea(next, top, left, clip.height, clip.width)
  const dr = top - clip.r1, dc = left - clip.c1
  let failed = false
  for (const [rel, raw] of Object.entries(clip.cells)) {
    const [rr, cc] = rel.split(':').map(Number)
    const cell = clone(raw) as any
    // 复制粘贴时公式格与动态文字数值段一起按位移调整 A1 引用。
    const shiftedAll = mapCellExpressions(cell, (expression) => offsetCopiedFormula(expression, dr, dc))
    if (!shiftedAll) { failed = true; break }
    next.cells[`${top + rr}:${left + cc}`] = cell
  }
  if (failed) { ElMessage.warning('粘贴公式/动态文字的相对引用超出表格范围，未执行粘贴'); return }
  while (next.rows < top + clip.height) { next.rows += 1 }
  while (next.cols < left + clip.width) { next.colWidths.push(120); next.cols += 1 }
  spec.value = next
  anchor.r = top; anchor.c = left; focus.r = top + clip.height - 1; focus.c = left + clip.width - 1
  ElMessage.success(`已粘贴 ${clip.height}×${clip.width} 区域${dr || dc ? '，公式引用已按位移调整' : ''}；可撤销`)
}
async function pasteExternalText(text: string) {
  if (!isAdminDesign.value || !text) return false
  if (!text.includes('\t') && !text.includes('\n')) return false
  const lines = text.replace(/\r/g, '').split('\n'); if (lines[lines.length - 1] === '') lines.pop()
  const cells = lines.map((line) => line.split('\t')); const height = cells.length, width = Math.max(...cells.map((x) => x.length))
  const top = selection.value.r1, left = selection.value.c1
  if (top + height > 100 || left + width > 32) { ElMessage.warning('粘贴超出当前网格上限（100行×32列）'); return true }
  const next = clone(spec.value); clearTargetArea(next, top, left, height, width)
  for (let r = 0; r < height; r += 1) for (let c = 0; c < width; c += 1) {
    const value = cells[r][c] ?? ''
    if (!value) continue
    next.cells[`${top + r}:${left + c}`] = value.startsWith('=') ? { kind: 'formula', formula: value.slice(1), format: 'number2' } : { kind: 'static', value }
  }
  while (next.rows < top + height) next.rows += 1
  while (next.cols < left + width) { next.colWidths.push(120); next.cols += 1 }
  spec.value = next
  anchor.r = top; anchor.c = left; focus.r = top + height - 1; focus.c = left + width - 1
  ElMessage.success(`已从系统剪贴板粘贴 ${height}×${width} 区域；可撤销`)
  return true
}

function insertRowAt(at: number) {
  if (!isAdminDesign.value) return
  if (spec.value.rows >= 100) {
    ElMessage.warning('网格最多支持 100 行')
    return
  }
  const row = Math.min(Math.max(at, 0), spec.value.rows)
  const nextCells: Record<string, any> = {}
  for (const [key, raw] of Object.entries(spec.value.cells || {})) {
    const [r, c] = key.split(':').map(Number)
    const cell = clone(raw) as any
    const nr = r >= row ? r + 1 : r
    mapCellExpressions(cell, (expression) => shiftFormulaForInsert(expression, 'row', row, 1))
    nextCells[`${nr}:${c}`] = cell
  }
  spec.value.cells = nextCells
  spec.value.merges = (spec.value.merges || []).map((merge: any) => {
    const next = { ...merge }
    if (next.r1 >= row) { next.r1 += 1; next.r2 += 1 }
    else if (next.r2 >= row) next.r2 += 1
    return next
  })
  spec.value.rows += 1
  anchor.r = focus.r = Math.min(row, spec.value.rows - 1)
  formatPainter.value = null
  ElMessage.success(`已在第 ${row + 1} 行前插入 1 行`)
}

function insertColumnAt(at: number) {
  if (!isAdminDesign.value) return
  if (spec.value.cols >= 32) {
    ElMessage.warning('网格最多支持 32 列')
    return
  }
  const col = Math.min(Math.max(at, 0), spec.value.cols)
  const nextCells: Record<string, any> = {}
  for (const [key, raw] of Object.entries(spec.value.cells || {})) {
    const [r, c] = key.split(':').map(Number)
    const cell = clone(raw) as any
    const nc = c >= col ? c + 1 : c
    mapCellExpressions(cell, (expression) => shiftFormulaForInsert(expression, 'col', col, 1))
    nextCells[`${r}:${nc}`] = cell
  }
  spec.value.cells = nextCells
  spec.value.merges = (spec.value.merges || []).map((merge: any) => {
    const next = { ...merge }
    if (next.c1 >= col) { next.c1 += 1; next.c2 += 1 }
    else if (next.c2 >= col) next.c2 += 1
    return next
  })
  spec.value.colWidths = [...(spec.value.colWidths || [])]
  spec.value.colWidths.splice(Math.min(col, spec.value.colWidths.length), 0, 120)
  spec.value.cols += 1
  anchor.c = focus.c = Math.min(col, spec.value.cols - 1)
  formatPainter.value = null
  ElMessage.success(`已在第 ${colName(col)} 列左插入 1 列`)
}

function addRow() {
  insertRowAt(spec.value.rows)
}

function addColumn() {
  insertColumnAt(spec.value.cols)
}

function handleInsertCommand(command: string) {
  if (command === 'row-above') insertRowAt(selection.value.r1)
  else if (command === 'row-below') insertRowAt(selection.value.r2 + 1)
  else if (command === 'col-left') insertColumnAt(selection.value.c1)
  else if (command === 'col-right') insertColumnAt(selection.value.c2 + 1)
  else if (command === 'row-end') addRow()
  else if (command === 'col-end') addColumn()
}

function deleteSelectedContent() {
  if (!isAdminDesign.value) return
  const { r1, r2, c1, c2 } = selection.value
  for (let r = r1; r <= r2; r += 1) {
    for (let c = c1; c <= c2; c += 1) {
      if (hiddenCells.value.has(`${r}:${c}`)) continue
      const key = `${r}:${c}`
      const cell = spec.value.cells[key]
      if (!cell) continue
      // 清除内容保留原格式：所有单元格类型都变成空白固定格，而不是只清 static。
      if (cell.style && Object.keys(cell.style).length > 0) spec.value.cells[key] = { kind: 'static', value: '', style: clone(cell.style) }
      else delete spec.value.cells[key]
    }
  }
}

function onSheetKeydown(event: KeyboardEvent) {
  if (mode.value !== 'design') return
  const target = event.target as HTMLElement | null
  if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
  if (event.key === 'Delete' || event.key === 'Backspace') {
    event.preventDefault()
    deleteSelectedContent()
  } else if ((event.ctrlKey || event.metaKey) && ['z', 'y', 'c', 'x', 'v'].includes(event.key.toLowerCase())) {
    const key = event.key.toLowerCase()
    if (key === 'z') { event.preventDefault(); if (event.shiftKey) redoEdit(); else undoEdit() }
    else if (key === 'y') { event.preventDefault(); redoEdit() }
    else if (key === 'c') { event.preventDefault(); copySelection(false) }
    else if (key === 'x') { event.preventDefault(); copySelection(true) }
    else if (key === 'v') {
      event.preventDefault()
      const text = copiedRange.value?.text || ''
      // 外部剪贴板拥有最新内容时优先按 TSV 粘贴；普通单值保留内部复制的公式/样式。
      if (typeof navigator !== 'undefined' && navigator.clipboard?.readText) {
        navigator.clipboard.readText().then(async (current) => {
          if (current && current !== text && (current.includes('\t') || current.includes('\n'))) await pasteExternalText(current)
          else pasteSelection()
        }).catch(() => pasteSelection())
      } else pasteSelection()
    }
  } else if (event.key === 'Enter') {
    if (isAdminDesign.value) {
      event.preventDefault()
      sheetRef.value?.beginInlineEdit({ r: selection.value.r1, c: selection.value.c1, rowSpan: selectionHeight.value, colSpan: selectionWidth.value, key: selectedKey.value })
    }
  } else if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault()
    const delta: Record<string, [number, number]> = {
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
    }
    const [dr, dc] = delta[event.key]
    const r = Math.min(Math.max(selection.value.r1 + dr, 0), spec.value.rows - 1)
    const c = Math.min(Math.max(selection.value.c1 + dc, 0), spec.value.cols - 1)
    const merge = mergedByTop.value.get(`${r}:${c}`)
    anchor.r = merge?.r1 ?? r
    anchor.c = merge?.c1 ?? c
    focus.r = merge?.r2 ?? r
    focus.c = merge?.c2 ?? c
  }
}

async function loadTemplate() {
  loading.value = true
  loadError.value = ''
  try {
    const template = await api.template(code.value)
    const [publics, catalog] = await Promise.all([
      api.publicVariables(template.workspaceId),
      api.ledgerCatalog().catch(() => ({ books: [], metrics: [], auxDims: [] })),
    ])
    detail.value = template
    publicVars.value = publics.items
    ledgerCatalog.value = catalog
    spec.value = clone(template.draft)
    resetHistory()
    savedJson.value = JSON.stringify(spec.value)
    designPeriod.value = template.periods?.[0] || ''
    mode.value = 'design'
    previewResult.value = null
    previewSpec.value = null
    previewedKey.value = null
    previewPeriod.value = ''
    viewingSnapshot.value = false
    await loadInputs()
    anchor.r = 0
    anchor.c = 0
    focus.r = 0
    focus.c = 0
  } catch (error) {
    loadError.value = error instanceof ApiError ? error.message : '加载表样失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

function openTemplateInfoDialog() {
  if (!detail.value || !isAdmin.value) return
  templateInfoDialog.name = detail.value.template.name || ''
  templateInfoDialog.description = detail.value.template.description || ''
  templateInfoDialog.error = ''
  templateInfoDialog.visible = true
}

async function saveTemplateInfo() {
  if (!detail.value || templateInfoDialog.saving) return
  const name = templateInfoDialog.name.trim()
  const description = templateInfoDialog.description.trim()
  if (!name) { templateInfoDialog.error = '请填写表样名称。'; return }
  if (name.length > 160) { templateInfoDialog.error = '表样名称不能超过 160 个字符。'; return }
  if (description.length > 500) { templateInfoDialog.error = '表样描述不能超过 500 个字符。'; return }
  templateInfoDialog.saving = true
  templateInfoDialog.error = ''
  try {
    const response = await api.updateTemplateInfo(code.value, { name, description })
    detail.value.template = response.template
    templateInfoDialog.visible = false
    ElMessage.success('表样名称与描述已更新')
  } catch (error) {
    templateInfoDialog.error = error instanceof ApiError ? error.message : '保存表样名称与描述失败。'
  } finally {
    templateInfoDialog.saving = false
  }
}

async function saveDraft(silent = false): Promise<boolean> {
  if (busy.value) return false
  busy.value = 'save'
  actionError.value = ''
  try {
    const response = await api.saveTemplateDraft(code.value, {
      spec: clone(spec.value),
      baseRevision: detail.value.draftRevision,
    })
    detail.value = response
    spec.value = clone(response.draft)
    resetHistory()
    savedJson.value = JSON.stringify(spec.value)
    if (!silent) ElMessage.success(`草稿已保存 · 修订 r${response.draftRevision}`)
    return true
  } catch (error) {
    actionError.value = error instanceof ApiError ? error.message : '保存草稿失败。'
    ElMessage.error(actionError.value)
    return false
  } finally {
    busy.value = ''
  }
}

async function runPreview() {
  if (!designPeriod.value) {
    ElMessage.warning('请选择归属期间')
    return
  }
  if (inputDirty.value) {
    const savedInputs = await persistInputs(true)
    if (!savedInputs) return
  }
  if (busy.value) return
  busy.value = 'preview'
  actionError.value = ''
  const snapshot = clone(spec.value)
  const requestPeriod = designPeriod.value
  const requestKey = buildPreviewKey({ period: requestPeriod, specFingerprint: JSON.stringify(snapshot) })
  try {
    const response = await api.previewTemplate(code.value, { spec: snapshot, period: requestPeriod })
    previewResult.value = response
    previewSpec.value = response.spec
    previewedKey.value = requestKey
    previewPeriod.value = requestPeriod
    viewingSnapshot.value = false
    mode.value = 'preview'
    inspectorTab.value = 'cell'
    bindingPickerOpen.value = false
    ElMessage.success('预览已按当前草稿现场计算')
  } catch (error) {
    actionError.value = error instanceof ApiError ? error.message : '预览计算失败，请检查变量和表达式。'
    ElMessage.error(actionError.value)
  } finally {
    busy.value = ''
  }
}

async function backToDesign() {
  mode.value = 'design'
  previewSpec.value = null
  bindingPickerOpen.value = false
  inspectorTab.value = 'cell'
  viewingSnapshot.value = false
  // 快照只改展示期间；回到设计态若手填缓存不是当前设计期间（或从未加载）则重新读取。
  if (loadedInputPeriod.value !== designPeriod.value) await loadInputs()
}

async function publishTemplate() {
  if (!isAdmin.value) return
  if (busy.value) return
  actionError.value = ''
  if (dirty.value) {
    const saved = await saveDraft(true)
    if (!saved) return
  }
  if (inputDirty.value) {
    const savedInputs = await persistInputs(true)
    if (!savedInputs) return
  }
  busy.value = 'publish'
  try {
    const response = await api.publishTemplate(code.value, detail.value.draftRevision)
    detail.value = response
    previewResult.value = null
    previewSpec.value = null
    previewedKey.value = null
    previewPeriod.value = ''
    viewingSnapshot.value = false
    mode.value = 'design'
    ElMessage.success(`已发布为表样 v${response.publishedVersion}，公共变量版本已固定`)
    busy.value = ''
    // 发布后立刻用新版本生成一次正式结果，方便直接核验已固定的口径。
    await generateOfficial()
  } catch (error) {
    actionError.value = error instanceof ApiError ? error.message : '发布表样失败。'
    ElMessage.error(actionError.value)
  } finally {
    busy.value = ''
  }
}

async function generateOfficial() {
  if (busy.value) return
  if (!detail.value.publishedVersion) {
    ElMessage.warning('请先发布表样版本，再生成正式结果')
    return
  }
  if (dirty.value) {
    try {
      await ElMessageBox.confirm(
        `正式结果按已发布的表样 v${detail.value.publishedVersion} 生成，当前草稿中尚未保存或未发布的改动不会包含。继续生成吗？`,
        '使用已发布版本生成',
        { type: 'warning', confirmButtonText: '继续生成', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  if (inputDirty.value) {
    const savedInputs = await persistInputs(true)
    if (!savedInputs) return
  }
  actionError.value = ''
  busy.value = 'run'
  const requestPeriod = designPeriod.value
  const requestKey = buildPreviewKey({ period: requestPeriod, specFingerprint: JSON.stringify(spec.value) })
  try {
    const response = await api.runTemplate(code.value, requestPeriod)
    previewResult.value = response.result
    previewSpec.value = response.result.spec
    previewedKey.value = requestKey
    previewPeriod.value = response.result.period || requestPeriod
    viewingSnapshot.value = false
    mode.value = 'preview'
    inspectorTab.value = 'cell'
    ElMessage.success(`正式结果已生成并保存快照 · ${response.runId}，可在顶部“历史快照”再次查看`)
    await loadPublicVariables()
  } catch (error) {
    actionError.value = error instanceof ApiError ? error.message : '生成正式结果失败。'
    ElMessage.error(actionError.value)
  } finally {
    busy.value = ''
  }
}

async function runPreviewAgain() {
  mode.value = 'design'
  viewingSnapshot.value = false
  await runPreview()
}

async function openSnapshots() {
  snapshotOpen.value = true
  snapshotsLoading.value = true
  try { snapshots.value = (await api.templateRuns(code.value)).items } catch (error) { ElMessage.error(error instanceof ApiError ? error.message : '加载历史快照失败') } finally { snapshotsLoading.value = false }
}

async function openSnapshot(run: any) {
  if (!run.hasSnapshot) return
  busy.value = 'preview'
  try {
    const response = await api.templateRunResult(run.id)
    previewResult.value = response.result
    previewSpec.value = response.result.spec
    previewedKey.value = null
    previewPeriod.value = response.result.period || run.period || ''
    viewingSnapshot.value = true
    // 不改 designPeriod，也不把手填缓存当作快照期间使用；回设计态时按需重新 loadInputs。
    mode.value = 'preview'
    inspectorTab.value = 'cell'
    snapshotOpen.value = false
    ElMessage.success(`正在查看已保存的正式结果快照 · ${run.id}`)
  } catch (error) { ElMessage.error(error instanceof ApiError ? error.message : '读取快照失败') } finally { busy.value = '' }
}

async function exportExcel() {
  // 仅使用与当前“归属期间 + 草稿指纹”一致的结果。查看历史快照是唯一允许按快照期间导出的情形。
  if (mode.value === 'preview' && previewStale.value) {
    ElMessage.warning('当前预览已失效：归属期间或草稿已变化，请先重新预览再导出')
    return
  }
  busy.value = 'export'
  actionError.value = ''
  try {
    let payload: any
    if (viewingSnapshot.value && previewResult.value?.runId) {
      payload = { period: previewPeriod.value || previewResult.value.period || designPeriod.value, runId: previewResult.value.runId }
    } else if (mode.value === 'preview' && previewResult.value && previewedKey.value === currentPreviewKey.value) {
      payload = { period: previewPeriod.value || designPeriod.value }
      if (previewMode.value === 'official' && previewResult.value.runId) payload.runId = previewResult.value.runId
      else if (previewMode.value === 'preview' && previewResult.value.spec) payload.spec = previewResult.value.spec
    } else {
      // 设计态没有可信预览时，让服务端按已保存草稿 + 当前设计期间重新计算，绝不沿用旧预览的期间/spec。
      payload = { period: designPeriod.value }
    }
    const { blob, filename } = await api.downloadTemplateExcel(code.value, payload)
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url; anchor.download = filename; document.body.appendChild(anchor); anchor.click(); anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    ElMessage.success(`已导出 ${filename}`)
  } catch (error) {
    actionError.value = error instanceof ApiError ? error.message : '导出 Excel 失败'
    ElMessage.error(actionError.value)
  } finally { busy.value = '' }
}

async function loadPublicVariables() {
  try {
    publicVars.value = (await api.publicVariables(detail.value?.workspaceId)).items
  } catch {
    // 保留已加载的公共变量列表
  }
}

function openNewLocal() {
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 36).toString(36)}`
  Object.assign(varForm, {
    code: `local_${suffix}`,
    name: '',
    description: '',
    expression: '',
    format: 'wan',
  })
  Object.assign(varDialog, { visible: true, kind: 'local-create', editingCode: '', promotionSource: '' })
  varError.value = ''
}

function openEditLocal(variable: any) {
  Object.assign(varForm, {
    code: variable.code,
    name: variable.name,
    description: variable.description || '',
    expression: variable.expression,
    format: variable.format || 'number2',
  })
  Object.assign(varDialog, { visible: true, kind: 'local-edit', editingCode: variable.code, promotionSource: '' })
  varError.value = ''
}

function suggestedPublicCode(localCode: string): string {
  let base = `pub_${localCode.replace(/^local_/, '')}`
  if (!/^pub_[a-z][a-z0-9_]{2,60}$/.test(base)) base = `pub_${Date.now().toString(36)}`
  const existing = new Set(publicVars.value.map((item: any) => item.code))
  let candidate = base
  let suffix = 2
  while (existing.has(candidate)) {
    candidate = `${base}_v${suffix}`
    suffix += 1
  }
  return candidate
}

function openNewPublic(prefill?: any, promotionSource = '') {
  let suggested = `pub_${Date.now().toString(36)}`
  if (prefill?.code) suggested = suggestedPublicCode(prefill.code)
  Object.assign(varForm, {
    code: suggested,
    name: prefill?.name || '',
    description: prefill?.description || '',
    expression: prefill?.expression || '',
    format: prefill?.format || 'wan',
  })
  Object.assign(varDialog, {
    visible: true,
    kind: 'public-create',
    editingCode: '',
    promotionSource,
  })
  varError.value = ''
}

function openEditPublic(variable: any) {
  Object.assign(varForm, {
    code: variable.code,
    name: variable.name,
    description: variable.description || '',
    expression: variable.expression,
    format: variable.format || 'number2',
  })
  Object.assign(varDialog, { visible: true, kind: 'public-edit', editingCode: variable.code, promotionSource: '' })
  varError.value = ''
}

function openPromoteLocal(variable: any) {
  const localRefs = expressionRefs(variable.expression).filter((item) => item.startsWith('local_'))
  if (localRefs.length) {
    ElMessage.warning('该表内变量还依赖其他表内变量，暂时不能直接提升。请先让它只引用数据层/加工层指标或公共变量。')
    return
  }
  openNewPublic(variable, variable.code)
}

function insertToken(tokenCode: string) {
  const token = `{{${tokenCode}}}`
  const current = varForm.expression.trimEnd()
  if (!current) varForm.expression = token
  else if (/\{\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\}$/.test(current)) varForm.expression = `${current} ${token}`
  else varForm.expression = `${current}${/\s$/.test(current) ? '' : ' '}${token}`
  varError.value = ''
}

function scheduleLedgerAccountSearch() {
  if (ledgerSearchTimer) clearTimeout(ledgerSearchTimer)
  if (historyTimer) clearTimeout(historyTimer)
  ledgerSearchTimer = setTimeout(() => {
    loadLedgerAccounts()
  }, 220)
}

async function loadLedgerAccounts() {
  const seq = ++ledgerSearchSeq
  ledgerAccountsLoading.value = true
  try {
    const response = await api.ledgerAccounts(LEDGER_BOOK, ledgerAccountSearch.value.trim(), 30)
    if (seq === ledgerSearchSeq) ledgerAccounts.value = response.items
  } catch {
    if (seq === ledgerSearchSeq) ledgerAccounts.value = []
  } finally {
    if (seq === ledgerSearchSeq) ledgerAccountsLoading.value = false
  }
}

function openLedgerPicker(target: 'variable' | 'cell' | 'textValue', valueIndex?: number) {
  if (!ledgerMetrics.value.length) {
    ElMessage.warning('科目余额目录尚未加载，请确认已初始化账簿登记并重新打开页面')
    return
  }
  ledgerDialog.target = target
  ledgerValueIndex.value = typeof valueIndex === 'number' ? valueIndex : null
  ledgerDialog.visible = true
  ledgerError.value = ''
  ledgerForm.account = ''
  ledgerForm.accountLabel = ''
  ledgerForm.metric = 'END_DEBIT'
  ledgerForm.start = ''
  ledgerForm.end = ''
  ledgerForm.exact = false
  ledgerForm.currency = ''
  ledgerForm.divideWan = target === 'variable'
    ? varForm.format === 'wan'
    : target === 'textValue'
      ? true
      : (selectedCell.value.format || 'number2') === 'wan'
  ledgerAux.value = []
  ledgerAccountSearch.value = ''
  ledgerAccounts.value = []
  scheduleLedgerAccountSearch()
}

function selectLedgerAccount(item: any) {
  ledgerForm.account = item.code
  ledgerForm.accountLabel = `${item.code} · ${item.name}`
  ledgerError.value = ''
}

function addLedgerAux() {
  const used = new Set(ledgerAux.value.map((item) => item.dim))
  const next = ledgerAuxDims.value.find((item: any) => !used.has(item.key))
  if (!next) {
    ElMessage.warning('已添加全部辅助核算维度')
    return
  }
  ledgerAux.value.push({ dim: next.key, value: '' })
}

function removeLedgerAux(index: number) {
  ledgerAux.value.splice(index, 1)
}

function insertLedgerReference() {
  const expr = generatedLedgerExpression.value
  if (!expr) {
    ledgerError.value = '请先通过搜索选择科目'
    return
  }
  if (ledgerDialog.target === 'variable') {
    const current = varForm.expression.trim()
    varForm.expression = current ? `${current} + ${expr}` : expr
    varError.value = ''
    ElMessage.success('科目余额引用已插入变量表达式')
  } else if (ledgerDialog.target === 'textValue') {
    const index = ledgerValueIndex.value
    const part = index === null ? null : selectedCell.value.parts?.[index]
    if (!part || part.type !== 'value') {
      ledgerError.value = '当前数值段已变化，请关闭后重试'
      return
    }
    const current = String(part.expression || '').trim()
    part.expression = current ? `${current} + ${expr}` : expr
    actionError.value = ''
    ElMessage.success('科目余额引用已插入数值段')
  } else {
    const cell = selectedCell.value
    if (cell.kind !== 'formula') {
      ledgerError.value = '当前单元格不是公式单元格'
      return
    }
    const current = String(cell.formula || '').trim()
    updateCell(selection.value.r1, selection.value.c1, (target) => {
      target.kind = 'formula'
      target.formula = current ? `${current} + ${expr}` : expr
      target.format = target.format || 'number2'
    })
    ElMessage.success('科目余额引用已插入公式')
  }
  ledgerDialog.visible = false
}

function promoteLocalReferences(oldCode: string, newCode: string) {
  for (const cell of Object.values(spec.value.cells) as any[]) {
    if (cell.kind === 'bound' && cell.variable === oldCode) cell.variable = newCode
    // 公式格与动态文字数值段统一改写（规范编码或 {{编码}} 两种输入形态）。
    mapCellExpressions(cell, (expression) => rewriteVariableReferences(expression, oldCode, newCode))
  }
  for (const variable of spec.value.variables || []) {
    if (variable.code !== oldCode) variable.expression = rewriteVariableReferences(variable.expression, oldCode, newCode)
  }
  spec.value.variables = (spec.value.variables || []).filter((item: any) => item.code !== oldCode)
  if (previewResult.value?.variableValues?.[oldCode]) {
    previewResult.value.variableValues[newCode] = previewResult.value.variableValues[oldCode]
    delete previewResult.value.variableValues[oldCode]
  }
}

async function saveVariableDialog() {
  varError.value = ''
  if (!varForm.name.trim()) {
    varError.value = '请填写变量名称。'
    return
  }
  if (!varForm.expression.trim()) {
    varError.value = '请填写变量表达式，点击下方指标标签可以插入引用。'
    return
  }
  varSaving.value = true
  try {
    if (!isPublicDialog.value) {
      const candidate = {
        code: varForm.code.trim(),
        name: varForm.name.trim(),
        description: varForm.description.trim(),
        expression: varForm.expression.trim(),
        format: varForm.format,
        valueType: 'number',
      }
      const nextVariables = (spec.value.variables || [])
        .filter((item: any) => item.code !== varDialog.editingCode)
        .map((item: any) => clone(item))
      nextVariables.push(candidate)
      await api.validateTemplateVariables(code.value, nextVariables)
      spec.value.variables = nextVariables
      ElMessage.success(varDialog.kind === 'local-edit' ? '表内变量已更新，保存草稿后生效' : '已添加表内变量')
    } else {
      const payload = {
        name: varForm.name.trim(),
        description: varForm.description.trim(),
        expression: varForm.expression.trim(),
        format: varForm.format,
      }
      let saved: any
      if (varDialog.kind === 'public-create') {
    const response = await api.createPublicVariable({ ...payload, code: varForm.code.trim(), workspaceId: detail.value.workspaceId })
        saved = response.variable
        publicVars.value.push(saved)
        if (varDialog.promotionSource) promoteLocalReferences(varDialog.promotionSource, saved.code)
        ElMessage.success('公共变量已创建，当前表样引用已同步更新')
      } else {
        const response = await api.updatePublicVariable(varDialog.editingCode, payload)
        saved = response.variable
        const index = publicVars.value.findIndex((item: any) => item.code === saved.code)
        if (index >= 0) publicVars.value[index] = saved
        ElMessage.success(`公共变量已生成新版本 v${saved.version}`)
      }
      previewResult.value = null
      previewSpec.value = null
      previewedKey.value = null
      viewingSnapshot.value = false
    }
    varDialog.visible = false
  } catch (error) {
    varError.value = error instanceof ApiError ? error.message : '保存变量失败，请检查表达式。'
  } finally {
    varSaving.value = false
  }
}

async function deleteLocalVariable(variable: any) {
  // 统一检查绑定格、公式格以及动态文字数值段中的变量引用，避免删除后留下静默失效的引用。
  const inCells = Object.values(spec.value.cells).some(
    (cell: any) => (cell.kind === 'bound' && cell.variable === variable.code)
      || cellExpressions(cell).some((expression) => expressionUsesVariable(expression, variable.code)),
  )
  if (inCells) {
    ElMessage.warning('该变量仍被公式单元格或动态文字引用，请先调整或删除相关引用。')
    return
  }
  const inOthers = (spec.value.variables || []).some(
    (item: any) => item.code !== variable.code && expressionUsesVariable(item.expression, variable.code),
  )
  if (inOthers) {
    ElMessage.warning('其他表内变量仍引用它，请先调整相关公式。')
    return
  }
  try {
    await ElMessageBox.confirm(`确定删除表内变量「${variable.name}」吗？`, '删除表内变量', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  spec.value.variables = spec.value.variables.filter((item: any) => item.code !== variable.code)
  ElMessage.success('已删除表内变量，保存草稿后生效')
}

function variableValue(varCode: string): any {
  if (!previewResult.value) return null
  if (mode.value !== 'preview' && !previewedSpecMatches.value) return null
  return previewResult.value.variableValues?.[varCode] || null
}

async function onPeriodChange() {
  if (inputDirty.value) {
    ElMessage.warning('当前期间有未保存的手填值，请先保存后再切换期间')
    designPeriod.value = loadedInputPeriod.value || designPeriod.value
    return
  }
  await loadInputs()
  if (mode.value === 'preview') await runPreviewAgain()
}

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value && !inputDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(async () => {
  if (!dirty.value && !inputDirty.value) return true
  try {
    await ElMessageBox.confirm('当前表样有未保存的修改或手填值，离开后将丢失。确定离开吗？', '离开表样设计', {
      type: 'warning',
      confirmButtonText: '离开',
      cancelButtonText: '继续编辑',
    })
    return true
  } catch {
    return false
  }
})

watch(
  selectedKey,
  () => {
    bindingPickerOpen.value = false
  },
)
watch(ledgerAccountSearch, scheduleLedgerAccountSearch)

onMounted(() => {
  window.addEventListener('mouseup', onWindowMouseUp)
  window.addEventListener('beforeunload', handleBeforeUnload)
  loadTemplate()
})
onBeforeUnmount(() => {
  window.removeEventListener('mouseup', onWindowMouseUp)
  window.removeEventListener('beforeunload', handleBeforeUnload)
  if (ledgerSearchTimer) clearTimeout(ledgerSearchTimer)
})
</script>

<template>
  <div class="tmpl-page page-wrap">
    <div v-if="loading" class="surface-card tmpl-loading">
      <el-icon class="is-loading" :size="25"><RefreshRight /></el-icon>
      <strong>正在打开表样设计器…</strong>
      <span>读取固定网格、变量定义与公共变量库</span>
    </div>

    <div v-else-if="loadError" class="surface-card tmpl-loading error">
      <el-icon :size="26"><Warning /></el-icon>
      <strong>无法打开表样</strong>
      <span>{{ loadError }}</span>
      <el-button type="primary" plain @click="loadTemplate">重新加载</el-button>
    </div>

    <template v-else-if="detail">
      <div class="tmpl-heading">
        <div>
          <button type="button" class="tmpl-back" @click="backToWorkspace"><el-icon><ArrowLeft /></el-icon>返回项目工作区</button>
          <div class="tmpl-eyebrow"><span>SPREADSHEET STUDIO</span><i></i><span>表样 · 固定网格首版</span></div>
          <div class="tmpl-title-row">
            <h1 class="page-title">{{ detail.template.name }}</h1>
            <button v-if="isAdmin" type="button" class="title-edit-btn" :disabled="busy !== ''" title="编辑固定表样的名称和描述" @click="openTemplateInfoDialog"><el-icon><EditPen /></el-icon>编辑名称与描述</button>
          </div>
          <p class="page-desc">{{ detail.template.description }}</p>
        </div>
        <div class="publish-card">
          <div class="publish-state">
            <span class="publish-icon" :class="{ live: detail.publishedVersion }"><el-icon><component :is="detail.publishedVersion ? CircleCheck : EditPen" /></el-icon></span>
            <div><small>发布状态</small><strong>{{ detail.publishedVersion ? `已发布 v${detail.publishedVersion}` : '尚未发布' }}</strong></div>
          </div>
          <i></i>
          <div class="publish-meta"><small>草稿修订</small><strong>r{{ detail.draftRevision }} · {{ detail.draftUpdatedBy }}</strong></div>
          <span class="dirty-flag" :class="{ dirty }">{{ dirty ? '有未保存修改' : '草稿已保存' }}</span>
        </div>
      </div>

      <div class="tmpl-commandbar surface-card">
        <div class="mode-switch">
          <button type="button" :class="{ active: mode === 'design' }" @click="mode === 'preview' && backToDesign()"><el-icon><Grid /></el-icon>设计表样</button>
          <button type="button" :class="{ active: mode === 'preview' }" :disabled="busy === 'preview' || busy === 'run'" @click="mode === 'design' ? runPreview() : runPreviewAgain()"><el-icon><View /></el-icon>预览结果</button>
        </div>
        <div class="command-period">
          <span>归属期间</span>
          <PeriodSelect v-model="designPeriod" :periods="periods" :disabled="busy !== ''" width="132px" @change="onPeriodChange" />
        </div>
        <el-button plain size="small" :loading="snapshotsLoading" @click="openSnapshots"><el-icon><Tickets /></el-icon>历史快照</el-button>
        <el-button plain size="small" :loading="busy === 'export'" :disabled="(busy !== '' && busy !== 'export') || (mode === 'preview' && previewStale)" @click="exportExcel"><el-icon><Download /></el-icon>导出 Excel</el-button>
        <el-button v-if="isPlatformAdmin" type="danger" plain size="small" :loading="busy === 'delete'" :disabled="busy !== '' && busy !== 'delete'" @click="deleteCurrentTemplate"><el-icon><Delete /></el-icon>删除表样</el-button>
        <div class="command-actions">
          <template v-if="mode === 'design'">
            <span v-if="!isAdmin" class="viewer-tag"><el-icon><Lock /></el-icon>只读账号 · 可预览，不可编辑或保存</span>
            <template v-else>
              <span class="save-note">{{ dirty ? '修改仅保存在当前浏览器，记得保存草稿' : `上次保存于 ${fmtShortDateTime(detail.draftUpdatedAt)}` }}</span>
              <el-button plain :loading="busy === 'save'" :disabled="!dirty || busy !== ''" @click="saveDraft()"><el-icon><Check /></el-icon>保存草稿</el-button>
            </template>
          </template>
          <template v-else>
            <el-tooltip v-if="isAdmin" content="保存当前草稿并发布为新的不可变版本，固定当前公共变量版本" placement="bottom">
              <el-button plain :loading="busy === 'publish'" :disabled="busy !== ''" @click="publishTemplate"><el-icon><Collection /></el-icon>发布为新版本</el-button>
            </el-tooltip>
            <el-tooltip :disabled="!!detail.publishedVersion" content="请先发布一个版本，再生成正式结果" placement="bottom">
              <span><el-button type="primary" :loading="busy === 'run'" :disabled="busy !== '' || !detail.publishedVersion" @click="generateOfficial"><el-icon><CircleCheck /></el-icon>生成正式结果</el-button></span>
            </el-tooltip>
          </template>
        </div>
      </div>

      <el-drawer v-model="snapshotOpen" title="正式结果快照" size="440px">
        <p class="snapshot-help">每次点击“生成正式结果”都会保存一份不可变快照；之后修改草稿或发布新版本都不会改变旧快照。点击“查看快照”可恢复当时的结果画面。</p>
        <div v-if="!snapshots.length" class="snapshot-empty">暂无正式结果快照。回到表样后点击“生成正式结果”。</div>
        <div v-for="run in snapshots" :key="run.id" class="snapshot-item">
          <div class="snapshot-title"><strong>{{ run.periodLabel }} · 表样 v{{ run.templateVersion }}</strong><el-tag size="small" :type="run.status === 'success' ? 'success' : 'danger'">{{ run.status }}</el-tag></div>
          <div class="snapshot-meta">{{ fmtShortDateTime(run.finishedAt || run.startedAt) }} · {{ run.createdBy || '系统' }} · 运行 {{ run.id }}</div>
          <el-button size="small" :disabled="!run.hasSnapshot" @click="openSnapshot(run)">查看快照</el-button>
        </div>
      </el-drawer>

      <transition name="notice-fade">
        <div v-if="actionError" class="tmpl-error"><span><el-icon><WarningFilled /></el-icon></span><p>{{ actionError }}</p><button type="button" @click="actionError = ''"><el-icon><Close /></el-icon></button></div>
      </transition>

      <div v-if="mode === 'preview' && previewResult" class="preview-banner" :class="previewMode === 'official' ? 'official' : 'draft'">
        <span class="preview-banner-icon"><el-icon :size="18"><component :is="previewMode === 'official' ? CircleCheck : View" /></el-icon></span>
        <div v-if="previewMode === 'official'">
          <strong>正式结果快照 · 期间 {{ previewPeriod || previewResult.period || '—' }} · 表样 v{{ previewResult.templateVersion }} · 运行 <span class="mono">{{ previewResult.runId }}</span></strong>
          <p>由已发布版本与固定公共变量版本生成于 {{ fmtShortDateTime(previewResult.generatedAt) }}，耗时 {{ previewResult.durationMs }} ms。此结果已保存快照，不随之后的草稿修改变化。</p>
        </div>
        <div v-else>
          <strong>当前为草稿预览 · 尚未发布 · 归属期间 {{ previewPeriod || designPeriod || '—' }}</strong>
          <p>预览使用当前草稿与公共变量最新版本现场计算，便于核对绑定与变量结果；只有发布后的版本才能生成正式结果快照。</p>
        </div>
        <span v-if="previewResult.warnings?.length" class="preview-warning"><el-icon><InfoFilled /></el-icon>{{ previewResult.warnings[0] }}</span>
      </div>
      <div v-if="mode === 'preview' && previewStale" class="tmpl-preview-stale">
        <el-icon><WarningFilled /></el-icon>
        <span>当前预览已失效：归属期间或草稿已变化，请重新点击「预览结果」。失效结果仅供对照，不用于导出。</span>
      </div>

      <div class="tmpl-workspace" :class="{ 'inspector-collapsed': inspectorCollapsed }">
        <section class="surface-card sheet-panel">
          <div class="sheet-sticky-tools">
          <div v-if="mode === 'design'" class="format-toolbar">
            <div class="selection-info"><el-icon><EditPen /></el-icon><strong>{{ selectionLabel }}</strong><span>{{ selectedCellKind === 'bound' ? '绑定单元格' : selectedCellKind === 'formula' ? '公式单元格' : selectedCellKind === 'input' ? '手填单元格' : selectedCellKind === 'textTemplate' ? '动态文字' : '固定单元格' }}</span></div>
            <div class="tool-group">
              <button type="button" class="tool-letter" :class="{ active: styleOfSelected().bold }" title="加粗" :disabled="!isAdminDesign" @click="toggleBold"><b>B</b></button>
              <button type="button" class="tool-letter italic" :class="{ active: styleOfSelected().italic }" title="斜体" :disabled="!isAdminDesign" @click="toggleItalic"><i>I</i></button>
              <span class="tool-sep"></span>
              <button type="button" class="tool-text" :class="{ active: styleOfSelected().align === 'left' || !styleOfSelected().align }" title="左对齐" :disabled="!isAdminDesign" @click="applyStyle({ align: 'left' })">左</button>
              <button type="button" class="tool-text" :class="{ active: styleOfSelected().align === 'center' }" title="居中" :disabled="!isAdminDesign" @click="applyStyle({ align: 'center' })">中</button>
              <button type="button" class="tool-text" :class="{ active: styleOfSelected().align === 'right' }" title="右对齐" :disabled="!isAdminDesign" @click="applyStyle({ align: 'right' })">右</button>
              <span class="tool-sep"></span>
              <label class="color-tool font-color" title="字体颜色">
                <span class="color-tool-glyph" :style="{ color: styleOfSelected().color || '#2d435f' }">A</span>
                <span class="color-tool-line" :style="{ backgroundColor: styleOfSelected().color || '#2d435f' }"></span>
                <input type="color" :value="styleOfSelected().color || '#2d435f'" :disabled="!isAdminDesign" aria-label="字体颜色" @input="onFontColor" />
              </label>
              <button type="button" class="tool-action" :class="{ active: !!formatPainter }" :disabled="!isAdminDesign" :title="formatPainter ? '点击目标单元格应用格式；再次点击取消' : '复制当前单元格样式，点击目标单元格套用'" @click="toggleFormatPainter"><el-icon><Brush /></el-icon>{{ formatPainter ? '刷格式中' : '格式刷' }}</button>
              <span class="tool-sep"></span>
              <span class="palette-label">填充</span>
              <button v-for="color in bgPalette" :key="color.label" type="button" class="color-dot" :class="{ active: (styleOfSelected().bg || '') === color.value, 'no-fill': !color.value }" :style="{ backgroundColor: color.value || '#fff' }" :title="color.label" :disabled="!isAdminDesign" @click="applyStyle({ bg: color.value || null })"></button>
              <span class="tool-sep"></span>
              <el-popover v-model:visible="borderMenuOpen" trigger="click" placement="bottom-start" :width="292" :disabled="!isAdminDesign">
                <template #reference>
                  <button type="button" class="tool-action" :disabled="!isAdminDesign" title="单元格边框"><span class="border-icon">▦</span>边框</button>
                </template>
                <div class="border-menu">
                  <strong>单元格边框</strong>
                  <div class="border-options">
                    <button type="button" @click="applyBorderPreset('all')">全部框线</button>
                    <button type="button" @click="applyBorderPreset('outer')">外侧框线</button>
                    <button type="button" @click="applyBorderPreset('bottom')">下框线</button>
                    <button type="button" @click="applyBorderPreset('top')">上框线</button>
                    <button type="button" @click="applyBorderPreset('left')">左框线</button>
                    <button type="button" @click="applyBorderPreset('right')">右框线</button>
                    <button type="button" @click="applyBorderPreset('none')">无边框</button>
                  </div>
                  <div class="border-settings"><label>线型<select v-model="borderLine"><option v-for="item in borderLineOptions" :key="item.value" :value="item.value">{{ item.label }}</option></select></label><label>颜色<input type="color" :value="borderColor" aria-label="边框颜色" @input="onBorderColor" /></label></div>
                  <p>先拖选或 Shift 点选单元格区域，再选择边框；重复点击可覆盖旧边框。</p>
                </div>
              </el-popover>
              <button type="button" class="tool-action" :class="{ active: isMergedSelection() }" :disabled="!isAdminDesign" @click="mergeSelection"><el-icon><component :is="isMergedSelection() ? RefreshLeft : Grid" /></el-icon>{{ isMergedSelection() ? '取消合并' : '合并单元格' }}</button>
              <button type="button" class="tool-action" :disabled="!isAdminDesign" @click="deleteSelectedContent"><el-icon><Delete /></el-icon>清除内容</button>
            </div>
            <div class="grid-add">
              <el-dropdown trigger="click" :disabled="!isAdminDesign" @command="handleInsertCommand">
                <button type="button" class="tool-action" :disabled="!isAdminDesign" title="在当前选中位置插入，或追加到末尾"><el-icon><Plus /></el-icon>插入行/列</button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="row-above">在选中行上方插入行</el-dropdown-item>
                    <el-dropdown-item command="row-below">在选中行下方插入行</el-dropdown-item>
                    <el-dropdown-item command="col-left" divided>在选中列左侧插入列</el-dropdown-item>
                    <el-dropdown-item command="col-right">在选中列右侧插入列</el-dropdown-item>
                    <el-dropdown-item command="row-end" divided>在表格末尾追加行</el-dropdown-item>
                    <el-dropdown-item command="col-end">在表格末尾追加列</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </div>

          <div class="edit-ribbon" role="toolbar" aria-label="表格编辑">
            <span class="edit-ribbon-label">编辑</span>
              <button type="button" class="tool-action guide-launch" :disabled="!isAdminDesign" title="不知道怎么写公式？打开业务取数向导，从手工表、项目输入或变量中选择数据" @click="openGuidedPicker"><el-icon><Coin /></el-icon>取数向导</button>
              <button type="button" class="tool-action history-btn" :disabled="!isAdminDesign || !canUndo" title="撤销上一步编辑（Ctrl+Z）" @click="undoEdit">↶ 撤销</button>
              <button type="button" class="tool-action history-btn" :disabled="!isAdminDesign || !canRedo" title="重做已撤销的编辑（Ctrl+Y / Ctrl+Shift+Z）" @click="redoEdit">↷ 重做</button>
              <button type="button" class="tool-action" :disabled="!isAdminDesign" title="复制选中区域（Ctrl+C）" @click="copySelection(false)">复制</button>
              <button type="button" class="tool-action" :disabled="!isAdminDesign || !copiedRange" title="粘贴到当前选区左上角（Ctrl+V）；也可粘贴 Excel 多单元格文本" @click="pasteSelection">粘贴</button>
            <button type="button" class="tool-action danger-action" :disabled="!isAdminDesign" title="删除当前选中的整行（可选多行）" @click="deleteSelectedLines('row')">删除行</button>
            <button type="button" class="tool-action danger-action" :disabled="!isAdminDesign" title="删除当前选中的整列（可选多列）" @click="deleteSelectedLines('col')">删除列</button>
            <span class="edit-ribbon-hint">Ctrl+Z 撤销 · Ctrl+Y 重做 · Ctrl+C/V 复制粘贴 · 删除行列前先选中目标</span>
          </div>

          <div class="formula-bar">
            <span class="formula-ref">{{ selectionLabel }}</span>
            <span class="formula-kind" :class="selectedCellKind"><el-icon><component :is="selectedCellKind === 'bound' ? Tickets : selectedCellKind === 'formula' ? Document : EditPen" /></el-icon>{{ selectedCellKind === 'bound' ? '变量引用' : selectedCellKind === 'formula' ? '公式计算' : selectedCellKind === 'input' ? '手填输入' : selectedCellKind === 'textTemplate' ? '动态文字' : '固定内容' }}</span>
            <input v-if="mode === 'design' && (selectedCellKind === 'static' || selectedCellKind === 'formula') && isAdmin" v-model="formulaText" class="formula-input" :placeholder="selectedCellKind === 'formula' ? '例如：=D9-D10 或 =SUM(D8:D11)' : '输入固定文本或常量…'" :aria-label="selectedCellKind === 'formula' ? '公式单元格表达式' : '固定单元格内容'" />
            <div v-else class="formula-readonly">{{ formulaText }}</div>
            <span v-if="mode === 'design' && selectedCellKind === 'bound'" class="formula-hint">绑定单元格的值由变量决定，请在右侧更换变量</span>
          </div>
          </div>

          <TemplateSheet
            ref="sheetRef"
            :spec="activeSpec"
            :mode="mode"
            :selection="selection"
            :busy="busy"
            :preview-result="previewResult"
            :input-items="inputItems"
            :variable-name="variableName"
            @cell-mouse-down="onCellMouseDown"
            @cell-enter="onCellEnter"
            @cell-dblclick="onCellDoubleClick"
            @commit-static="commitInlineEdit"
            @keydown="onSheetKeydown"
          />

          <div class="sheet-foot">
            <div><span class="legend-box fixed"></span>固定单元格：标题、说明、模板常量</div>
            <div><span class="legend-box formula">=</span>公式单元格：用变量、坐标与运算计算，预览/生成时求值</div>
            <div><span class="legend-box input">✎</span>手填输入：按期间人工填写，单独保存</div>
            <div><span class="legend-box text-template">T</span>动态文字：普通文字内嵌公式数值</div>
            <div class="sheet-foot-right">{{ activeSpec.rows }} 行 × {{ activeSpec.cols }} 列 · {{ activeSpec.merges?.length || 0 }} 个合并区域</div>
          </div>
        </section>

        <aside id="inspectorPanel" class="inspector surface-card" :class="{ 'is-collapsed': inspectorCollapsed }">
          <template v-if="!inspectorCollapsed">
            <div class="inspector-tabs">
              <button type="button" :class="{ active: inspectorTab === 'cell' }" @click="inspectorTab = 'cell'"><el-icon><Grid /></el-icon>单元格</button>
              <button type="button" :class="{ active: inspectorTab === 'variables' }" @click="inspectorTab = 'variables'"><el-icon><Tickets /></el-icon>变量 <span>{{ (spec.variables?.length || 0) + publicVars.length }}</span></button>
              <button type="button" class="inspector-toggle-btn" aria-controls="inspectorPanel" :aria-expanded="!inspectorCollapsed" title="收起右侧面板，扩大表格区域" @click="inspectorCollapsed = true"><el-icon><DArrowRight /></el-icon><span>收起</span></button>
            </div>

          <div v-if="inspectorTab === 'cell'" class="inspector-body cell-inspector">
            <div class="inspect-selected-head">
              <div><small>当前选择</small><strong>{{ selectionLabel }}</strong></div>
              <span v-if="mode === 'preview'" class="inspect-mode preview">预览值</span>
              <span v-else class="inspect-mode">设计模式</span>
            </div>

            <template v-if="mode === 'preview'">
              <div class="value-card" :class="{ bound: selectedCellKind === 'bound', formula: selectedCellKind === 'formula', input: selectedCellKind === 'input', 'text-template': selectedCellKind === 'textTemplate' }">
                <small>{{ selectedCellKind === 'bound' ? selectedPreviewValue?.variable?.name : selectedCellKind === 'formula' ? (selectedPreviewValue?.variable?.name || '公式单元格 · 计算结果') : selectedCellKind === 'input' ? '手填单元格 · 按期间录入' : selectedCellKind === 'textTemplate' ? '动态文字 · 渲染结果' : '固定内容' }}</small>
                <strong v-if="selectedCellKind === 'bound' || selectedCellKind === 'formula' || selectedCellKind === 'input' || selectedCellKind === 'textTemplate'" :class="{ 'tt-rendered-sentence': selectedCellKind === 'textTemplate' }">{{ selectedPreviewValue?.text ?? '—' }}</strong>
                <strong v-else class="static-value">{{ selectedCell.value || '（空白）' }}</strong>
                <div v-if="selectedCellKind === 'formula'" class="value-source-line formula-source-line">
                  <span class="tag-pill warning">{{ selectedPreviewValue?.variable ? `${selectedPreviewValue.variable.scopeLabel}${selectedPreviewValue.variable.version ? ' v' + selectedPreviewValue.variable.version : ''} · 变量公式` : '统一公式' }}</span>
                  <code>{{ selectedPreviewValue?.formula || `=${selectedCell.formula || ''}` }}</code>
                </div>
                <div v-if="selectedCellKind === 'input'" class="value-source-line input-source-line">
                  <span class="tag-pill warning">按期间手填</span>
                  <span>{{ previewPeriod || designPeriod }} · 修改后保存并重算</span>
                </div>
                <div v-if="selectedCellKind === 'textTemplate'" class="value-source-line tt-source-line">
                  <span class="tag-pill">文字模板</span>
                  <span>{{ selectedPreviewValue?.parts?.filter((part: any) => part.type === 'value').length || 0 }} 个数值段 · 按当前变量与账簿现场拼接</span>
                </div>
                <div v-if="selectedCellKind === 'bound'" class="value-source-line">
                  <span class="tag-pill" :class="selectedPreviewValue?.variable?.scope === 'public' ? 'primary' : selectedPreviewValue?.variable?.scope === 'local' ? 'success' : selectedPreviewValue?.variable?.scope === 'process' ? 'warning' : 'muted'">{{ selectedPreviewValue?.variable?.scopeLabel || '变量' }}</span>
                  <span v-if="selectedPreviewValue?.variable?.version">v{{ selectedPreviewValue.variable.version }}</span>
                  <code>{{ selectedPreviewValue?.variable?.code }}</code>
                </div>
              </div>
              <template v-if="selectedCellKind === 'bound' && selectedPreviewValue">
                <div class="inspector-block">
                  <h4>取值来源</h4>
                  <div class="kv-list">
                    <div><span>变量名称</span><strong>{{ selectedPreviewValue.variable.name }}</strong></div>
                    <div><span>变量范围</span><strong>{{ selectedPreviewValue.variable.scopeLabel }}</strong></div>
                    <div><span>展示格式</span><strong>{{ formatLabel(selectedPreviewValue.variable.format) }}</strong></div>
                    <div><span>计算公式</span><strong class="expr-text">{{ selectedPreviewValue.variable.expression ? humanizeExpression(selectedPreviewValue.variable.expression) : '直接引用指标' }}</strong></div>
                  </div>
                  <p class="inspect-desc">{{ selectedPreviewValue.variable.description || '暂无说明' }}</p>
                </div>
              </template>
              <template v-else-if="selectedCellKind === 'formula'">
                <div v-if="selectedPreviewValue?.variable" class="inspector-block">
                  <h4>变量来源 <small>零则公式 · 直接读取该变量</small></h4>
                  <div class="kv-list">
                    <div><span>变量名称</span><strong>{{ selectedPreviewValue.variable.name }}</strong></div>
                    <div><span>变量范围</span><strong>{{ selectedPreviewValue.variable.scopeLabel }}</strong></div>
                    <div><span>展示格式</span><strong>{{ formatLabel(selectedPreviewValue.variable.format) }}</strong></div>
                    <div><span>计算公式</span><strong class="expr-text">{{ selectedPreviewValue.variable.expression ? humanizeExpression(selectedPreviewValue.variable.expression) : '直接引用指标' }}</strong></div>
                  </div>
                  <p class="inspect-desc">{{ selectedPreviewValue.variable.description || '暂无说明' }}</p>
                  <div class="formula-help"><p><strong>统一公式</strong>此格保存为公式 <code v-pre>={{变量编码}}</code>，与坐标、四则、SUM、BAL 使用的是同一种公式单元格；也可以和其他变量或坐标一起组合计算。</p></div>
                </div>
                <div v-else class="inspector-block">
                  <h4>公式与引用</h4>
                  <div class="kv-list">
                    <div><span>公式</span><strong class="expr-text">{{ selectedPreviewValue?.formula || `=${selectedCell.formula || ''}` }}</strong></div>
                    <div><span>展示格式</span><strong>{{ formatLabel(selectedCell.format || 'number2') }}</strong></div>
                    <div><span>计算方式</span><strong>按变量、坐标与运算现场求值</strong></div>
                  </div>
                  <p class="inspect-desc">统一公式可引用内置指标、公共变量、表内变量、固定数字格或其他公式格。空白向上传播，SUM 忽略空白，文本变量只能作为纯引用展示，不能直接参与算术运算；循环引用和除零会阻止保存、发布或生成。</p>
                </div>
              </template>
              <template v-else-if="selectedCellKind === 'input'">
                <div class="inspector-block input-editor-block">
                  <h4>修改手填值 <small>按期间单独保存，不写入草稿版本</small></h4>
                  <el-input v-model="selectedInputText" :disabled="!isAdmin || viewingSnapshot" placeholder="请输入数值，例如 123456.78">
                    <template #prefix><span class="input-currency-prefix">¥</span></template>
                  </el-input>
                  <div class="input-editor-actions">
                    <span class="input-editor-period">设计期间 <b>{{ designPeriod }}</b></span>
                    <span v-if="viewingSnapshot" class="input-dirty-flag">历史快照只读；返回设计表样后再修改手填值</span>
                    <span v-else-if="inputDirtyKeys.includes(selectedKey)" class="input-dirty-flag"><i></i>有未保存修改</span>
                    <span v-else class="input-saved-flag"><el-icon><CircleCheck /></el-icon>已保存</span>
                  </div>
                  <el-button type="primary" size="small" :loading="inputSaving" :disabled="!isAdmin || viewingSnapshot || !inputDirtyKeys.includes(selectedKey)" @click="saveInputsAction"><el-icon><Check /></el-icon>保存手填值{{ viewingSnapshot ? '' : mode === 'preview' ? '并重算' : '' }}</el-button>
                  <p v-if="inputError" class="input-error">{{ inputError }}</p>
                  <p class="input-help">手填值单独按「归属期间 + 单元格」保存；保存后绿色公式会读取它。灰色「—」表示该期间尚未填写。</p>
                </div>
              </template>
              <template v-else-if="selectedCellKind === 'textTemplate'">
                <div class="inspector-block tt-render-block">
                  <h4>文字模板与取值 <small>灰色为普通文字，高亮为格式化后的数值</small></h4>
                  <div class="tt-render-flow">
                    <template v-for="(part, index) in selectedPreviewValue?.parts || []" :key="index">
                      <span v-if="part.type === 'text'" class="tt-flow-text">{{ part.text }}</span>
                      <span v-else class="tt-flow-value" :class="{ missing: part.raw === null }">
                        <b>{{ part.text }}</b>
                        <small :title="part.expression"><code>{{ part.expression }}</code> · {{ textFormatLabel(part.format) }}</small>
                      </span>
                    </template>
                  </div>
                  <p class="inspect-desc">文字模板只负责拼接和格式化，不参与数值运算；旧正式结果的文字仍固定在快照里。</p>
                </div>
              </template>
              <div v-else class="inspector-tip"><el-icon><InfoFilled /></el-icon>固定内容不参与数据计算，返回编辑模式即可修改文字或样式。</div>
              <div v-if="previewResult?.warnings?.length" class="warning-box"><el-icon><InfoFilled /></el-icon><div><strong>口径提示</strong><p v-for="(item, i) in previewResult.warnings" :key="i">{{ item }}</p></div></div>
            </template>

            <template v-else>
              <div class="type-picker">
                <button type="button" :class="{ active: selectedCellKind === 'static' }" :disabled="!isAdminDesign" @click="setCellKind('static')">
                  <span class="type-icon static"><el-icon><EditPen /></el-icon></span><div><strong>固定内容</strong><small>标题、说明、常量</small></div>
                </button>
                <button type="button" class="formula-option" :class="{ active: selectedCellKind === 'formula' }" :disabled="!isAdminDesign" @click="setCellKind('formula')">
                  <span class="type-icon formula">=</span><div><strong>公式计算</strong><small>坐标、变量、四则、SUM、BAL</small></div>
                </button>
                <button type="button" class="input-option" :class="{ active: selectedCellKind === 'input' }" :disabled="!isAdminDesign" @click="setCellKind('input')">
                  <span class="type-icon input">✎</span><div><strong>手填输入</strong><small>按期间人工录入</small></div>
                </button>
                <button type="button" class="text-template-option" :class="{ active: selectedCellKind === 'textTemplate' }" :disabled="!isAdminDesign" @click="setCellKind('textTemplate')">
                  <span class="type-icon text-template">T</span><div><strong>动态文字</strong><small>文字中嵌入公式数值</small></div>
                </button>
              </div>

              <template v-if="selectedCellKind === 'static'">
                <div class="inspector-block">
                  <h4>固定内容 <small>可直接输入，不参与取数</small></h4>
                  <el-input v-model="formulaText" type="textarea" :rows="3" :disabled="!isAdminDesign" placeholder="输入标题、说明或固定常量" />
                </div>
                <div v-if="isAdminDesign" class="guided-cell-cta"><div><strong>不会写公式？从这里取数</strong><small>选择手工录入表的行列、本项目输入字段或已有变量，系统自动填写公式并显示当前填报值。</small></div><el-button type="primary" plain size="small" @click="openGuidedPicker"><el-icon><Coin /></el-icon>打开取数向导</el-button></div>
                <div class="inspector-tip"><el-icon><InfoFilled /></el-icon>若选择的是合并区域，内容保存在左上角；多选区域时样式操作会作用于整个所选区域。</div>
              </template>

              <template v-else-if="selectedCellKind === 'formula'">
                <div class="inspector-block formula-editor-block">
                  <h4>统一公式 <small>坐标、变量引用、+ − × ÷、括号、SUM、BAL</small></h4>
                  <el-input v-model="formulaText" type="textarea" :rows="3" :disabled="!isAdminDesign" placeholder="例如：=D9-D10 或 =SUM(D8:D11)" class="cell-formula-input" />
                  <button v-if="isAdminDesign" type="button" class="guided-formula-btn" @click="openGuidedPicker"><el-icon><Coin /></el-icon><span><strong>业务取数向导</strong><small>从手工录入表、项目输入或口径变量中选数据，自动生成公式</small></span><b>打开 →</b></button>
                  <el-select v-if="isAdminDesign" :model-value="''" filterable size="small" placeholder="插入变量引用：内置指标 / 公共变量 / 表内变量" style="width: 100%; margin-top: 8px" class="formula-var-select" @update:model-value="insertFormulaVariable">
                    <el-option-group v-for="group in pickerGroups" :key="group.key" :label="group.title">
                      <el-option v-for="item in group.items" :key="`formula-${group.key}-${item.code}`" :label="`${item.name}（${item.code}）`" :value="item.code" />
                    </el-option-group>
                  </el-select>
                  <div class="formula-help">
                    <p><strong>写法</strong>输入 <code>=D9-D10</code>、<code>=SUM(D8:D11)</code> 或 <code v-pre>={{data_contract_total}}</code>。变量引用就是零则公式，已与公式计算统一为同一种单元格。</p>
                    <p><strong>范围</strong>只引用本表内的数字单元格；文本格不能直接参与运算，空白向上传播，SUM 忽略空白。</p>
                  </div>
                  <div class="formula-format-row">
                    <label>结果展示格式</label>
                    <el-select v-model="formulaFormat" size="small" :disabled="!isAdminDesign" style="width: 160px">
                      <el-option v-for="item in formatOptions" :key="item.value" :label="item.label" :value="item.value" />
                    </el-select>
                  </div>
                </div>
                <div class="inspector-tip"><el-icon><InfoFilled /></el-icon>公式单元格的值不落库；设计态显示公式，预览态显示计算结果。公式只存在表样定义里，不会影响命名变量的口径。</div>
              </template>

              <template v-else-if="selectedCellKind === 'input'">
                <div class="inspector-block input-editor-block">
                  <h4>手填数值 <small>按期间人工填写，独立于草稿保存</small></h4>
                  <el-input v-model="selectedInputText" :disabled="!isAdmin" placeholder="请输入数值，例如 123456.78">
                    <template #prefix><span class="input-currency-prefix">¥</span></template>
                  </el-input>
                  <div class="input-editor-actions">
                    <span class="input-editor-period">期间 <b>{{ designPeriod }}</b></span>
                    <span v-if="inputDirtyKeys.includes(selectedKey)" class="input-dirty-flag"><i></i>有未保存修改</span>
                    <span v-else class="input-saved-flag"><el-icon><CircleCheck /></el-icon>已保存</span>
                  </div>
                  <el-button type="primary" size="small" :loading="inputSaving" :disabled="!isAdmin || !inputDirtyKeys.includes(selectedKey)" @click="saveInputsAction"><el-icon><Check /></el-icon>保存手填值</el-button>
                  <p v-if="inputError" class="input-error">{{ inputError }}</p>
                  <p class="input-help">只接受数字，可带千分位和负号。手填值不进入草稿/发布版本，而是按期间保存；预览、发布试算和正式生成都会读取它。绿色公式可引用本格。</p>
                  <div class="formula-format-row">
                    <label>展示格式</label>
                    <el-select v-model="formulaFormat" size="small" :disabled="!isAdminDesign" style="width: 160px">
                      <el-option v-for="item in formatOptions" :key="item.value" :label="item.label" :value="item.value" />
                    </el-select>
                  </div>
                </div>
              </template>

              <template v-else-if="selectedCellKind === 'textTemplate'">
                <div class="inspector-block text-template-editor">
                  <h4>动态文字 <small>从上到下拼接文字与数值，可在右侧调整顺序</small></h4>
                  <div class="tt-parts">
                    <div v-for="(part, index) in selectedCell.parts || []" :key="index" class="tt-part" :class="[part.type === 'value' ? 'tt-value' : 'tt-text']">
                      <div class="tt-part-head">
                        <span class="tt-badge" :class="{ value: part.type === 'value' }">{{ part.type === 'text' ? '文字' : `数值 ${textValueOrdinal(index)}` }}</span>
                        <span v-if="part.type === 'value'" class="tt-format-label">{{ textFormatLabel(part.format) }}</span>
                        <div class="tt-part-actions">
                          <button type="button" title="上移" :disabled="index === 0 || !isAdminDesign" @click="moveTextPart(index, -1)">↑</button>
                          <button type="button" title="下移" :disabled="index === (selectedCell.parts || []).length - 1 || !isAdminDesign" @click="moveTextPart(index, 1)">↓</button>
                          <button type="button" title="删除此段" class="remove" :disabled="!isAdminDesign" @click="removeTextPart(index)"><el-icon><Close /></el-icon></button>
                        </div>
                      </div>
                      <template v-if="part.type === 'text'">
                        <el-input v-model="part.text" type="textarea" :autosize="{ minRows: 1, maxRows: 5 }" :disabled="!isAdminDesign" placeholder="输入普通文字，例如：项目累计已收取工程款" class="tt-text-input" />
                      </template>
                      <template v-else>
                        <el-input v-model="part.expression" type="textarea" :autosize="{ minRows: 2, maxRows: 5 }" :disabled="!isAdminDesign" :placeholder="'输入数值公式，例如 {{data_target_total}} - {{data_actual_total}}'" class="tt-expression-input" />
                        <div class="tt-value-tools">
                          <el-select :model-value="''" filterable size="small" placeholder="＋ 插入变量" class="tt-var-select" :disabled="!isAdminDesign" @update:model-value="(pickedCode: string) => insertTextTemplateToken(index, pickedCode)">
                            <el-option-group v-for="group in pickerGroups" :key="group.key" :label="group.title">
                              <el-option v-for="item in group.items" :key="`${group.key}-${item.code}`" :label="`${item.name}（${item.code}）`" :value="item.code" />
                            </el-option-group>
                          </el-select>
                          <el-select v-model="part.format" size="small" class="tt-format-select" :disabled="!isAdminDesign">
                            <el-option v-for="item in textValueFormats" :key="item.value" :label="textFormatLabel(item.value)" :value="item.value" />
                          </el-select>
                          <button type="button" class="tt-bal-btn" :disabled="!isAdminDesign" title="打开取数向导，自动生成当前数值段的表达式" @click="openTextValueGuidedPicker(index)"><el-icon><Coin /></el-icon>取数</button>
                        </div>
                        <p class="tt-part-help">插入变量会自动用 <code>+</code> 接到公式末尾，可继续改成减、乘、除或加括号。金额单位换算请写 <code>/ 10000</code>。</p>
                      </template>
                    </div>
                  </div>
                  <div class="tt-add-row">
                    <button type="button" class="tt-add-text" :disabled="!isAdminDesign" @click="addTextPart"><el-icon><Plus /></el-icon>文字段</button>
                    <button type="button" class="tt-add-value" :disabled="!isAdminDesign" @click="addValuePart"><el-icon><Plus /></el-icon>数值段</button>
                  </div>
                  <div class="tt-structure-preview">
                    <small>设计预览 · 保存/预览后显示真实数值</small>
                    <p>
                      <template v-for="(part, index) in selectedCell.parts || []" :key="index">
                        <span v-if="part.type === 'text'" class="tt-design-literal">{{ part.text }}</span>
                        <span v-else class="tt-design-slot">{{ part.expression ? `〔数值${textValueOrdinal(index)} · ${textFormatLabel(part.format)}〕` : `〔待填数值公式${textValueOrdinal(index)}〕` }}</span>
                      </template>
                    </p>
                  </div>
                </div>
                <div class="inspector-tip"><el-icon><InfoFilled /></el-icon>文字里用「数值段」放会变的数字：公共变量、表内变量、内置指标或 BAL 都能用；每个数值段自己选小数/百分比格式。预览和正式结果会显示完整句子，旧快照文字不会改变。</div>
              </template>

              <template v-else-if="selectedCellKind === 'bound'">
                <div v-if="selectedCell.variable && !bindingPickerOpen" class="bound-card">
                  <div class="bound-card-head"><span class="bound-scope" :class="variableCodeMeta(selectedCell.variable)?.scope">{{ variableCodeMeta(selectedCell.variable)?.scopeLabel || '变量' }}</span><code>{{ selectedCell.variable }}</code></div>
                  <strong>{{ variableName(selectedCell.variable) }}</strong>
                  <p>{{ variableCodeMeta(selectedCell.variable)?.description || '尚未选择变量' }}</p>
                  <div v-if="variableCodeMeta(selectedCell.variable)?.expression" class="formula-preview">{{ humanizeExpression(variableCodeMeta(selectedCell.variable)?.expression) }}</div>
                  <div class="bound-card-actions" v-if="isAdminDesign">
                    <el-button size="small" plain @click="bindingPickerOpen = true"><el-icon><RefreshLeft /></el-icon>更换变量</el-button>
                    <el-button size="small" text @click="clearBinding">解除绑定</el-button>
                  </div>
                </div>
                <div v-else-if="selectedCell.variable && bindingPickerOpen && isAdminDesign" class="bound-card compact">
                  <div class="bound-card-head"><span class="bound-scope" :class="variableCodeMeta(selectedCell.variable)?.scope">{{ variableCodeMeta(selectedCell.variable)?.scopeLabel }}</span><code>{{ selectedCell.variable }}</code></div>
                  <strong>{{ variableName(selectedCell.variable) }}</strong>
                  <button type="button" class="link-text" @click="bindingPickerOpen = false">收起选择器</button>
                </div>

                <div v-if="bindingPickerOpen || !selectedCell.variable" class="variable-picker">
                  <div class="picker-title"><span>{{ selectedCell.variable ? '更换绑定变量' : '选择一个变量' }}</span><small>绑定后单元格只读取值</small></div>
                  <el-input v-model="pickerSearch" size="small" clearable placeholder="搜索变量名称或编码" :prefix-icon="Grid" />
                  <div class="picker-scroll">
                    <div v-for="group in pickerGroups" :key="group.key" class="picker-group">
                      <div class="picker-group-title"><span class="scope-dot" :class="group.tone"></span>{{ group.title }}<small>{{ group.items.length }}</small></div>
                      <button v-for="item in group.items" :key="item.code" type="button" class="picker-item" :class="{ selected: selectedCell.variable === item.code }" :disabled="!isAdminDesign" @click="bindVariable(item.code)">
                        <div><strong>{{ item.name }}</strong><small>{{ item.description }}</small><code>{{ item.code }}</code></div>
                        <span class="picker-format">{{ formatLabel(item.format) }}</span>
                        <el-icon v-if="selectedCell.variable === item.code" class="picked"><Check /></el-icon>
                      </button>
                    </div>
                    <div v-if="!pickerGroups.length" class="picker-empty">没有匹配「{{ pickerSearch }}」的变量</div>
                  </div>
                  <button v-if="isAdminDesign" type="button" class="picker-new" @click="inspectorTab = 'variables'; openNewLocal()"><el-icon><Plus /></el-icon>没有合适的？新建表内变量</button>
                </div>
                <div v-if="!isAdminDesign" class="inspector-tip"><el-icon><Lock /></el-icon>只读账号只能查看绑定关系，不能更换变量。</div>
              </template>
            </template>
          </div>

          <div v-else class="inspector-body variable-inspector">
            <div class="vars-section-head">
              <div><span class="scope-dot teal"></span><strong>表内变量</strong><small>只属于当前表样</small></div>
              <button v-if="isAdminDesign" type="button" class="add-var-btn" @click="openNewLocal"><el-icon><Plus /></el-icon>新建</button>
            </div>
            <div v-if="!(spec.variables || []).length" class="vars-empty">还没有表内变量。点击「新建」，用数据指标、加工结果或公共变量组合出 A。</div>
            <div v-for="item in spec.variables" :key="item.code" class="var-card local">
              <div class="var-card-head">
                <div><strong>{{ item.name }}</strong><span class="var-version local">表内</span></div>
                <div v-if="variableValue(item.code)" class="var-computed">{{ variableValue(item.code).formatted }}</div>
              </div>
              <code class="var-code">{{ item.code }}</code>
              <div class="var-expr">{{ humanizeExpression(item.expression) }}</div>
              <p v-if="item.description">{{ item.description }}</p>
              <div class="var-card-foot">
                <span>{{ formatLabel(item.format) }}</span>
                <div v-if="isAdminDesign">
                  <button type="button" @click="openEditLocal(item)"><el-icon><EditPen /></el-icon>编辑</button>
                  <button type="button" class="promote" @click="openPromoteLocal(item)">提升为公共</button>
                  <button type="button" class="danger" @click="deleteLocalVariable(item)"><el-icon><Delete /></el-icon></button>
                </div>
              </div>
            </div>

            <div class="vars-section-head public-head">
              <div><span class="scope-dot blue"></span><strong>公共变量</strong><small>跨表复用 · 按版本发布</small></div>
              <button v-if="isAdminDesign" type="button" class="add-var-btn" @click="openNewPublic()"><el-icon><Plus /></el-icon>新建</button>
            </div>
            <div class="public-explain"><el-icon><Collection /></el-icon><span>被多张表使用的口径放这里。编辑会生成新版本；已发布表样仍固定使用它发布时的版本，重新发布后才会升级。</span></div>
            <div v-for="item in publicVars" :key="item.code" class="var-card public">
              <div class="var-card-head">
                <div><strong>{{ item.name }}</strong><span class="var-version">v{{ item.version }}</span></div>
                <div v-if="variableValue(item.code)" class="var-computed">{{ variableValue(item.code).formatted }}</div>
              </div>
              <code class="var-code">{{ item.code }}</code>
              <div class="var-expr">{{ humanizeExpression(item.expression) }}</div>
              <p v-if="item.description">{{ item.description }}</p>
              <div class="var-card-foot">
                <span>{{ formatLabel(item.format) }}</span>
                <div v-if="isAdminDesign"><button type="button" @click="openEditPublic(item)"><el-icon><EditPen /></el-icon>编辑为新版本</button></div>
              </div>
            </div>
            <div class="vars-foot-note"><el-icon><Lock /></el-icon>公共变量不能引用当前表的表内变量；公共变量的计算按表样选择的归属期间进行。</div>
          </div>
          </template>
          <button v-else type="button" class="inspector-expand-btn" aria-controls="inspectorPanel" :aria-expanded="!inspectorCollapsed" title="展开右侧单元格 / 变量面板" @click="inspectorCollapsed = false"><el-icon><DArrowLeft /></el-icon><span>展开面板</span></button>
        </aside>
      </div>
    </template>

    <el-dialog v-model="templateInfoDialog.visible" title="编辑表样名称与描述" width="560px" :close-on-click-modal="false" append-to-body>
      <div class="template-info-form">
        <div class="template-info-code"><span>表样编码</span><code>{{ detail.template.code }}</code><em>编码用于链接与导出，保持不变</em></div>
        <label class="template-info-field"><span>表样名称 <b>*</b></span><el-input v-model="templateInfoDialog.name" maxlength="160" show-word-limit placeholder="请输入表样名称" /></label>
        <label class="template-info-field"><span>表样描述</span><el-input v-model="templateInfoDialog.description" type="textarea" :rows="4" maxlength="500" show-word-limit placeholder="请输入表样的用途、口径范围等描述" /></label>
        <div v-if="templateInfoDialog.error" class="var-dialog-error"><el-icon><WarningFilled /></el-icon><span>{{ templateInfoDialog.error }}</span></div>
        <p class="template-info-tip">名称与描述保存后立即更新到表样工作台及当前页面，不改变表样编码、草稿内容和已发布版本。</p>
      </div>
      <template #footer>
        <el-button :disabled="templateInfoDialog.saving" @click="templateInfoDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="templateInfoDialog.saving" @click="saveTemplateInfo">保存名称与描述</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="varDialog.visible" :title="variableDialogTitle" width="720px" :close-on-click-modal="false" class="variable-dialog" append-to-body>
      <div class="var-dialog-lead">
        <template v-if="varDialog.kind === 'local-create'">表内变量只在当前表样内使用，可在公式单元格或其他表内变量中用 <code v-pre>{{变量编码}}</code> 引用。</template>
        <template v-else-if="varDialog.kind === 'local-edit'">修改表内变量定义会随当前草稿一起保存，保存草稿或预览后生效。</template>
        <template v-else-if="varDialog.kind === 'public-create' && varDialog.promotionSource">把当前表内变量提升为可跨表复用的公共变量；创建成功后会自动更新本表内对它的单元格绑定与公式引用。</template>
        <template v-else-if="varDialog.kind === 'public-create'">公共变量可被多个表样引用。它只能依赖数据层指标、加工层结果、其他公共变量或受控的 <code>BAL(...)</code> 科目余额引用。</template>
        <template v-else>保存后会生成新的公共变量版本。已发布表样仍固定旧版本；当前草稿的预览使用最新版本。</template>
      </div>
      <div class="var-form-grid">
        <div class="var-field"><label>变量名称 <b>*</b></label><el-input v-model="varForm.name" maxlength="80" placeholder="例如：项目上报覆盖率" /></div>
        <div class="var-field"><label>变量编码 <b>*</b></label><el-input v-model="varForm.code" :disabled="isEditingVariable" :class="{ mono: isEditingVariable }" maxlength="64" placeholder="pub_ 开头" /></div>
        <div class="var-field"><label>展示格式</label><el-select v-model="varForm.format" style="width: 100%"><el-option v-for="item in formatOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></div>
        <div class="var-field span-2"><label>口径说明</label><el-input v-model="varForm.description" maxlength="300" placeholder="说明这个变量代表什么、为什么这样算（选填）" /></div>
      </div>
      <div class="expr-field">
        <div class="expr-label"><label>计算表达式 <b>*</b></label><small>点击下方标签插入引用；支持 + − × ÷、括号与 safe_divide / abs / min / max</small></div>
        <el-input ref="expressionInput" v-model="varForm.expression" type="textarea" :rows="3" maxlength="1200" placeholder="例如：{{data_actual_total}} - {{data_target_total}}" class="expr-input" />
        <div class="token-note"><el-icon><InfoFilled /></el-icon>百分比变量保存的是比例值（92.79% = 0.9279）；公式中直接引用即可。除零会报错，可使用 safe_divide(分子, 分母) 在分母为 0 时返回空值。</div>
      </div>
      <div class="ledger-insert-row">
        <button v-if="!isPublicDialog" type="button" class="ledger-insert-btn guide-insert-btn" @click="openVariableGuidedPicker"><el-icon><Coin /></el-icon>取数向导</button>
        <button v-else type="button" class="ledger-insert-btn" @click="openLedgerPicker('variable')"><el-icon><Coin /></el-icon>插入科目余额引用 <code>BAL(...)</code></button>
        <small v-if="!isPublicDialog">从财务账簿、数据集、手工录入表、项目输入或已有口径变量中取数，向导按当前设置生成表达式并写入上方输入框。</small>
        <small v-else>从 Entries 账簿选择科目和余额/发生指标；核算主体固定为 M 项目，默认换算为万元，返回「元」时可取消勾选。</small>
      </div>
      <div class="token-library">
        <div v-for="group in variableDialogGroups" :key="group.key" class="token-group">
          <span class="token-group-title">{{ group.title }}</span>
          <div class="token-list">
            <button v-for="item in group.items" :key="item.code" type="button" :title="`${item.code} · ${item.description || item.name}`" @click="insertToken(item.code)"><span class="token-plus">+</span>{{ item.name }}<code>{{ item.code }}</code></button>
          </div>
        </div>
      </div>
      <div v-if="varError" class="var-dialog-error"><el-icon><WarningFilled /></el-icon><span>{{ varError }}</span></div>
      <template #footer>
        <el-button @click="varDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="varSaving" @click="saveVariableDialog">{{ isPublicDialog ? (varDialog.kind === 'public-edit' ? '保存为新版本' : '保存公共变量') : '确定' }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="ledgerDialog.visible" title="插入科目余额引用 · BAL" width="700px" :close-on-click-modal="false" append-to-body class="ledger-dialog">
      <div class="ledger-dialog-lead">
        <span><el-icon><Coin /></el-icon></span>
        <p>只读引用 <strong>Entries</strong> 凭证账簿，现场计算并返回数值；默认按当前表样设计期间 <b>{{ periodText(designPeriod) }}</b>，固定使用 <strong>示范账套</strong>。BAL 金额单位为<strong>元</strong>，勾选换算后自动生成 <code>/ 10000</code> 的万元表达式。</p>
      </div>
      <div class="ledger-form-grid">
        <div class="ledger-field">
          <label>核算项目</label>
          <div class="ledger-fixed-book">示范账套</div>
          <small>系统仅保留 示范账套；BAL 第一个参数自动写为 "M"，无需选择账套。</small>
        </div>
        <div class="ledger-field">
          <label>余额 / 发生指标</label>
          <el-select v-model="ledgerForm.metric" style="width: 100%" filterable>
            <el-option v-for="metric in ledgerMetrics" :key="metric.code" :label="`${metric.label}（${metric.code}）`" :value="metric.code" />
          </el-select>
          <small>YTD 为本自然年 1 月至截止月；END 为截至期末；BEGIN 为所选期间月初。</small>
        </div>
      </div>

      <div class="ledger-field ledger-account-field">
        <label>选择科目 <b>默认包含下级科目</b></label>
        <el-input v-model="ledgerAccountSearch" clearable placeholder="输入科目代码或名称搜索，如 1002 / 银行存款 / 应收账款" :prefix-icon="Grid" />
        <div class="ledger-account-results" v-loading="ledgerAccountsLoading">
          <button v-for="item in ledgerAccounts" :key="item.code" type="button" class="ledger-account-option" :class="{ selected: ledgerForm.account === item.code }" @click="selectLedgerAccount(item)">
            <code>{{ item.code }}</code><span>{{ item.name }}</span><em v-if="item.active">有发生</em><el-icon v-if="ledgerForm.account === item.code"><Check /></el-icon>
          </button>
          <div v-if="!ledgerAccounts.length && !ledgerAccountsLoading" class="ledger-account-empty">未找到匹配科目，请换个关键词。</div>
        </div>
        <div v-if="ledgerForm.account" class="ledger-picked"><el-icon><CircleCheck /></el-icon>已选科目：<strong>{{ ledgerForm.accountLabel }}</strong></div>
      </div>

      <div class="ledger-form-grid three">
        <div class="ledger-field">
          <label>起始期间（选填）</label>
          <el-date-picker v-model="ledgerForm.start" type="month" value-format="YYYY-MM" format="YYYY-MM" placeholder="默认模板期间" :disabled="!ledgerStartEnabled" style="width: 100%" />
        </div>
        <div class="ledger-field">
          <label>截止期间（选填）</label>
          <el-date-picker v-model="ledgerForm.end" type="month" value-format="YYYY-MM" format="YYYY-MM" placeholder="默认模板期间" :disabled="!ledgerEndEnabled" style="width: 100%" />
        </div>
        <div class="ledger-field">
          <label>币别（选填）</label>
          <el-input v-model="ledgerForm.currency" clearable placeholder="默认全部；如 俄罗斯卢布" />
        </div>
      </div>

      <div class="ledger-check-row">
        <el-checkbox v-model="ledgerForm.exact">仅取本级科目，不含下级</el-checkbox>
        <el-checkbox v-model="ledgerForm.divideWan">结果除以 10000（换算为万元）</el-checkbox>
      </div>

      <div class="ledger-aux-block">
        <div class="ledger-aux-head"><span>辅助核算筛选（选填）</span><button type="button" @click="addLedgerAux"><el-icon><Plus /></el-icon>添加筛选</button></div>
        <div v-for="(row, index) in ledgerAux" :key="index" class="ledger-aux-row">
          <el-select v-model="row.dim" style="width: 150px">
            <el-option v-for="dim in ledgerAuxDims" :key="dim.key" :label="`${dim.label}（${dim.key}）`" :value="dim.key" />
          </el-select>
          <el-input v-model="row.value" placeholder="代码优先；无代码时填名称" />
          <button type="button" aria-label="移除辅助筛选" @click="removeLedgerAux(index)"><el-icon><Close /></el-icon></button>
        </div>
        <small v-if="!ledgerAux.length">不筛选表示该维度全部汇总；指定后只取辅助维度值与筛选匹配的凭证。</small>
      </div>

      <div class="ledger-preview-block">
        <small>将插入的表达式</small>
        <code>{{ generatedLedgerExpression || '请先选择科目' }}</code>
        <p>返回数值可继续参与四则运算、公共指标或表内变量计算；公式只读，不会写入 Entries。</p>
      </div>
      <div v-if="ledgerError" class="var-dialog-error"><el-icon><WarningFilled /></el-icon><span>{{ ledgerError }}</span></div>
      <template #footer>
        <el-button @click="ledgerDialog.visible = false">取消</el-button>
        <el-button type="primary" :disabled="!generatedLedgerExpression" @click="insertLedgerReference"><el-icon><Check /></el-icon>插入表达式</el-button>
      </template>
    </el-dialog>
    <GuidedDataPicker v-model="guidedPickerOpen" mode="fixed" :workspace-id="detail?.workspaceId || detail?.template?.workspaceId || Number(route.params.workspaceId) || null" :period="designPeriod" :existing-formula="guidedExistingFormula" :variables="guidedVariables" @insert="applyGuidedPick" />
    <GuidedDataPicker v-model="variableGuidedPickerOpen" mode="fixed" target-context="variable" :workspace-id="detail?.workspaceId || detail?.template?.workspaceId || Number(route.params.workspaceId) || null" :period="designPeriod" :existing-formula="variableGuidedExistingFormula" :variables="variableGuidedVariables" @insert="applyVariableGuidedPick" />
    <GuidedDataPicker v-model="textValueGuidedPickerOpen" mode="fixed" target-context="text" :workspace-id="detail?.workspaceId || detail?.template?.workspaceId || Number(route.params.workspaceId) || null" :period="designPeriod" :existing-formula="textValueGuidedExistingFormula" :variables="guidedVariables" @insert="applyTextValueGuidedPick" />
  </div>
</template>

<style scoped src="../styles/template-editor.css"></style>
<style scoped>
.tmpl-title-row{display:flex;align-items:center;flex-wrap:wrap;gap:9px}
.title-edit-btn{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;color:#2564b8;font-size:11px;font-weight:600;background:#f0f7ff;border:1px solid #bcd6f4;border-radius:6px;cursor:pointer}
.title-edit-btn:hover:not(:disabled){color:#165ac1;background:#e3f1ff;border-color:#8eb9ef}
.title-edit-btn:disabled{opacity:.55;cursor:default}
.template-info-form{display:flex;flex-direction:column;gap:15px}
.template-info-code{display:flex;align-items:center;flex-wrap:wrap;gap:6px;color:#7890a9;font-size:11.5px}
.template-info-code code{padding:2px 6px;color:#315e92;font-family:"Cascadia Code",Consolas,monospace;font-size:11px;background:#f1f6fc;border-radius:4px}
.template-info-code em{font-style:normal;color:#96a7b9;font-size:10.5px}
.template-info-field{display:flex;flex-direction:column;gap:6px;color:#3f5a79;font-size:12px;font-weight:600}
.template-info-field b{color:#d0525b;font-weight:500}
.template-info-tip{margin:0;color:#8196ad;font-size:10.5px;line-height:1.65}
.tmpl-preview-stale{display:flex;align-items:center;gap:7px;margin:0 0 10px;padding:8px 12px;border:1px solid #f0cf9a;border-radius:7px;background:#fff8ea;color:#8a5a12;font-size:11.5px;line-height:1.6}
.ledger-fixed-book{display:flex;align-items:center;min-height:32px;padding:0 10px;border:1px solid #cfe1f3;border-radius:7px;background:#f2f8ff;color:#215f9c;font-size:12px;font-weight:650}
</style>
