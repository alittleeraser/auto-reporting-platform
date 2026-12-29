<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, DocumentChecked } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { auth, can } from '../auth'
import { currentPeriod } from '../format'

const route = useRoute()
const router = useRouter()
const code = String(route.params.code)
const canEdit = computed(() => can(auth.state.user?.role, 'editManualInputs'))
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const period = ref(currentPeriod())
const availablePeriods = ref<string[]>([])
const data = ref<any>(null)
const pasteText = ref('')
const baseline = ref('')
let loadSeq = 0
let initialPeriodResolved = false

function valueSignature(): string {
  const rows = data.value?.rows || []
  const cols = data.value?.columns || []
  return JSON.stringify(rows.map((row: any) => cols.map((c: any) => String(row?.values?.[c.code] ?? ''))))
}
const dirty = computed(() => !!data.value && valueSignature() !== baseline.value)

function confirmDiscard(message: string): boolean {
  return !dirty.value || window.confirm(message)
}

/** 只有接口返回 periods 含当前业务期间时才默认当前期；否则回退首项或接口返回的期间。 */
function pickPeriod(options: string[], fallback?: unknown): string {
  const list = options.filter(Boolean)
  const current = currentPeriod()
  if (list.includes(current)) return current
  if (typeof fallback === 'string' && list.includes(fallback)) return fallback
  return list[0] || (typeof fallback === 'string' && fallback) || current
}

async function load() {
  const requested = period.value
  const token = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const result = await api.manualInputTemplate(code, requested)
    if (token !== loadSeq) return
    const returnedPeriods: string[] = Array.isArray(result?.periods) ? result.periods.map((item: unknown) => String(item)) : []
    availablePeriods.value = returnedPeriods
    if (!initialPeriodResolved && !dirty.value) {
      initialPeriodResolved = true
      const desired = pickPeriod(returnedPeriods, result?.period)
      if (desired && desired !== requested) {
        // 旧响应属于切换前的期间，不展示在新期间下，按新默认期间重新请求。
        period.value = desired
        data.value = null
        baseline.value = ''
        await load()
        return
      }
    }
    data.value = result
    baseline.value = valueSignature()
  } catch (e) {
    if (token !== loadSeq) return
    data.value = null
    baseline.value = ''
    error.value = e instanceof ApiError ? e.message : '加载失败'
  } finally {
    if (token === loadSeq) loading.value = false
  }
}

async function changePeriod(value: unknown) {
  const next = typeof value === 'string' ? value : ''
  if (!next || next === period.value) return
  if (!confirmDiscard('当前页面有尚未保存的修改，切换期间后将丢失，确定继续吗？')) return
  period.value = next
  pasteText.value = ''
  data.value = null
  baseline.value = ''
  await load()
}

/** 仅把粘贴内容解析进上方可编辑表格，不写数据库；用户核对后点“保存本期数据”才落库。 */
function parsePaste() {
  if (!data.value || !canEdit.value) return
  if (!pasteText.value.trim()) { ElMessage.warning('请先粘贴要解析的 Excel 内容'); return }
  const lines = pasteText.value.split(/\r?\n/).map((x) => x.trimEnd()).filter((x) => x.trim())
  const cols = data.value.columns
  let matched = 0
  for (const line of lines) {
    const parts = line.split(/\t|\s{2,}/)
    if (parts.length < cols.length + 1) continue
    const row = data.value.rows.find((r: any) => r.label === parts[0].trim() || r.code === parts[0].trim())
    if (!row) continue
    cols.forEach((c: any, i: number) => { row.values[c.code] = parts[i + 1].replace(/,/g, '').trim() })
    matched += 1
  }
  if (!matched) ElMessage.warning('没有匹配到行项目：请每行粘贴「行项目名称 + 各数值列」，列之间用 Tab 分隔')
  else { ElMessage.success('已将 ' + matched + ' 行粘贴内容填入上方表格，尚未保存，请核对后点击保存'); pasteText.value = '' }
}

