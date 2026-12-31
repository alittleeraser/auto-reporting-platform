<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Search, Coin, Tickets, DataAnalysis } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { LEDGER_BOOK, buildBalExpression, buildPlExpression, livePreviewExpressions, previewNeedsRawFallback, rawValueOrEmpty } from '../composables/guidedPickerLogic'

const props = withDefaults(defineProps<{
  modelValue: boolean
  mode?: 'fixed' | 'context'
  workspaceId?: number | null
  period?: string
  existingFormula?: string
  variables?: any[]
  datasetCode?: string
  datasetFields?: any[]
  targetContext?: 'cell' | 'variable' | 'text'
}>(), { mode: 'fixed', workspaceId: null, period: '', existingFormula: '', variables: () => [], datasetCode: '', datasetFields: () => [], targetContext: 'cell' })
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; insert: [payload: any] }>()
type Tab = 'database' | 'manual' | 'project' | 'variables' | 'dataset'
type Semantic = 'BAL' | 'PL' | 'FUND' | 'COLLECT'
const tab = ref<Tab>('database'); const loading = ref(false); const error = ref(''); const keyword = ref('')
const manuals = ref<any[]>([]); const projects = ref<any[]>([])
const manualTableCode = ref(''); const manualRowCode = ref(''); const projectTableId = ref<number | null>(null)
const variableScope = ref('all'); const datasetCategory = ref('all')
const selected = ref<any | null>(null); const transform = ref<'none' | 'wan' | 'yuan' | 'abs'>('none'); const combine = ref<'replace' | 'add' | 'subtract' | 'multiply' | 'divide'>('replace')
const conditionEnabled = ref(false); const conditionOp = ref('gt'); const conditionThreshold = ref('0'); const conditionTrueMode = ref<'value' | 'fixed'>('value'); const conditionTrueValue = ref(''); const conditionFalseMode = ref<'fixed'>('fixed'); const conditionFalseValue = ref('0')
const formulaPresets = [{key:'direct',label:'直接取这个值',hint:'取数口径原样使用',transform:'none',combine:'replace'},{key:'wan',label:'取数并换算成万元',hint:'÷10000',transform:'wan',combine:'replace'},{key:'abs',label:'只取绝对值',hint:'ABS(取数)',transform:'abs',combine:'replace'},{key:'add',label:'当前公式 ＋ 新取数',hint:'汇总两项收入等',transform:'none',combine:'add'},{key:'subtract',label:'当前公式 − 新取数',hint:'收入−成本、收入−支出',transform:'none',combine:'subtract'},{key:'multiply',label:'当前公式 × 新取数',hint:'数量×单价、基数×比例',transform:'none',combine:'multiply'},{key:'divide',label:'分式：当前公式 ÷ 新取数',hint:'分子÷分母，形成比率',transform:'none',combine:'divide'}]
function applyPreset(p:any){ transform.value=p.transform as any; combine.value=p.combine as any }
const isFixed = computed(() => props.mode === 'fixed')

// 语义取数：BAL/PL来自凭证数据库模型，FUND/COLLECT来自平台业务语义模型，均生成平台认可的公式。
const semanticMode = ref<Semantic>('BAL'); const ledgerMetrics = ref<any[]>([]); const fundingMetrics = ref<string[]>([])
const dbAccountCode = ref(''); const dbAccountName = ref(''); const dbAccountQuery = ref(''); const dbAccounts = ref<any[]>([]); const dbMetric = ref('END_DEBIT'); const dbCurrency = ref('')
const ledgerAuxDims = ref<any[]>([])
const dbStart = ref(''); const dbEnd = ref(''); const dbExact = ref(false); const dbAux = ref<Array<{ dim: string; value: string }>>([])
const dbStartEnabled = computed(() => /^(PERIOD_|RANGE_|BEGIN_)/.test(dbMetric.value))
const dbEndEnabled = computed(() => !dbMetric.value.startsWith('BEGIN_'))
const dbPlMetric = ref('营业收入'); const dbPlScope = ref('本期'); const dbFundMetric = ref('账面资金余额'); const dbFundScope = ref('本期'); const dbCollectMetric = ref('确认进度含税'); const dbCollectScope = ref('本期')
const semanticModes: Array<{value:Semantic,label:string,source:string}> = [
  { value: 'BAL', label: '科目余额 BAL', source: '凭证数据库' }, { value: 'PL', label: '损益 PL', source: '凭证数据库' },
  { value: 'FUND', label: '资金指标 FUND', source: '资金语义模型' }, { value: 'COLLECT', label: '业主收款 COLLECT', source: '收款语义模型' },
]
const plMetrics = ['营业收入','主营业务收入','其他业务收入','营业外收入','主营业务成本','研发费用','财务费用','管理费用','税金及附加','信用减值损失','资产减值损失','所得税费用','资产处置损益','利润总额']
const plMetricHints: Record<string, string> = { '营业收入': '6001 + 6051', '主营业务收入': '6001', '其他业务收入': '6051', '营业外收入': '6301', '主营业务成本': '6401', '研发费用': '6606', '财务费用': '6603', '管理费用': '6602', '税金及附加': '6403', '信用减值损失': '6702', '资产减值损失': '6701', '所得税费用': '6801', '资产处置损益': '6115', '利润总额': '收入合计 − 费用合计' }
const plScopes = ['本期','本年累计','上年同期','项目开累'];
const plScopeHints: Record<string, string> = { '本期': '当前报告月份', '本年累计': '本自然年 1 月至报告月末', '上年同期': '上一年同月份或同期间', '项目开累': '项目开始至报告月末' }; const collectMetrics = ['确认进度含税','确认进度不含税','增值税额','履约保证金','预付款抵扣','确认含税人民币','确认不含税人民币','发票张数','履约保证金人民币','实收进度款不含税','实收增值税','实收金额含税','实收含税人民币','实收不含税人民币','预付款收款人民币','进度款收款人民币','预付款抵扣人民币','汇兑损益含税']
const currencyOptions = [{value:'',label:'按平台默认币种口径'},{value:'人民币元',label:'人民币元'},{value:'俄罗斯卢布',label:'俄罗斯卢布'},{value:'美元',label:'美元'},{value:'欧元',label:'欧元'}]
const OPS_MAP: Record<string,string> = { eq:'等于 =', ne:'不等于 ≠', gt:'大于 >', gte:'大于等于 ≥', lt:'小于 <', lte:'小于等于 ≤', contains:'包含文字（仅文本字段）' }

const tabs = computed(() => isFixed.value ? [
  { value: 'database' as Tab, label: '财务语义取数', hint: '数据库账表 BAL/PL、资金/收款模型', count: 4 },
  { value: 'manual' as Tab, label: '全局手工录入表', hint: '跨项目共享的填报数据', count: manualOptions.value.length },
  { value: 'project' as Tab, label: '项目手工输入表', hint: '仅当前项目工作区的局部录入', count: projectOptions.value.length },
  { value: 'dataset' as Tab, label: '数据集汇总查询', hint: '受控汇总、期间与条件，无需写SQL', count: availableDatasets.value.length },
  { value: 'variables' as Tab, label: '口径变量与指标', hint: '全局/项目/表内变量与系统内置指标', count: variableOptions.value.length },
] : [
  { value: 'dataset' as Tab, label: '当前数据集字段', hint: '逐行读取的事实字段，可按类别筛选', count: datasetOptions.value.length },
  { value: 'variables' as Tab, label: '表内已定义计算列', hint: '引用本表前面已配置的数值计算列', count: variableOptions.value.length },
])
const numericFormat = (value: any) => value === 'integer' || value === 'percent' || value === 'number2' || /^number\d+$/.test(String(value || ''))
const formatLabel = (fmt: string) => ({ wan: '万元', percent: '百分比', integer: '整数', number2: '数值（两位小数）', date: '日期', text: '文本' } as Record<string,string>)[fmt] || fmt
const manualOptions = computed(() => manuals.value.flatMap((t: any) => (t.rows || []).flatMap((row: any) => (t.columns || []).map((col: any) => ({
  key: `manual:${t.template.code}:${row.code}:${col.code}`, group: 'manual', title: `${row.label} · ${col.label}`, subtitle: `${t.template.name}（${t.template.code}） · 行 ${row.code} · 列 ${col.code}`,
  description: t.template.description || '', format: col.format || 'number2', raw: rawValueOrEmpty((row.values || {})[col.code]), expression: `MANUAL(${JSON.stringify(t.template.code)}, ${JSON.stringify(row.code)}, ${JSON.stringify(col.code)})`,
})))))
const projectOptions = computed(() => projects.value.flatMap((t: any) => (t.fields || []).filter((f: any) => numericFormat(f.format)).map((f: any) => ({
  key: `project:${t.id}:${f.code}`, group: 'project', title: f.name, subtitle: `${t.name}（${t.code}） · 字段 ${f.code}${f.unit ? ' · ' + f.unit : ''}`, description: t.description || '', format: f.format || 'number2', raw: rawValueOrEmpty(f.value),
  expression: `INPUT(${JSON.stringify(t.code)}, ${JSON.stringify(f.code)})`, autoNote: t.inheritedFromPeriod ? `本期未保存，自动沿用 ${t.inheritedFromPeriod} 的值` : '',
}))))
const variableOptions = computed(() => (props.variables || []).map((v: any) => ({
  key: `var:${v.scope || 'var'}:${v.code}`, group: 'variables', title: v.name || v.code, subtitle: `${v.scopeLabel || '变量'} · ${v.code}${v.version ? ' · v' + v.version : ''}${v.format ? ' · ' + formatLabel(v.format) : ''}`, description: v.description || '', format: v.format || 'number2', raw: '',
  expression: isFixed.value ? `{{${v.code}}}` : `[${v.code}]`, autoNote: v.expression && !isFixed.value ? `计算口径：${v.expression}` : '',
})))
const variableScopes = computed(() => {
  const scopes = variableOptions.value.map((v:any) => String(v.key.split(':')[1] || ''))
  return [{key:'all',label:'全部层级',count:scopes.length},{key:'global',label:'全局公共变量',count:scopes.filter((x:string)=>x==='global'||x==='public').length},{key:'project',label:'项目变量',count:scopes.filter((x:string)=>x==='project').length},{key:'local',label:'表内变量',count:scopes.filter((x:string)=>x==='local').length},{key:'builtin',label:'系统内置指标',count:scopes.filter((x:string)=>x==='builtin').length}].filter((x:any)=>x.count>0 || x.key==='all' || isFixed.value)
})
const datasetOptions = computed(() => (props.datasetFields || []).filter((f: any) => numericFormat(f.format)).map((f: any) => {
  const fmt = String(f.format || 'number2')
  const category = fmt === 'percent' ? 'percent' : fmt === 'integer' ? 'integer' : 'number'
  // 打开向导不再全量拉取 Dataset 行集；字段元数据足够生成逐行取值公式，实际结果由整表预览核对。
  return { key: `dataset:${f.code}`, group: 'dataset', category, title: f.label || f.code, subtitle: `${props.datasetCode} · 字段 ${f.code} · ${formatLabel(f.format)}`, description: '逐行取值，写入后在整表预览中核对当期结果。', format: fmt, raw: '', expression: `[${f.code}]`, autoNote: '运行时逐行取值，不需要把当前值写死到公式。' }
}))
const datasetCategories = computed(() => {
  const list = datasetOptions.value.map((x:any) => x.category)
  return [{key:'all',label:'全部数值字段',count:list.length},{key:'number',label:'金额 / 数量',count:list.filter((x:string)=>x==='number').length},{key:'percent',label:'比例 / 税率',count:list.filter((x:string)=>x==='percent').length},{key:'integer',label:'整数 / 序号',count:list.filter((x:string)=>x==='integer').length}]
})