async function save() {
  if (!data.value || !canEdit.value) return
  const requestedPeriod = period.value
  const submittedSignature = valueSignature()
  const token = loadSeq
  saving.value = true
  error.value = ''
  try {
    const rows = data.value.rows.map((r: any) => ({ code: r.code, label: r.label, values: { ...r.values } }))
    await api.saveManualInputValues(code, { period: requestedPeriod, rows })
    ElMessage.success('已保存 ' + requestedPeriod + ' 的独立期间版本')
    if (token !== loadSeq || requestedPeriod !== period.value) return
    baseline.value = submittedSignature
    if (valueSignature() !== submittedSignature) return
    await load()
  } catch (e) {
    if (requestedPeriod === period.value) error.value = e instanceof ApiError ? e.message : '保存失败'
  } finally {
    saving.value = false
  }
}

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(() => confirmDiscard('当前录入表有尚未保存的修改，离开后将丢失，确定离开吗？'))
onMounted(() => {
  window.addEventListener('beforeunload', handleBeforeUnload)
  void load()
})
onBeforeUnmount(() => window.removeEventListener('beforeunload', handleBeforeUnload))
</script>

<template>
  <div class="entry-page page-wrap">
    <button class="back-link" type="button" @click="router.push('/manual-inputs')"><el-icon><ArrowLeft /></el-icon>返回手工录入表入口</button>
    <div class="page-heading">
      <div>
        <div class="page-kicker">MANUAL INPUT</div>
        <h1 class="page-title">{{ data?.template?.name || '手工录入表' }}</h1>
        <p class="page-desc">{{ data?.template?.description }}</p>
      </div>
      <div class="period-box"><span>数据期间</span><el-date-picker :model-value="period" type="month" value-format="YYYY-MM" format="YYYY-MM" :clearable="false" style="width:140px" @update:model-value="changePeriod" /></div>
    </div>
    <div v-if="error" class="err">{{ error }}</div>
    <section v-if="!loading && data" class="surface-card entry-card">
      <div class="head">
        <h3>数据录入</h3>
        <span>期间 {{ period }} · {{ data.rows.length }} 行 · {{ data.columns.length }} 个数值列<b v-if="dirty" class="dirty-hint"> · 有未保存修改</b></span>
      </div>
      <div v-if="data.inheritedFromPeriod" class="period-note inherited">
        <strong>本期尚未保存，已自动沿用 {{ data.inheritedFromPeriod }} 的数据</strong>
        <span>下方显示的是上一期间已保存版本的延续副本，供本期取数。可直接修改；保存后会生成 {{ period }} 的独立版本，不会改动 {{ data.inheritedFromPeriod }}。</span>
      </div>
      <div v-else-if="!data.template?.builtin && !data.periodStored" class="period-note empty">
        <strong>{{ period }} 尚未保存数据</strong>
        <span>{{ data.template?.carryForward ? '此前没有可沿用的已保存期间，请手工录入或粘贴后保存。' : '该模板未启用“自动沿用上期数据”，请手工录入或粘贴后保存；如需下期自动带入，可在模板编辑中开启。' }}</span>
      </div>
      <div class="grid-wrap">
        <table>
          <thead><tr><th>{{ data.rowLabel || '行项目' }}</th><th v-for="c in data.columns" :key="c.code">{{ c.label }}</th></tr></thead>
          <tbody>
            <tr v-for="row in data.rows" :key="row.code">
              <td class="label-cell">{{ row.label }}</td>
              <td v-for="c in data.columns" :key="c.code"><input v-model="row.values[c.code]" :disabled="!canEdit" inputmode="decimal" placeholder="—" /></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="canEdit" class="paste-box">
        <div class="paste-head"><strong>批量粘贴（可选）</strong><span>从 Excel 复制「{{ data.rowLabel }} + 各数值列」，用 Tab 分隔。解析只把对应行填入上方输入框，尚未保存；请核对后点击右侧保存。</span></div>
        <textarea v-model="pasteText" rows="4" placeholder="每行：行项目名称 + 各数值列，列之间用 Tab 分隔"></textarea>
        <div class="actions">
          <span class="actions-hint">解析不写库 · 保存才生成本期版本</span>
          <el-button :disabled="!pasteText.trim()" @click="parsePaste">解析并填入上方表格</el-button>
          <el-button type="primary" :loading="saving" @click="save"><el-icon><DocumentChecked /></el-icon>保存 {{ period }} 数据</el-button>
        </div>
      </div>
      <p v-else class="viewer">只读账号可查看；编辑用户或管理员可手工填写、粘贴和保存。</p>
    </section>
    <section v-else-if="loading" class="surface-card entry-card">加载中…</section>
    <section v-else class="surface-card entry-card">暂时没有可展示的数据。<el-button size="small" @click="load()">重新加载</el-button></section>
  </div>
</template>

<style scoped>
.back-link{display:inline-flex;align-items:center;gap:4px;margin-bottom:9px;padding:0;color:#6c84a0;font-size:12px;background:transparent;border:0;cursor:pointer}.page-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:13px}.period-box{display:flex;align-items:center;gap:6px;color:#7189a4;font-size:11px;flex-shrink:0}.err{padding:9px 12px;margin-bottom:10px;color:#9f3d4a;background:#fff3f4;border:1px solid #f3c8ce;border-radius:7px}.entry-card{padding:16px 18px}.entry-card h3{margin:0;color:#2b4e72;font-size:14px}.head{display:flex;align-items:center;justify-content:space-between;margin-bottom:9px}.head span{color:#879cb4;font-size:11px}.period-note{display:flex;flex-direction:column;gap:3px;margin-bottom:10px;padding:10px 12px;border-radius:8px;line-height:1.65}.period-note strong{font-size:12px}.period-note span{font-size:11px}.period-note.inherited{color:#205d9b;background:#eef7ff;border:1px solid #c8e0f8}.period-note.inherited strong{color:#155291}.period-note.empty{color:#7d6743;background:#fffaef;border:1px solid #f0e0be}.period-note.empty strong{color:#75531b}.grid-wrap{max-height:470px;overflow:auto;border:1px solid #dee8f2;border-radius:7px}.entry-card table{width:100%;border-collapse:collapse;font-size:12px}.entry-card th{position:sticky;top:0;z-index:1;padding:8px 9px;text-align:left;color:#456583;background:#eef5fd;border-bottom:1px solid #d3e0ed}.entry-card td{padding:3px 6px;border-bottom:1px solid #e7eef6}.label-cell{color:#37536f;font-weight:550}.entry-card input{box-sizing:border-box;width:100%;padding:5px 6px;color:#254b72;font:inherit;font-family:var(--font-number);text-align:right;background:#fff;border:1px solid #dbe8f4;border-radius:4px}.entry-card input:disabled{color:#70869d;background:#f7fafd}.paste-box{margin-top:12px;padding:11px 12px;background:#f6faff;border:1px solid #dbe9f8;border-radius:8px}.paste-head{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 8px}.paste-head strong{color:#315d8e;font-size:12px}.paste-head span{color:#748da8;font-size:10.5px;line-height:1.7}.paste-box textarea{box-sizing:border-box;width:100%;margin-top:7px;padding:7px;color:#36536f;font:11px/1.7 var(--font-number);border:1px solid #d5e3f1;border-radius:5px;background:#fff}.actions{display:flex;align-items:center;justify-content:flex-end;gap:7px;margin-top:8px}.actions-hint{margin-right:auto;color:#8aa0b8;font-size:10px}.viewer{padding:16px;text-align:center;color:#8ba0b7;font-size:12px}.surface-card.entry-card{background:#fff}
.dirty-hint{color:#b26b1c;font-weight:600}
@media(max-width:780px){.page-heading{align-items:flex-start;flex-direction:column}.actions{align-items:flex-end;flex-wrap:wrap}.actions-hint{width:100%;margin-right:0}}
</style>