// 固定表样：具名数据集汇总查询（无SQL），定义保存在当前表样 datasetQueries，运行时固定数据集版本。
const availableDatasets = ref<any[]>([]); const dqDetail = ref<any>(null); const dqDatasetCode = ref(''); const dqName = ref(''); const dqMetric = ref(''); const dqAggregation = ref('sum'); const dqPeriodMode = ref('currentPeriod'); const dqDateField = ref(''); const dqFilters = ref<Array<{field:string,op:string,value:string}>>([])
const dqFields = computed<any[]>(() => dqDetail.value?.fields || [])
const dqNumericFields = computed<any[]>(() => dqFields.value.filter((f:any) => numericFormat(f.format)))
const dqDateFields = computed<any[]>(() => dqFields.value.filter((f:any) => f.format === 'date'))
const dqAggOptions = [{value:'sum',label:'求和 SUM · 把符合条件的数值相加'},{value:'avg',label:'平均 AVG · 平均值（没有数据时为空）'},{value:'min',label:'最小 MIN'},{value:'max',label:'最大 MAX'},{value:'count',label:'非空计数 COUNT · 数值非空的记录条数'}]
const dqPeriodOptions = [{value:'currentPeriod',label:'本期 · 报告期间所在月'},{value:'yearToDate',label:'本年累计 · 1月至报告月末'},{value:'upToPeriod',label:'截止本期末 · 报告月末及以前全部'},{value:'all',label:'全部数据 · 不按日期筛选'}]
const dqOpOptions = Object.entries(OPS_MAP).map(([value,label])=>({value,label}))
const dqDefinition = computed<any | null>(() => {
  if (!dqDatasetCode.value || !dqMetric.value || !dqName.value.trim()) return null
  if (dqPeriodMode.value !== 'all' && !dqDateField.value) return null
  if (dqFilters.value.some((f:any) => !f.field || !f.op || !String(f.value).trim())) return null
  return { code:'dq_live_preview', name:dqName.value.trim(), description:`向导生成：${dqDetail.value?.name || dqDatasetCode.value} · ${dqAggregation.value}(${dqMetric.value}) · ${dqPeriodMode.value}`, dataset:dqDatasetCode.value, datasetVersion:dqDetail.value?.currentVersion, metric:dqMetric.value, aggregation:dqAggregation.value, dateField:dqDateField.value || '', periodMode:dqPeriodMode.value, filters:dqFilters.value.map((f:any)=>({...f,value:String(f.value).trim()})) }
})
const dqOption = computed<any | null>(() => dqDefinition.value ? { key:'dataset_query', group:'dataset_query', title:`${dqName.value} · ${dqAggOptions.find((x:any)=>x.value===dqAggregation.value)?.label.split(' · ')[0]}`, subtitle:`数据集 ${dqDatasetCode.value} v${dqDetail.value?.currentVersion} · ${dqMetric.value} · ${dqPeriodOptions.find((x:any)=>x.value===dqPeriodMode.value)?.label.split(' · ')[0]} · ${dqFilters.value.length}个条件`, description:'受控查询由系统按固定数据集版本、期间、聚合和AND条件计算，不接受也不生成SQL。', format:'number2', raw:'', expression:`DATASET("dq_live_preview")`, queryDefinition:dqDefinition.value } : null
)
async function loadDatasetQueryDetail() { if (!dqDatasetCode.value) { dqDetail.value=null; return }; try { dqDetail.value=(await api.dataset(dqDatasetCode.value)).dataset; if (!dqNumericFields.value.some((f:any)=>f.code===dqMetric.value)) dqMetric.value=dqNumericFields.value.find((f:any)=>f.format==='number2')?.code || dqNumericFields.value[0]?.code || ''; if (!dqDateFields.value.some((f:any)=>f.code===dqDateField.value)) dqDateField.value=dqDateFields.value[0]?.code || ''; const fieldLabel=dqDetail.value?.name || dqDatasetCode.value; if (!dqName.value) dqName.value=`${fieldLabel} · 本期汇总`; dqFilters.value=[] } catch { dqDetail.value=null } }
function addDqFilter() { if (dqFilters.value.length<8) dqFilters.value.push({field:dqFields.value[0]?.code || '',op:'eq',value:''}) }
function chooseDatasetQuery() { if (dqOption.value) choose(dqOption.value) }

// 路径选择状态：手工表先定表，再定行，多列时再选列；项目输入先定表再选字段。
const manualTable = computed(() => manuals.value.find((t: any) => t.template.code === manualTableCode.value) || null)
const manualRows = computed(() => (manualTable.value?.rows || []).filter((r: any) => !keyword.value.trim() || `${r.label} ${r.code}`.toLowerCase().includes(keyword.value.trim().toLowerCase())))
const manualColumns = computed<any[]>(() => manualTable.value?.columns || [])
const visibleManualTables = computed(() => manuals.value.filter((t: any) => !keyword.value.trim() || `${t.template.name} ${t.template.code} ${t.template.description || ''}`.toLowerCase().includes(keyword.value.trim().toLowerCase())))
const visibleProjects = computed(() => projects.value.filter((t: any) => !keyword.value.trim() || `${t.name} ${t.code} ${t.description || ''}`.toLowerCase().includes(keyword.value.trim().toLowerCase())))
const activeProject = computed(() => projects.value.find((t: any) => Number(t.id) === Number(projectTableId.value)) || null)
const visibleVariableRows = computed(() => { const q = keyword.value.trim().toLowerCase(); return variableOptions.value.filter((o: any) => { const sc = String(o.key.split(':')[1] || ''); const scopeOk = !isFixed.value || variableScope.value === 'all' || sc === variableScope.value || (variableScope.value === 'global' && sc === 'public'); return scopeOk && (!q || `${o.title} ${o.subtitle} ${o.description} ${o.expression}`.toLowerCase().includes(q)) }) })
const visibleDatasetRows = computed(() => { const q = keyword.value.trim().toLowerCase(); return datasetOptions.value.filter((o: any) => (datasetCategory.value === 'all' || o.category === datasetCategory.value) && (!q || `${o.title} ${o.subtitle} ${o.description} ${o.expression}`.toLowerCase().includes(q))) })
const visibleOptions = computed(() => {
  if (tab.value === 'manual') return manualOptions.value.filter((o:any) => o.key.startsWith(`manual:${manualTableCode.value}:${manualRowCode.value}:`))
  if (tab.value === 'project') { const q = keyword.value.trim().toLowerCase(); return projectOptions.value.filter((o:any) => o.key.startsWith(`project:${projectTableId.value}:`) && (!q || `${o.title} ${o.subtitle} ${o.description}`.toLowerCase().includes(q))) }
  if (tab.value === 'variables') return visibleVariableRows.value
  if (tab.value === 'dataset') return visibleDatasetRows.value
  return []
})
const browseStage = computed(() => {
  if (tab.value === 'database') return 'database'
  if (isFixed.value && tab.value === 'dataset') return 'datasetQuery'
  if (tab.value === 'manual') return !manualTableCode.value ? 'manualTables' : !manualRowCode.value ? 'manualRows' : 'options'
  if (tab.value === 'project') return !projectTableId.value ? 'projectTables' : 'options'
  return 'options'
})
function resetBrowse() { keyword.value=''; manualTableCode.value=''; manualRowCode.value=''; projectTableId.value=null; selected.value=null; variableScope.value='all'; datasetCategory.value='all' }
function setTab(next: Tab) { tab.value = next; resetBrowse() }

async function loadLedgerAccounts() {
  if (!isFixed.value) return
  // 系统只保留 示范账套：科目余额查询固定使用 M，不再读取/切换账套。
  try { dbAccounts.value = (await api.ledgerAccounts(LEDGER_BOOK, dbAccountQuery.value.trim(), 30)).items || [] } catch { dbAccounts.value = [] }
}
let accountTimer: any = null
watch(dbAccountQuery, () => { dbAccountCode.value = ''; dbAccountName.value = ''; if (accountTimer) clearTimeout(accountTimer); accountTimer = setTimeout(loadLedgerAccounts, 180) })
function addDbAux() {
  const used = new Set(dbAux.value.map((row) => row.dim))
  const next = ledgerAuxDims.value.find((dim: any) => !used.has(dim.key))
  if (!next) return
  dbAux.value.push({ dim: next.key, value: '' })
}
function removeDbAux(index: number) { dbAux.value.splice(index, 1) }
function switchSemantic(mode: Semantic) {
  semanticMode.value = mode; dbCurrency.value = ''
  if (mode !== 'BAL') { dbStart.value = ''; dbEnd.value = ''; dbExact.value = false; dbAux.value = [] }
}
const databaseOption = computed<any>(() => {
  if (semanticMode.value === 'BAL') {
    if (!dbAccountCode.value) return null; const metric = ledgerMetrics.value.find((x:any)=>x.code===dbMetric.value); if (!metric) return null
    const aux: Record<string, string> = {}
    for (const row of dbAux.value) { if (row.dim && String(row.value || '').trim()) aux[row.dim] = String(row.value).trim() }
    const expr = buildBalExpression(dbAccountCode.value, dbMetric.value, {
      start: dbStartEnabled.value ? dbStart.value : '',
      end: dbEndEnabled.value ? dbEnd.value : '',
      exact: dbExact.value,
      currency: dbCurrency.value,
      aux,
    })
    const extras = [dbStartEnabled.value && dbStart.value ? `起 ${dbStart.value}` : '', dbEndEnabled.value && dbEnd.value ? `止 ${dbEnd.value}` : '', dbExact.value ? '仅本级' : '', dbCurrency.value || '', Object.keys(aux).length ? `${Object.keys(aux).length} 个辅助条件` : ''].filter(Boolean).join(' · ')
    return { key:'database:bal', group:'database', title:`${dbAccountName.value || dbAccountCode.value} · ${metric.label || metric.code}`, subtitle:`凭证数据库 · 示范账套 · 科目 ${dbAccountCode.value} ${dbAccountName.value} · ${metric.label || metric.code}${extras ? ' · '+extras : ''}`, description:'BAL 从只读凭证库实时取 示范账套科目余额；支持期间范围、仅取本级、币种与辅助核算筛选，结果写入草稿前可实时预览。', format:'number2', raw:'', expression:expr }
  }
  if (semanticMode.value === 'PL') {
    // 新规范 PL：不再写账套参数，固定 示范账套；可选命名参数 currency。
    const expr = buildPlExpression(dbPlMetric.value, dbPlScope.value, dbCurrency.value)
    return { key:'database:pl', group:'database', title:`${dbPlMetric.value} · ${dbPlScope.value}`, subtitle:`凭证数据库 · 损益语义模型 · 示范账套 · ${dbPlScope.value}${dbCurrency.value ? ' · '+dbCurrency.value : ' · 默认本位币合计口径'}`, description:'PL 固定读取 示范账套的损益指标，按期间口径计算；币种决定是否只看某原币。', format:'number2', raw:'', expression:expr }
  }
  if (semanticMode.value === 'FUND') return { key:'database:fund', group:'database', title:`${dbFundMetric.value} · ${dbFundScope.value}`, subtitle:`资金语义模型 · ${dbFundMetric.value} · ${dbFundScope.value}`, description:'FUND 读取平台资金模型的本期或项目开累指标，不是手工表 MANUAL。', format:'number2', raw:'', expression:`FUND(${JSON.stringify(dbFundMetric.value)}, ${JSON.stringify(dbFundScope.value)})` }
  return { key:'database:collect', group:'database', title:`${dbCollectMetric.value} · ${dbCollectScope.value}`, subtitle:`业主收款语义模型 · ${dbCollectMetric.value} · ${dbCollectScope.value}`, description:'COLLECT 从平台收业主款语义模型读取确认、实收等指标。', format:'number2', raw:'', expression:`COLLECT(${JSON.stringify(dbCollectMetric.value)}, ${JSON.stringify(dbCollectScope.value)})` }
})
function chooseSemantic() { if (databaseOption.value) choose(databaseOption.value) }

const existing = computed(() => String(props.existingFormula || '').trim().replace(/^=/, ''))
const pureExisting = computed(() => !existing.value || /^(?:(?:local|pub|data|proc)_[a-z0-9_]+|\{\{[a-z0-9_]+\}\}|\[[a-z0-9_]+\](?:\s*\*\s*1)?)$/.test(existing.value))
function presetTitle(p: any) {
  if (['add', 'subtract', 'multiply', 'divide'].includes(p.combine) && !existing.value) return '当前表达式为空：先选择或输入一个取数或公式，再与当前表达式组合'
  return p.hint
}
const transformed = computed(() => { if (!selected.value) return ''; const base = selected.value.expression; if (transform.value === 'wan') return `(${base}) / 10000`; if (transform.value === 'yuan') return `(${base}) * 10000`; if (transform.value === 'abs') return `ABS(${base})`; return base })
const numericLiteral = (text: string) => /^-?\d+(?:\.\d+)?$/.test(String(text || '').trim())
const conditionError = computed(() => {
  if (!conditionEnabled.value) return ''
  if (!numericLiteral(conditionThreshold.value)) return '条件比较值应为数字，例如 0、100.50。'
  if (conditionTrueMode.value === 'fixed' && !numericLiteral(conditionTrueValue.value)) return '条件成立时使用固定值，请填写数字。'
  if (conditionFalseMode.value === 'fixed' && !numericLiteral(conditionFalseValue.value)) return '条件不成立时使用固定值，请填写数字。'
  return ''
})
const finalRawExpression = computed(() => {
  if (!transformed.value || conditionError.value) return ''
  if (!conditionEnabled.value) return transformed.value
  const base = `(${transformed.value})`
  const cmp = `${base} ${({gt:'>',gte:'>=',lt:'<',lte:'<=',eq:'==',ne:'!='} as Record<string,string>)[conditionOp.value] || '>'} ${String(conditionThreshold.value).trim()}`
  const yes = conditionTrueMode.value === 'value' ? base : String(conditionTrueValue.value).trim()
  const no = String(conditionFalseValue.value || '0').trim()
  return `IF(${cmp}, ${yes}, ${no})`
})
const generated = computed(() => {
  if (!finalRawExpression.value) return ''
  if (!existing.value || combine.value === 'replace') return finalRawExpression.value
  const old = existing.value
  if (combine.value === 'add') return `(${old}) + (${finalRawExpression.value})`
  if (combine.value === 'subtract') return `(${old}) - (${finalRawExpression.value})`
  if (combine.value === 'multiply') return `(${old}) * (${finalRawExpression.value})`
  return isFixed.value ? `(${old}) / (${finalRawExpression.value})` : `DIVIDE(${old}, ${finalRawExpression.value})`
})
const rawDisplay = computed(() => { const v = selected.value?.raw; return v === '' || v === null || v === undefined ? '本期未填写 / 空值' : String(v) })
// 写前实时预览：优先计算“写入后的完整公式”（含与当前公式的组合）；局部依赖不支持时回退为仅新取数原值并明确标注。
const previewing = ref(false); const livePreview = ref<any | null>(null); const liveError = ref(''); const livePreviewScope = ref<'final' | 'raw' | ''>(''); let previewSeq = 0; let previewTimer: any = null
function clearLivePreview() { livePreview.value = null; liveError.value = ''; livePreviewScope.value = '' }
async function refreshLivePreview() {
  if (!isFixed.value || !selected.value || !finalRawExpression.value) { clearLivePreview(); previewing.value=false; return }
  if (selected.value.group==='variables' && String(selected.value.key).includes(':local:')) { clearLivePreview(); liveError.value='表内变量依赖当前表样的其它变量，写入草稿后整表预览会给出结果。'; previewing.value=false; return }
  const seq=++previewSeq; previewing.value=true; clearLivePreview()
  const fmt=['wan','percent','integer','number2'].includes(selected.value.format) ? selected.value.format : 'number2'
  const query=selected.value.group==='dataset_query' ? {...selected.value.queryDefinition,code:'dq_live_preview'} : null
  const raw = finalRawExpression.value
  const final = generated.value || raw
  const candidates = livePreviewExpressions(raw, final)
  try {
    let lastError: any = null
    for (const candidate of candidates) {
      // 只有最终公式含局部依赖（表内变量/坐标）时才允许降级到“仅新取数原值”，其它错误直接展示。
      if (candidate.scope === 'raw' && !previewNeedsRawFallback(final)) continue
      try {
        const r = await api.authoringPreview({ expression: candidate.expression, period: props.period, workspaceId: props.workspaceId, format: fmt, query })
        if (seq !== previewSeq) return
        livePreview.value = r.result
        livePreviewScope.value = candidate.scope
        return
      } catch (e) { lastError = e; if (seq !== previewSeq) return }
    }
    if (seq === previewSeq && lastError) liveError.value = lastError instanceof ApiError ? lastError.message : '实时预览暂不可用'
  } finally { if (seq === previewSeq) previewing.value = false }
}
watch([selected,transform,combine,conditionEnabled,conditionOp,conditionThreshold,conditionTrueMode,conditionTrueValue,conditionFalseMode,conditionFalseValue],()=>{ if (!isFixed.value) return; if (previewTimer) clearTimeout(previewTimer); clearLivePreview(); if (selected.value && !conditionError.value) previewTimer=setTimeout(refreshLivePreview,260) })
function choose(option: any) { selected.value = option; transform.value = 'none'; keyword.value = ''; combine.value = pureExisting.value ? 'replace' : 'add'; conditionEnabled.value = false; conditionThreshold.value = '0'; conditionTrueMode.value = 'value'; conditionTrueValue.value = ''; conditionFalseValue.value = '0' }
function chooseManualTable(t:any) { manualTableCode.value = t.template.code; manualRowCode.value=''; keyword.value='' }
function chooseManualRow(row:any) { manualRowCode.value=row.code; keyword.value=''; const opts=manualOptions.value.filter((o:any)=>o.key.startsWith(`manual:${manualTableCode.value}:${row.code}:`)); if (opts.length===1) choose(opts[0]) }
function rowValueSummary(row:any) { return (manualColumns.value || []).map((c:any) => `${c.label}：${row.values?.[c.code] === '' || row.values?.[c.code] === undefined ? '未填' : row.values?.[c.code]}`).join(' · ') }
function chooseProjectTable(t:any) { projectTableId.value=t.id; keyword.value='' }
function close() { emit('update:modelValue', false) }
function confirm() {
  if (!selected.value || !generated.value) return
  const fmt = isFixed.value ? (['wan','percent','integer','number2','text'].includes(selected.value.format) ? selected.value.format : 'number2') : (selected.value.format || 'number2')
  emit('insert', { expression: generated.value, format: fmt, label: selected.value.title, rawExpression: finalRawExpression.value, sourceExpression: selected.value.expression, sourceGroup: selected.value.group, transform: transform.value, combine: combine.value, existingFormula: existing.value, pureExisting: pureExisting.value, forceHelper: conditionEnabled.value || transform.value === 'abs', queryDefinition: selected.value.queryDefinition || null })
  close()
}
async function load() {
  loading.value = true; error.value = ''; selected.value = null; keyword.value = ''; resetBrowse()
  try {
    if (isFixed.value) {
      tab.value = 'database'
      // 目录级请求先并发；各来源之间互不阻塞。手工表/项目输入表详情随后并发读取，不再逐表串行。
      const workspacePromise = props.workspaceId ? api.workspace(props.workspaceId).catch(() => null) : Promise.resolve(null)
      const [catalogRes, datasetsRes, ledgerCatalogRes, workspaceRes] = await Promise.all([
        api.manualInputCatalog().catch(() => ({ items: [] })),
        api.datasets().catch(() => ({ items: [] })),
        api.ledgerCatalog().catch(() => null),
        workspacePromise,
      ])
      const catalog = catalogRes?.items || []
      const globalItems = catalog.filter((x: any) => x.scope === 'global')
      const manualPromise = Promise.all(globalItems.map(async (item: any) => {
        try { return { item, detail: await api.manualInputTemplate(item.code, props.period || '') } } catch { return null }
      }))
      const projectPromise = (async () => {
        const tables = workspaceRes?.inputTables || []
        const details = await Promise.all(tables.map(async (item: any) => {
          try { return await api.projectInputTable(item.id, props.period || '') } catch { return null }
        }))
        return details.filter(Boolean)
      })()
      const datasetQueryPromise = (async () => {
        availableDatasets.value = datasetsRes?.items || []
        dqDatasetCode.value = availableDatasets.value[0]?.code || ''; dqName.value = ''; dqMetric.value = ''; dqDateField.value = ''; dqFilters.value = []
        if (dqDatasetCode.value) await loadDatasetQueryDetail()
      })()
      const ledgerPromise = (async () => {
        if (!ledgerCatalogRes) { error.value = '财务语义取数目录暂不可用，其它来源仍可使用。'; return }
        ledgerMetrics.value = ledgerCatalogRes.metrics || []
        ledgerAuxDims.value = ledgerCatalogRes.auxDims || []
        await loadLedgerAccounts()
      })()
      const [manualEntries, local] = await Promise.all([manualPromise, projectPromise, datasetQueryPromise, ledgerPromise])
      const loaded: any[] = []; const funds: string[] = []
      for (const entry of manualEntries) {
        if (!entry) continue
        if (entry.item.builtin) { for (const row of entry.detail.rows || []) funds.push(row.code || row.label) } else loaded.push(entry.detail)
      }
      manuals.value = loaded
      fundingMetrics.value = funds.length ? funds : ['账面期初余额','进度款','预付款','累计收入','可用资金','账面资金余额']
      dbFundMetric.value = fundingMetrics.value.includes('账面资金余额') ? '账面资金余额' : fundingMetrics.value[0]
      projects.value = local as any[]
    } else {
      tab.value = 'dataset'
      // 上下文编辑器已持有 Dataset 字段元数据；不再全量拉取 Dataset 行集，样例值不参与公式生成。
    }
  } catch (e) { error.value = e instanceof ApiError ? e.message : '读取可用数据来源失败' } finally { loading.value = false }
}
watch(() => props.modelValue, (open) => { if (open) load() })
</script>

<template>
  <el-dialog :model-value="modelValue" width="1000px" append-to-body align-center :close-on-click-modal="false" class="guided-pick-dialog" @update:model-value="emit('update:modelValue',$event)">
    <template #header><div class="guide-head"><span class="guide-icon"><el-icon><DataAnalysis /></el-icon></span><div><strong>业务取数向导</strong><p>先选数据来源，再沿路径锁定到表 → 行 → 列 / 指标。系统自动写好公式，普通用户无需记忆内部编码。</p></div></div></template>
    <div v-if="error" class="guide-error">{{ error }}</div>
    <div class="guide-context"><span v-if="isFixed && period">报表期间 <b>{{ period }}</b></span><span v-if="isFixed">不同来源的取数规则不同：数据库语义、手工录入、变量各自使用正确函数，不能随意混写。</span><span v-if="!isFixed">当前上下文：<b>{{ datasetCode }}</b> · 此编辑器只在数据集逐行范围内取数；公共/手工表需要先在数据集或上下文度量中接入。</span></div>
    <div class="guide-tabs" :class="`cols-${tabs.length}`"><button v-for="t in tabs" :key="t.value" type="button" :class="{ active: tab === t.value }" :title="t.hint" @click="setTab(t.value)"><strong>{{ t.label }}</strong><b>{{ t.count }}</b><small>{{ t.hint }}</small></button></div>
    <div v-if="loading" class="guide-loading">正在读取可用数据来源与当前值…</div>
    <template v-else>
      <div v-if="!selected" class="guide-browse">
        <!-- 来源一：财务语义取数，按函数模型分别配置 -->
        <div v-if="browseStage==='database'" class="semantic-box">
          <div class="semantic-modes"><button v-for="m in semanticModes" :key="m.value" type="button" :class="{ active: semanticMode===m.value }" :data-semantic-mode="m.value" @click="switchSemantic(m.value)"><strong>{{ m.label }}</strong><small>{{ m.source }}</small></button></div>
          <div v-if="semanticMode==='BAL'" class="semantic-form">
            <div class="semantic-step"><span>固定</span><label>核算项目<strong class="fixed-ledger">示范账套</strong><small>以下科目余额从只读凭证数据实时取数。</small></label></div>
            <div class="semantic-step"><span>1</span><label>找科目<input v-model="dbAccountQuery" placeholder="输入科目代码或名称：如 1002 / 银行存款"><small>先搜索再选择；当前显示 {{ dbAccounts.length }} 个候选。</small></label></div>
            <div v-if="!dbAccountCode" class="account-candidates"><button v-for="a in dbAccounts" :key="a.code" type="button" @click="dbAccountCode=a.code; dbAccountName=a.name"><code>{{ a.code }}</code><span>{{ a.name }}</span><em v-if="a.active">有发生</em></button><small v-if="!dbAccounts.length">没有匹配科目，请换一个关键词。</small></div>
            <div v-else class="account-chosen"><b>已选科目：{{ dbAccountCode }} {{ dbAccountName }}</b><button type="button" @click="dbAccountCode='';dbAccountName='';dbAccountQuery=''">更换科目</button></div>
            <div class="semantic-step"><span>2</span><label>余额 / 发生指标<select v-model="dbMetric"><option v-for="m in ledgerMetrics" :key="m.code" :value="m.code">{{ m.label || m.code }}（{{ m.code }}）</option></select><small>YTD 为本自然年 1 月至截止月；END 为截至期末；BEGIN 为所选期间月初。</small></label><span>3</span><label>币种（选填）<input v-model.trim="dbCurrency" list="guide-currency-options" placeholder="默认本位币；如 俄罗斯卢布"><small>填写原币名称时只统计该币别；留空为本位币合计。</small></label></div>
            <datalist id="guide-currency-options"><option v-for="c in currencyOptions.filter(x=>x.value)" :key="c.value" :value="c.value"></option></datalist>
            <div class="semantic-step"><span>4</span><label>起始期间（选填）<input v-model="dbStart" type="month" :disabled="!dbStartEnabled"><small>默认按所选指标口径；RANGE / PERIOD / BEGIN 指标可指定起点。</small></label><span>5</span><label>截止期间（选填）<input v-model="dbEnd" type="month" :disabled="!dbEndEnabled"><small>默认模板期间；END / YTD 等指标可按此月截止。</small></label></div>
            <div class="semantic-options"><label><input v-model="dbExact" type="checkbox"><span>仅取本级科目，不含下级</span></label><small>默认取所选科目及其下级；勾选后只汇总所选科目本身。</small></div>
            <div class="semantic-aux">
              <div class="semantic-aux-head"><strong>辅助核算筛选（选填，可添加多个维度，同时满足）</strong><button type="button" :disabled="!ledgerAuxDims.length || dbAux.length>=ledgerAuxDims.length" @click="addDbAux">＋ 添加筛选</button></div>
              <div v-for="(row, index) in dbAux" :key="index" class="semantic-aux-row"><select v-model="row.dim"><option v-for="dim in ledgerAuxDims" :key="dim.key" :value="dim.key">{{ dim.label }}（{{ dim.key }}）</option></select><input v-model="row.value" placeholder="对应代码或名称，例如 客商代码"><button type="button" aria-label="移除辅助核算筛选" @click="removeDbAux(index)">×</button></div>
              <small v-if="!dbAux.length">未添加条件时汇总所有辅助核算；添加维度后可指定客户、项目、部门等取值。</small>
            </div>
          </div>
          <div v-else-if="semanticMode==='PL'" class="semantic-form">
            <div class="semantic-step"><span>固定</span><label>核算项目<strong class="fixed-ledger">示范账套</strong><small>损益指标固定读取 示范账套凭证数据，按所选指标对应科目自动归集。</small></label></div>
            <div class="semantic-step"><span>1</span><label>损益指标<select v-model="dbPlMetric"><option v-for="m in plMetrics" :key="m" :value="m">{{ m }} · {{ plMetricHints[m] || '损益口径' }}</option></select><small>已选：{{ dbPlMetric }}，对应 {{ plMetricHints[dbPlMetric] || '预设损益口径' }}。可选营业收入、成本、费用、减值损失、处置损益及利润总额。</small></label></div>
            <div class="semantic-step"><span>2</span><label>期间口径<select v-model="dbPlScope"><option v-for="s in plScopes" :key="s" :value="s">{{ s }} · {{ plScopeHints[s] || s }}</option></select><small>本期：当前报告月；本年累计：自然年 1 月至报告月末；上年同期：上一年对应月份；项目开累：项目开始至报告月末。</small></label><span>3</span><label>币种（选填）<input v-model.trim="dbCurrency" list="guide-currency-pl-options" placeholder="默认本位币；如 俄罗斯卢布"><small>不选原币时按本位币合计口径；填写原币名称可做该币别的损益分析。</small></label></div>
            <datalist id="guide-currency-pl-options"><option v-for="c in currencyOptions.filter(x=>x.value)" :key="c.value" :value="c.value"></option></datalist>
            <div class="semantic-options"><strong>PL 口径说明</strong><small>按已启用的年度分录取数，自动包含对应科目的下级明细并返回数值结果；期间口径和币种由上述参数控制，取数结果按报告期间实时计算。</small></div>
          </div>
          <div v-else-if="semanticMode==='FUND'" class="semantic-form"><div class="semantic-step"><span>1</span><label>资金指标<select v-model="dbFundMetric"><option v-for="m in fundingMetrics" :key="m" :value="m">{{ m }}</option></select><small>来自全局资金模型，公式是 FUND，不是手工表 MANUAL。</small></label><span>2</span><label>取值口径<select v-model="dbFundScope"><option value="本期">本期 · 当月金额</option><option value="项目开累">项目开累 · 累计金额</option></select></label></div></div>
          <div v-else class="semantic-form"><div class="semantic-step"><span>1</span><label>收业主款指标<select v-model="dbCollectMetric"><option v-for="m in collectMetrics" :key="m" :value="m">{{ m }}</option></select><small>来自全局收业主款语义模型，自动按确认/收款口径归集。</small></label><span>2</span><label>取值口径<select v-model="dbCollectScope"><option value="本期">本期</option><option value="本年累计">本年累计</option><option value="项目开累">项目开累</option></select></label></div></div>
          <div v-if="databaseOption" class="semantic-preview"><div><small>将生成的语义取数公式 · {{ semanticMode }}</small><code>{{ databaseOption.expression }}</code><p>{{ databaseOption.description }}</p></div><button type="button" @click="chooseSemantic">使用这个口径 →</button></div><div v-else class="semantic-wait">请按上方路径先选定具体科目或指标；系统会自动生成正确的语义取数引用，而不是拼接数据库表名或 SQL。</div>
        </div>
        <!-- 固定表样：受控数据集汇总查询（具名、版本固定、无SQL） -->
        <div v-else-if="browseStage==='datasetQuery'" class="dq-box">
          <div class="dq-intro"><strong>从数据集取汇总值，不写 SQL</strong><small>你只选择“哪个数据集、汇总什么、怎么汇总、算哪段期间、符合什么条件”。系统生成具名查询 <code>DATASET("dq_…")</code>，固定数据集版本并按报告期间重算；适合固定表样取本月合计/本年累计/分类合计，不是逐行明细。</small></div>
          <div class="semantic-step"><span>1</span><label>选择数据集<select v-model="dqDatasetCode" @change="loadDatasetQueryDetail"><option v-for="ds in availableDatasets" :key="ds.code" :value="ds.code">{{ ds.name }}（{{ ds.code }}） · v{{ ds.currentVersion }}</option></select><small v-if="dqDetail">{{ dqDetail.description || '未填写说明' }} · 字段 {{ dqFields.length }} 个 · 固定到当前版本 v{{ dqDetail.currentVersion }}</small></label></div>
          <div v-if="dqDetail" class="dq-form-grid"><label>结果业务名称<input v-model="dqName" maxlength="80" placeholder="例如：本月确认含税金额合计（卢布）" /></label><label>汇总哪个数值字段<select v-model="dqMetric"><option v-for="f in dqNumericFields" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }} · {{ formatLabel(f.format) }}</option></select></label><label>怎么汇总<select v-model="dqAggregation"><option v-for="o in dqAggOptions" :key="o.value" :value="o.value">{{ o.label }}</option></select></label><label>算哪段期间<select v-model="dqPeriodMode"><option v-for="o in dqPeriodOptions" :key="o.value" :value="o.value">{{ o.label }}</option></select></label><label v-if="dqPeriodMode!=='all'">按哪个日期归期<select v-model="dqDateField"><option value="" disabled>选择日期字段</option><option v-for="f in dqDateFields" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select></label></div>
          <div v-if="dqDetail" class="dq-filter-head"><div><strong>筛选条件（全部同时满足 AND）</strong><small>最多8个；例如合同名称包含“某项目”、币种等于“卢布”。不设置条件表示整个数据集。</small></div><button type="button" :disabled="dqFilters.length>=8" @click="addDqFilter">＋ 添加条件</button></div>
          <div v-for="(flt,ix) in dqFilters" :key="ix" class="dq-filter-row"><span>{{ ix+1 }}</span><select v-model="flt.field" aria-label="筛选字段"><option v-for="f in dqFields" :key="f.code" :value="f.code">{{ f.label }} · {{ f.code }}</option></select><select v-model="flt.op" aria-label="筛选操作"><option v-for="o in dqOpOptions" :key="o.value" :value="o.value">{{ o.label }}</option></select><input v-model="flt.value" placeholder="筛选值，例如：示范账套 / 0.13 / 指定日期" aria-label="筛选值" /><button type="button" @click="dqFilters.splice(ix,1)">移除</button></div>
          <div v-if="dqOption" class="semantic-preview"><div><small>将保存的具名受控查询 · {{ dqDefinition.aggregation.toUpperCase() }}</small><code>{{ dqOption.expression }}</code><p>{{ dqDefinition.description }}。数据集版本固定为 v{{ dqDefinition.datasetVersion || dqDetail.currentVersion }}；运行报表才按报告期间计算，今天的结果不会写死。</p></div><button type="button" @click="chooseDatasetQuery">核对并选用这个汇总 →</button></div><div v-else class="semantic-wait">请填写结果名称、选择汇总指标，并按期间口径选择日期字段；有条件时每个条件值都要填写完整。</div>
        </div>
        <!-- 非数据库来源：按表/行/字段逐级下钻 -->
        <template v-else>
          <div v-if="browseStage==='manualTables' || browseStage==='projectTables'" class="path-title"><strong>{{ browseStage==='manualTables' ? '第1步：选择全局手工录入表' : '第1步：选择本项目手工输入表' }}</strong><small>{{ browseStage==='manualTables' ? '资金情况表是资金语义模型，已归入“财务语义取数 FUND”；这里只列普通全局手工表。' : '只列当前表样所属工作区的局部输入表；其它项目的局部表不会出现。' }}</small></div>
          <div v-if="browseStage==='manualTables' || browseStage==='projectTables'" class="guide-search"><el-icon><Search /></el-icon><input v-model="keyword" placeholder="搜索表名称、编码或说明…" aria-label="搜索来源表" /><span>{{ browseStage==='manualTables' ? visibleManualTables.length+' / '+manuals.length : visibleProjects.length+' / '+projects.length }} 张表</span></div>
          <div v-if="browseStage==='manualTables'" class="source-cards"><button v-for="t in visibleManualTables" :key="t.template.code" type="button" class="source-card" :data-source-table="t.template.code" @click="chooseManualTable(t)"><span class="opt-icon"><el-icon><Coin /></el-icon></span><span class="opt-main"><strong>{{ t.template.name }}</strong><code>{{ t.template.code }} · {{ t.rows?.length || 0 }} 行 × {{ t.columns?.length || 0 }} 列</code><em>{{ t.template.description || '未填写说明' }}</em></span><b>选择这张表 →</b></button></div>
          <div v-else-if="browseStage==='projectTables'" class="source-cards"><button v-for="t in visibleProjects" :key="t.id" type="button" class="source-card" :data-source-project="t.id" @click="chooseProjectTable(t)"><span class="opt-icon"><el-icon><Coin /></el-icon></span><span class="opt-main"><strong>{{ t.name }}</strong><code>{{ t.code }} · {{ t.fields?.length || 0 }} 个字段 · {{ t.createdBy }}</code><em>{{ t.description || '未填写说明' }}</em></span><b>选择这张输入表 →</b></button><div v-if="!projects.length" class="guide-empty">当前工作区还没有项目局部手工输入表。</div></div>
          <template v-else>
            <div class="path-crumbs"><button type="button" @click="tab==='manual' ? (manualTableCode='',manualRowCode='',keyword='') : (projectTableId=null,keyword='')">← 返回选择来源表</button><span v-if="tab==='manual'">{{ manualTable?.template.name }} <code>{{ manualTableCode }}</code></span><span v-else>{{ activeProject?.name }} <code>{{ activeProject?.code }}</code></span><b v-if="tab==='manual'">{{ manualRowCode ? '第3步：选择列' : '第2步：选择行' }}</b><b v-else>第2步：选择输入字段</b></div>
            <div v-if="browseStage==='manualRows'" class="guide-search"><el-icon><Search /></el-icon><input v-model="keyword" placeholder="搜索行名称，例如：营业收入、进度款、直接人工…" aria-label="搜索手工表行" /><span>{{ manualRows.length }} / {{ manualTable?.rows?.length || 0 }} 行</span></div>
            <div v-if="browseStage==='manualRows'" class="path-options"><button v-for="row in manualRows" :key="row.code" type="button" class="path-option" :data-manual-row="row.code" @click="chooseManualRow(row)"><div><strong>{{ row.label }}</strong><code>{{ row.code }}</code></div><span>{{ rowValueSummary(row) }}</span><b>{{ (manualTable?.columns||[]).length>1 ? '选择列 →' : '使用此值 →' }}</b></button><div v-if="!manualRows.length" class="guide-empty">没有匹配的行，换一个业务名称搜索。</div></div>
            <template v-else>
              <div class="guide-search"><el-icon><Search /></el-icon><input v-model="keyword" :placeholder="tab==='project' ? '在已选输入表中搜索字段名称或编码…' : tab==='variables' ? '搜索变量业务名称、编码、说明…' : '搜索数据集字段名称、编码或样例…'" aria-label="筛选取数目标" /><span>{{ visibleOptions.length }} 项可选</span></div>
              <div v-if="tab==='variables' && isFixed" class="path-chips"><small>变量层级</small><button v-for="sc in variableScopes" :key="sc.key" type="button" :class="{ active: variableScope===sc.key }" @click="variableScope=sc.key">{{ sc.label }} <b>{{ sc.count }}</b></button></div>
              <div v-if="tab==='dataset'" class="path-chips"><small>数值类别</small><button v-for="cat in datasetCategories" :key="cat.key" type="button" :class="{ active: datasetCategory===cat.key }" @click="datasetCategory=cat.key">{{ cat.label }} <b>{{ cat.count }}</b></button></div>
              <div v-if="visibleOptions.length" class="guide-options"><button v-for="o in visibleOptions" :key="o.key" type="button" class="guide-option" :data-option-key="o.key" @click="choose(o)"><span class="opt-icon"><el-icon><Coin v-if="o.group==='manual'||o.group==='project'" /><Tickets v-else /></el-icon></span><span class="opt-main"><strong>{{ o.title }}</strong><small>{{ o.subtitle }}</small><em v-if="o.description">{{ o.description }}</em><em v-if="o.autoNote" class="auto-note">{{ o.autoNote }}</em></span><span v-if="o.group==='manual'||o.group==='project'" class="opt-value"><small>当前填报值</small><b>{{ o.raw === '' || o.raw === null || o.raw === undefined ? '—' : o.raw }}</b></span><span v-else class="opt-pick">选择 →</span></button></div>
              <div v-else class="guide-empty">{{ tab==='dataset' ? '当前类别下没有匹配的数值字段，可切换“全部数值字段”或换关键词。' : tab==='variables' ? '当前变量层级没有匹配项，可切换层级或清空搜索。' : '当前表中没有匹配字段，请换关键词。' }}</div>
            </template>
          </template>
        </template>
      </div>
      <div v-else class="guide-builder"><div class="picked-card"><span class="opt-main"><small>已选择的数据路径</small><strong>{{ selected.title }}</strong><em>{{ selected.subtitle }}</em><em v-if="selected.description">{{ selected.description }}</em></span><button type="button" @click="selected=null">← 重新选择来源/目标</button></div>
        <div class="formula-presets"><div class="presets-title"><strong>常用公式片段</strong><small v-if="!existing">当前表达式为空：先选择或输入一个取数或公式；“当前公式 + / − / × / ÷ 新取数”及分式片段随后可用。</small><small v-else-if="pureExisting">当前为单个变量引用：可直接替换，也可与本次取数进行加减乘除或分式组合。</small><small v-else>当前表达式已有公式内容：可选择替换类片段，或使用当前公式 + / − / × / ÷ 新取数的组合片段。</small></div><div class="preset-buttons"><button v-for="p in formulaPresets" :key="p.key" type="button" :disabled="['add','subtract','multiply','divide'].includes(p.combine) && !existing" :class="{active: combine===p.combine && transform===p.transform}" :title="presetTitle(p)" @click="applyPreset(p)"><strong>{{ p.label }}</strong><small>{{ p.hint }}</small></button></div></div>
        <div class="builder-grid"><label>取数后的计算<select v-model="transform"><option value="none">直接取值（推荐）</option><option value="wan">换算成万元（÷ 10000）</option><option value="yuan">换算成元（× 10000）</option><option value="abs">只取绝对值</option></select></label></div>
        <div v-if="existing && combine==='divide'" class="fraction-builder"><div class="fraction-head"><strong>分式构造器</strong><small>分子是当前已有公式，分母是本次选择的数据；{{ isFixed ? '固定表样用括号除法，请确保分母不为0' : '上下文使用DIVIDE，分母为0返回空值' }}</small></div><div class="fraction-math"><div><small>分子 · 当前公式</small><code>{{ existing }}</code></div><i>÷</i><div><small>分母 · 本次取数{{ conditionEnabled ? '（含条件结果）' : '' }}</small><code>{{ finalRawExpression }}</code></div></div><p>例如先取“本月收入”写入，再从向导取“本月成本”并选本片段，即可组成（收入）÷（成本）的比率；按预览核对结果。</p></div>
        <div class="condition-toggle"><label><input v-model="conditionEnabled" type="checkbox" /><span><strong>可视化条件判断 IF</strong><small>例如：只有大于0才计入；否则返回0。可避免负数或空口径影响汇总。</small></span></label></div>
        <div v-if="conditionEnabled" class="condition-builder"><div class="condition-row"><span>如果取到的值</span><select v-model="conditionOp" aria-label="条件运算符"><option value="gt">大于 &gt;</option><option value="gte">大于等于 ≥</option><option value="lt">小于 &lt;</option><option value="lte">小于等于 ≤</option><option value="eq">等于 =</option><option value="ne">不等于 ≠</option></select><input v-model="conditionThreshold" aria-label="条件比较值" placeholder="比较值，如 0" /></div><div class="condition-row"><span>条件成立时</span><select v-model="conditionTrueMode"><option value="value">保留取到的值</option><option value="fixed">使用固定数值</option></select><input v-if="conditionTrueMode==='fixed'" v-model="conditionTrueValue" aria-label="成立时的固定值" placeholder="例如 100" /><em v-else>即本次取数结果本身</em></div><div class="condition-row"><span>条件不成立时</span><em>返回固定数值</em><input v-model="conditionFalseValue" aria-label="不成立时的返回值" placeholder="例如 0" /></div><p v-if="conditionError" class="condition-error">{{ conditionError }}</p><code class="condition-preview">{{ finalRawExpression || '填写数字后显示条件表达式' }}</code></div>
        <div v-if="selected.group==='manual'||selected.group==='project'" class="value-check"><small>当前期间 {{ period }} 的填报值</small><strong>{{ rawDisplay }}</strong><span v-if="selected.group==='project' && selected.autoNote">{{ selected.autoNote }}</span><span v-else>这里只用于核对已录入数据；换期间或生成报表时自动读取对应期间。</span></div>
        <div v-if="selected.group==='database'" class="value-check"><small>语义取数说明</small><span>使用 {{ semanticMode }} 专用函数与已登记的财务/业务模型；下方写前实时预览按报告期间调用平台运行时现算，确认后才写入草稿。</span></div>
        <div v-if="isFixed" class="live-preview" :class="{ok:livePreview,err:liveError}">
          <div class="live-head">
            <strong>写前实时预览</strong>
            <small v-if="livePreviewScope==='final'">按写入后的完整公式（含与当前公式组合）· 报告期间 {{ period }} 现算</small>
            <small v-else-if="livePreviewScope==='raw'">仅本次取数原值（未含与当前公式组合）· 报告期间 {{ period }} 现算</small>
            <small v-else>按报告期间 {{ period }} 现算，只读、不保存草稿</small>
          </div>
          <div v-if="previewing" class="live-wait">正在调用平台运行时计算…</div>
          <div v-else-if="livePreview" class="live-value">
            <small>{{ livePreviewScope==='final' ? '写入后完整公式的预览结果' : '仅新取数原值的预览结果' }}</small>
            <strong>{{ livePreview.formatted }}</strong>
            <code>{{ livePreview.expression || transformed }}</code>
            <em v-if="livePreviewScope==='raw'">最终结果还取决于与当前公式的组合，请写入草稿后用整表预览核对。</em>
          </div>
          <div v-else-if="liveError" class="live-err">{{ liveError }}</div>
          <div v-else class="live-wait">选择数据后自动显示实时值。</div>
        </div>
        <div class="formula-preview"><div><small>{{ targetContext === 'variable' ? '将写入当前变量的计算表达式' : targetContext === 'text' ? '将写入当前数值段的计算表达式' : isFixed && selected.group!=='variables' ? '将保存到表内取数变量的口径公式' : isFixed ? '系统将自动写入的公式（引用已有口径）' : '系统将生成的行内公式（上下文语法）' }}</small><code>{{ generated }}</code></div><button type="button" @click="confirm">{{ targetContext === 'variable' ? '写入变量表达式' : targetContext === 'text' ? '写入数值段' : existing ? '按所选方式插入' : '使用这个数据' }} →</button></div>
        <p class="builder-explain"><b>人话解释：</b>{{ isFixed ? (selected.group==='database' ? '从' : '从') + selected.subtitle + '取值' + (transform==='wan' ? '，再把结果换算为万元' : transform==='yuan' ? '，再把结果换算为元' : transform==='abs' ? '，只保留绝对值' : '') + (existing && combine!=='replace' ? '，再与当前公式组合。' : '。') : '在当前表的每一行，取 '+selected.title+' 的数值参与计算'+(existing && combine!=='replace' ? '，并与当前表达式组合。' : '。')+' 不用输入方括号或字段编码。' }}</p>
        <p class="builder-tip">{{ targetContext === 'variable' ? (selected.group==='variables' ? '这是已有口径引用，将直接写入当前变量表达式。' : selected.group==='dataset_query' ? '选用后系统会把完整查询定义（数据集版本、指标、聚合、期间、全部条件）保存到当前表样的具名查询列表，并把查询引用写入当前变量表达式。' : '确认后，向导生成的受控表达式将直接写入当前变量。可在变量编辑框继续修改或与其他数值组合。') : targetContext === 'text' ? (selected.group==='variables' ? '这是已有口径引用，将直接写入当前数值段的计算表达式。' : selected.group==='dataset_query' ? '选用后系统会把完整查询定义（数据集版本、指标、聚合、期间、全部条件）保存到当前表样的具名查询列表，并把查询引用写入当前数值段的计算表达式。' : '确认后，向导生成的受控表达式将直接写入当前数值段的计算表达式。可在数值段编辑框继续修改或与其他数值组合。') : isFixed ? (selected.group==='variables' ? '这是已有口径引用，直接写入单元格。' : selected.group==='dataset_query' ? '选用后系统会把完整查询定义（数据集版本、指标、聚合、期间、全部AND条件）保存到当前表样的具名查询列表，并生成带业务名称的表内取数变量供单元格引用；不是SQL，也不会复制或改写源事实行。' : '固定表样单元格不会直接写函数：系统会自动创建一个带业务名称的表内取数变量保存上述口径，再在单元格中引用它，便于复用、版本追溯和后续核对；你不需要自己管理编码。') : '提示：当前行的来源字段可以直接选；若要汇总多行，可先添加“按月聚合”或“累计度量”再进入取数向导。' }}</p>
      </div>
    </template>
    <template #footer><span class="guide-foot">先选来源，再逐级锁定目标 · 只列出你有权读取的数据 · 自动生成的公式可在高级公式框继续微调</span><el-button @click="close">关闭</el-button></template>
  </el-dialog>
</template>

<style scoped>
.guide-head{display:flex;align-items:center;gap:10px}.guide-icon{display:flex;align-items:center;justify-content:center;width:36px;height:36px;flex:none;border-radius:9px;background:#e8f3ff;color:#2670cd;font-size:19px}.guide-head strong{display:block;color:#264f78;font-size:16px}.guide-head p{margin:3px 0 0;color:#768fa8;font-size:11px}.guide-error{margin-bottom:9px;padding:8px 10px;border:1px solid #f0c7d0;border-radius:7px;background:#fff2f4;color:#a13f50;font-size:11px}.guide-context{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:10px;padding:8px 10px;border:1px solid #dcebf8;border-radius:7px;background:#f4faff;color:#537897;font-size:10.5px}.guide-context b{color:#2269bd}.guide-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:11px}.guide-tabs button{position:relative;display:grid;grid-template-columns:1fr auto;gap:2px 8px;padding:9px 11px;border:1px solid #dbe7f2;border-radius:8px;background:#fbfdff;color:#527491;text-align:left;cursor:pointer}.guide-tabs button strong{font-size:11.5px}.guide-tabs button b{grid-row:span 2;align-self:center;min-width:23px;padding:2px 6px;border-radius:10px;background:#edf3f9;color:#527694;font-size:10px;text-align:center}.guide-tabs button small{font-size:9.5px;color:#8b9fb4}.guide-tabs button.active{border-color:#6ca9ef;background:#eef7ff;box-shadow:0 0 0 2px rgba(60,138,229,.08)}.guide-tabs button.active strong{color:#1c64bc}.guide-tabs button.active b{background:#d8ebff;color:#1b64bb}.guide-loading{padding:42px 10px;text-align:center;color:#7991a9;font-size:12px}.guide-search{display:flex;align-items:center;gap:7px;height:36px;padding:0 10px;border:1px solid #d3e2ef;border-radius:8px;background:#fff;color:#6087a9}.guide-search input{flex:1;min-width:0;border:0;outline:0;background:transparent;color:#315575;font-size:11.5px}.guide-search span{color:#839bb2;font-size:10px;white-space:nowrap}.guide-options{display:grid;grid-template-columns:1fr 1fr;gap:7px;max-height:385px;overflow:auto;margin-top:9px;padding-right:2px}.guide-option{display:flex;align-items:center;gap:8px;min-width:0;padding:9px 10px;border:1px solid #dfeaf4;border-radius:8px;background:#fbfdff;text-align:left;cursor:pointer;color:#315b80}.guide-option:hover{border-color:#7fb4ec;background:#f0f8ff;box-shadow:0 2px 7px rgba(40,105,175,.08)}.opt-icon{display:flex;align-items:center;justify-content:center;width:28px;height:28px;flex:none;border-radius:7px;background:#e9f3ff;color:#2b75ce}.opt-main{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}.opt-main strong{font-size:11.5px;color:#2a557e;font-weight:650}.opt-main small{font-size:9.5px;color:#5d84a8;line-height:1.45;word-break:break-word}.opt-main em{font-size:9.5px;font-style:normal;color:#8b9eb2;line-height:1.45}.opt-main em.auto-note{color:#8a621d}.opt-value{display:flex;flex-direction:column;align-items:flex-end;gap:1px;flex:none;max-width:100px}.opt-value small{font-size:8.5px;color:#96a8b9}.opt-value b{font:600 10px var(--font-number);color:#2267b4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100px}.opt-pick{font-size:9.5px;color:#3880d3;white-space:nowrap}.guide-empty{padding:46px 10px;text-align:center;color:#7e96ad;font-size:12px}.picked-card{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;padding:11px 12px;border:1px solid #a9d0f7;border-radius:9px;background:#eff8ff}.picked-card button{padding:4px 8px;flex:none;border:1px solid #c6dcf2;border-radius:6px;background:#fff;color:#3677bd;font-size:10px;cursor:pointer}.builder-grid{display:grid;grid-template-columns:1fr;gap:10px;margin-top:11px}.builder-grid label{display:flex;flex-direction:column;gap:4px;color:#506f8e;font-size:10.5px}.builder-grid select{height:34px;padding:0 8px;border:1px solid #d2e1ef;border-radius:7px;background:#fff;color:#31597d;font-size:11.5px}.value-check{display:flex;align-items:baseline;gap:9px;flex-wrap:wrap;margin-top:10px;padding:8px 10px;border-radius:7px;background:#f8fbff;border:1px solid #e2ecf6;font-size:10px;color:#738da6}.value-check strong{font:650 16px var(--font-number);color:#1f62af}.formula-preview{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:11px;padding:12px 13px;border:1px solid #bfdaf6;border-radius:9px;background:linear-gradient(100deg,#edf7ff,#f8fcff)}.formula-preview small{display:block;margin-bottom:4px;color:#5e83a4;font-size:9.5px}.formula-preview code{display:block;color:#195eaa;font:600 13px/1.6 var(--font-number);word-break:break-all}.formula-preview button{flex:none;padding:8px 13px;border:0;border-radius:7px;background:#2e7be6;color:#fff;font-size:11.5px;cursor:pointer}.formula-preview button:hover{background:#216cd4}.builder-explain{margin:10px 0 0;padding:8px 10px;border-left:3px solid #70b09e;border-radius:0 6px 6px 0;background:#f1faf7;color:#426f64;font-size:10.5px;line-height:1.75}.builder-tip{margin:8px 0 0;color:#879baf;font-size:10px;line-height:1.65}.guide-foot{margin-right:10px;color:#8da1b5;font-size:10px}@media(max-width:820px){.guide-options{grid-template-columns:1fr}.guide-tabs{grid-template-columns:1fr}.builder-grid{grid-template-columns:1fr}}

/* 第十八轮：来源优先 + 逐级下钻 */
.guide-tabs.cols-4{grid-template-columns:repeat(4,minmax(0,1fr))}.guide-tabs.cols-3{grid-template-columns:repeat(3,minmax(0,1fr))}.guide-tabs.cols-2{grid-template-columns:repeat(2,minmax(0,1fr))}
.semantic-box{display:flex;flex-direction:column;gap:10px}.semantic-modes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}.semantic-modes button{display:flex;flex-direction:column;gap:2px;padding:8px 10px;border:1px solid #dbe7f2;border-radius:8px;background:#fbfdff;color:#4d718f;text-align:left;cursor:pointer}.semantic-modes button strong{font-size:11px}.semantic-modes button small{font-size:9px;color:#8a9fb4}.semantic-modes button.active{border-color:#5f9fe8;background:#edf7ff;box-shadow:0 0 0 2px rgba(56,132,222,.07)}.semantic-modes button.active strong{color:#1d64b7}.semantic-form{display:flex;flex-direction:column;gap:8px;padding:11px 12px;border:1px solid #dce9f5;border-radius:9px;background:#f8fbff}.semantic-step{display:flex;align-items:flex-start;flex-wrap:wrap;gap:7px 9px}.semantic-step>span{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;margin-top:1px;flex:none;border-radius:50%;background:#e3f0ff;color:#256dbc;font-size:10px;font-weight:650}.semantic-step label{display:flex;flex-direction:column;gap:3px;flex:1;min-width:180px;color:#456b8d;font-size:10.5px;font-weight:600}.semantic-step label small{font-weight:400;color:#8199af;font-size:9.5px;line-height:1.5}.semantic-step select,.semantic-step input{box-sizing:border-box;width:100%;height:32px;padding:0 8px;border:1px solid #cddeee;border-radius:6px;background:#fff;color:#2e5679;font-size:11px}.account-candidates{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;max-height:130px;overflow:auto;padding:2px 28px 2px 28px}.account-candidates button{display:flex;align-items:center;gap:6px;padding:6px 8px;border:1px solid #d5e4f1;border-radius:6px;background:#fff;color:#345d81;text-align:left;cursor:pointer}.account-candidates button:hover{border-color:#6ba9ee;background:#eef7ff}.account-candidates code{color:#2369b9;font-size:10px}.account-candidates span{font-size:10px}.account-candidates small{grid-column:1/-1;color:#849bb1;font-size:10px}.account-chosen{display:flex;align-items:center;gap:9px;margin-left:29px;padding:7px 9px;border:1px solid #a9d8c7;border-radius:7px;background:#eefaf5;color:#216c59;font-size:10.5px}.account-chosen button{padding:2px 7px;border:1px solid #b5dccf;border-radius:5px;background:#fff;color:#287b64;font-size:9.5px;cursor:pointer}.semantic-preview{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:11px 12px;border:1px solid #bcd9f5;border-radius:9px;background:linear-gradient(100deg,#edf7ff,#f9fcff)}.semantic-preview small{color:#6083a3;font-size:9.5px}.semantic-preview code{display:block;margin:4px 0;color:#185da8;font:600 12px/1.65 var(--font-number);word-break:break-all}.semantic-preview p{margin:0;color:#738da6;font-size:9.5px;line-height:1.6}.semantic-preview button{flex:none;padding:8px 12px;border:0;border-radius:7px;background:#2e7be6;color:#fff;font-size:11px;cursor:pointer}.semantic-wait{padding:11px;border:1px dashed #bdd5eb;border-radius:8px;background:#fafdff;color:#708ca7;font-size:10.5px;line-height:1.7}
.path-title{display:flex;flex-direction:column;gap:3px;margin-bottom:8px}.path-title strong{color:#2d5780;font-size:12px}.path-title small{color:#7c94ac;font-size:10px;line-height:1.6}.source-cards{display:grid;grid-template-columns:1fr 1fr;gap:8px;max-height:380px;overflow:auto;margin-top:9px}.source-card{display:flex;align-items:center;gap:9px;padding:11px;border:1px solid #d9e7f3;border-radius:9px;background:#fbfdff;text-align:left;cursor:pointer}.source-card:hover{border-color:#72aeee;background:#eef7ff;box-shadow:0 2px 8px rgba(35,100,175,.08)}.source-card .opt-main code{font-size:9.5px;color:#3e78b4}.source-card>b{flex:none;color:#2874cc;font-size:10px;white-space:nowrap}.path-crumbs{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px}.path-crumbs button{padding:4px 8px;border:1px solid #cfe0f1;border-radius:6px;background:#f4f9ff;color:#2d71bb;font-size:10px;cursor:pointer}.path-crumbs>span{padding:3px 7px;border-radius:6px;background:#edf5fd;color:#365f85;font-size:10.5px;font-weight:600}.path-crumbs code{margin-left:3px;color:#3e7fc0;font-size:9.5px;font-weight:400}.path-crumbs>b{margin-left:auto;color:#2c6eb8;font-size:10.5px}.path-options{display:flex;flex-direction:column;gap:5px;max-height:365px;overflow:auto;margin-top:8px}.path-option{display:flex;align-items:center;gap:10px;padding:9px 10px;border:1px solid #dfeaf4;border-radius:8px;background:#fbfdff;color:#315b80;text-align:left;cursor:pointer}.path-option:hover{border-color:#74b0ee;background:#eff7ff}.path-option>div{display:flex;flex-direction:column;gap:2px;min-width:170px}.path-option strong{font-size:11px}.path-option code{color:#3c7dbb;font-size:9.5px}.path-option>span{flex:1;color:#6686a3;font-size:10px;line-height:1.55}.path-option>b{flex:none;color:#2c76cc;font-size:10px}.path-chips{display:flex;align-items:center;flex-wrap:wrap;gap:5px;margin:8px 0 4px}.path-chips small{margin-right:3px;color:#6e8ba5;font-size:10px}.path-chips button{padding:4px 8px;border:1px solid #d8e5f1;border-radius:11px;background:#fff;color:#557591;font-size:10px;cursor:pointer}.path-chips button b{margin-left:2px;font-weight:600}.path-chips button.active{border-color:#6aa9ed;background:#edf7ff;color:#1e67bc}.path-chips button.active b{color:#1c64b7}.builder-grid label small{font-size:9px;font-weight:400;color:#8ca1b5}

.guide-tabs.cols-5{grid-template-columns:repeat(5,minmax(0,1fr))}
.dq-box{display:flex;flex-direction:column;gap:9px}.dq-intro{padding:10px 12px;border:1px solid #cfe3f6;border-radius:8px;background:#f2f9ff}.dq-intro strong{display:block;color:#275e95;font-size:11.5px}.dq-intro small{display:block;margin-top:4px;color:#6886a2;font-size:10px;line-height:1.75}.dq-intro code{padding:1px 4px;border-radius:4px;background:#e3f1ff;color:#2368b4}.dq-form-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px 10px;padding:10px 12px;border:1px solid #dce9f5;border-radius:8px;background:#f9fcff}.dq-form-grid label{display:flex;flex-direction:column;gap:3px;color:#456b8d;font-size:10.5px;font-weight:600}.dq-form-grid input,.dq-form-grid select{box-sizing:border-box;width:100%;height:32px;padding:0 8px;border:1px solid #cddeee;border-radius:6px;background:#fff;color:#2e5679;font-size:11px}.dq-filter-head{display:flex;justify-content:space-between;align-items:center;gap:9px;padding:8px 10px;border-radius:7px;background:#f5f9fd}.dq-filter-head strong{display:block;color:#355e85;font-size:10.5px}.dq-filter-head small{display:block;margin-top:2px;color:#839bb1;font-size:9.5px}.dq-filter-head button{flex:none;padding:5px 8px;border:1px solid #c4daf1;border-radius:6px;background:#fff;color:#2a6fbd;font-size:10px;cursor:pointer}.dq-filter-row{display:flex;align-items:center;gap:6px}.dq-filter-row>span{display:inline-flex;align-items:center;justify-content:center;width:19px;height:19px;flex:none;border-radius:50%;background:#fff2d8;color:#8a621b;font-size:9px}.dq-filter-row select,.dq-filter-row input{height:31px;padding:0 7px;border:1px solid #cddeee;border-radius:6px;background:#fff;color:#315879;font-size:10.5px}.dq-filter-row select:first-of-type{flex:1.2;min-width:0}.dq-filter-row select:nth-of-type(2){width:135px}.dq-filter-row input{flex:1;min-width:80px}.dq-filter-row button{height:29px;padding:0 7px;border:1px solid #f0c8cf;border-radius:6px;background:#fff6f7;color:#a44859;font-size:9.5px;cursor:pointer}
.live-preview{margin-top:10px;padding:10px 12px;border:1px solid #d8e6f3;border-radius:8px;background:#f8fbff}.live-preview.ok{border-color:#a8dac8;background:#f0fbf7}.live-preview.err{border-color:#efc6cf;background:#fff5f6}.live-head{display:flex;align-items:baseline;gap:8px}.live-head strong{color:#2c648f;font-size:11px}.live-head small{color:#839ab0;font-size:9.5px}.live-wait{margin-top:4px;color:#718ba4;font-size:10.5px}.live-value{display:flex;align-items:baseline;flex-wrap:wrap;gap:5px 10px;margin-top:4px}.live-value small{color:#5b7e9d;font-size:10px}.live-value strong{color:#0e7660;font:700 19px var(--font-number)}.live-value code{color:#547b9d;font-size:9.5px;word-break:break-all}.live-err{margin-top:4px;color:#9e4253;font-size:10.5px;line-height:1.65}

.formula-presets{margin-top:10px;padding:10px 11px;border:1px solid #dce8f3;border-radius:8px;background:#f9fcff}.presets-title{display:flex;align-items:baseline;gap:8px;margin-bottom:7px}.presets-title strong{color:#2c5d89;font-size:11px}.presets-title small{color:#829ab1;font-size:9.5px}.preset-buttons{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}.preset-buttons button{display:flex;flex-direction:column;gap:2px;padding:7px 8px;border:1px solid #d6e5f2;border-radius:7px;background:#fff;color:#3c6488;text-align:left;cursor:pointer}.preset-buttons button strong{font-size:10px;line-height:1.45}.preset-buttons button small{color:#8a9fb3;font-size:8.5px;line-height:1.45}.preset-buttons button:hover:not(:disabled){border-color:#68a8ed;background:#eff7ff}.preset-buttons button.active{border-color:#4c9ae9;background:#e8f4ff;color:#195fae}.preset-buttons button:disabled{opacity:.38;cursor:not-allowed}.fraction-builder{margin-top:9px;padding:10px 11px;border:1px solid #d9def4;border-radius:8px;background:#f8f8ff}.fraction-head strong{color:#4b57a2;font-size:11px}.fraction-head small{margin-left:7px;color:#7a83b0;font-size:9.5px}.fraction-math{display:flex;align-items:center;gap:10px;margin-top:8px}.fraction-math>div{display:flex;flex-direction:column;gap:3px;flex:1;min-width:0;padding:7px 9px;border-radius:6px;background:#fff;border:1px solid #dce2f3}.fraction-math small{color:#707da9;font-size:9px}.fraction-math code{color:#394d95;font:10px/1.6 var(--font-number);word-break:break-all}.fraction-math>i{display:inline-flex;align-items:center;justify-content:center;width:27px;height:27px;flex:none;border-radius:50%;background:#e9ecff;color:#4d59aa;font-size:16px;font-style:normal;font-weight:700}.fraction-builder>p{margin:7px 0 0;color:#7784a4;font-size:9.5px;line-height:1.65}.condition-toggle{margin-top:9px;padding:8px 10px;border:1px solid #dce8f3;border-radius:8px;background:#fbfdff}.condition-toggle label{display:flex;align-items:flex-start;gap:8px;cursor:pointer}.condition-toggle input{width:15px!important;height:15px;margin-top:2px;flex:none;accent-color:#2e7be6}.condition-toggle span{display:flex;flex-direction:column;gap:2px}.condition-toggle strong{color:#315f88;font-size:11px}.condition-toggle small{color:#8198af;font-size:9.5px}.condition-builder{margin-top:7px;padding:9px 10px;border:1px solid #cfe0f2;border-radius:8px;background:#f6fbff}.condition-row{display:flex;align-items:center;gap:6px;margin-bottom:6px}.condition-row>span{width:94px;flex:none;color:#446b8e;font-size:10px;font-weight:600}.condition-row select,.condition-row input{height:30px;padding:0 7px;border:1px solid #cddfee;border-radius:6px;background:#fff;color:#2d577b;font-size:10.5px}.condition-row input{width:125px}.condition-row em{color:#758ea7;font-size:10px;font-style:normal}.condition-error{margin:4px 0;color:#a04051;font-size:10px}.condition-preview{display:block;padding:6px 8px;border-radius:6px;background:#eaf3fc;color:#235e9a;font:10px/1.65 var(--font-number);word-break:break-all}
.semantic-options{display:flex;flex-direction:column;gap:3px;padding:8px 10px;border:1px solid #dce9f5;border-radius:8px;background:#fbfdff}
.semantic-options label{display:flex;align-items:center;gap:6px;color:#355e85;font-size:10.5px;font-weight:600}
.semantic-options input[type=checkbox]{width:14px;height:14px;margin:0;accent-color:#2b79df}
.semantic-options small{color:#8199af;font-size:9.5px;line-height:1.6}
.semantic-aux{display:flex;flex-direction:column;gap:6px;padding:9px 10px;border:1px solid #d8e4f1;border-radius:8px;background:#f7fbff}
.semantic-aux-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.semantic-aux-head strong{color:#3d6187;font-size:10.5px}
.semantic-aux-head button{height:26px;padding:0 8px;color:#2467c0;font-size:10px;font-weight:600;background:#fff;border:1px solid #bfd8f3;border-radius:6px;cursor:pointer}
.semantic-aux-head button:disabled{opacity:.5;cursor:default}
.semantic-aux-row{display:flex;align-items:center;gap:6px}
.semantic-aux-row select{width:150px;flex:none}
.semantic-aux-row input{flex:1;min-width:0}
.semantic-aux-row button{width:28px;height:30px;padding:0;color:#a04c59;font-size:16px;background:#fff6f7;border:1px solid #efcbd0;border-radius:6px;cursor:pointer}
.semantic-aux>small{color:#8199af;font-size:9.5px;line-height:1.6}
.account-candidates em{font-style:normal;color:#168060;font-size:8.5px;font-weight:600}
</style>

<style>
/* 向导内容会随数据集条件/片段增多，锚定视口，只滚动主体，底部操作始终可达。 */
.guided-pick-dialog.el-dialog{margin:12px auto!important;max-height:calc(100vh - 24px);display:flex;flex-direction:column;overflow:hidden;border-radius:12px}
.guided-pick-dialog .el-dialog__header{flex-shrink:0;padding-bottom:8px}
.guided-pick-dialog .el-dialog__body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding-bottom:10px}
.guided-pick-dialog .el-dialog__footer{flex-shrink:0;padding:11px 20px 15px;border-top:1px solid #e7eff7;background:#fff}
.el-overlay-dialog{overflow:hidden}
.fixed-ledger{display:inline-flex;align-items:center;min-height:32px;padding:0 10px;border:1px solid #cfe1f3;border-radius:6px;background:#f2f8ff;color:#215f9c;font-size:11px;font-weight:650}
.live-value em{flex-basis:100%;margin-top:2px;padding:5px 7px;border-radius:5px;background:#fff8e8;color:#8a5f19;font-size:9.5px;font-style:normal;line-height:1.6}
</style>
