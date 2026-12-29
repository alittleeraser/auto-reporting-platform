<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowLeft, ArrowUp, Delete, Plus } from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { currentPeriod } from '../format'

const route = useRoute()
const router = useRouter()
const workspaceId = computed(() => Number(route.query.ws))
const ledgerId = computed(() => (route.params.id ? Number(route.params.id) : null))
const isEdit = computed(() => !!ledgerId.value)
const loading = ref(true)
const saving = ref(false)
const previewing = ref(false)
const builtin = ref(false)
const error = ref('')
const options = ref<any>({ fields: [], formats: [], defaultColumns: [] })
const form = reactive<any>({ code: '', name: '', description: '', rules: { periodField: 'confirm_date' }, columns: [] as any[] })
const preview = ref<any>(null)
const period = ref(currentPeriod())

async function load() {
  try {
    options.value = await api.ledgerOptions()
    if (isEdit.value) {
      const ws = await api.workspace(workspaceId.value)
      const ledger = (ws.ledgers || []).find((x: any) => x.id === ledgerId.value)
      if (!ledger) throw new Error('递增台账不存在')
      builtin.value = !!ledger.builtin
      Object.assign(form, { code: ledger.code, name: ledger.name, description: ledger.description, rules: ledger.rules || { periodField: 'confirm_date' }, columns: JSON.parse(JSON.stringify(ledger.columns || [])) })
    } else form.columns = JSON.parse(JSON.stringify(options.value.defaultColumns || []))
  } catch (e) { error.value = e instanceof ApiError ? e.message : (e as Error).message } finally { loading.value = false }
}
function addColumn() { form.columns.push({ code: `col_${form.columns.length + 1}`, header: '新列', type: 'formula', expression: '', format: 'number2', width: 140 }) }
function removeColumn(i: number) { form.columns.splice(i, 1) }
function moveColumn(i: number, delta: number) { const j = i + delta; if (j < 0 || j >= form.columns.length) return; const [x] = form.columns.splice(i, 1); form.columns.splice(j, 0, x) }
function payload() { return { code: form.code, name: form.name, description: form.description, rules: { ...form.rules }, columns: form.columns.map((c: any) => ({ ...c })) } }
async function save() {
  saving.value = true; error.value = ''
  try {
    if (isEdit.value) await api.updateLedger(ledgerId.value!, payload())
    else { const r = await api.createLedger(workspaceId.value, payload()); await router.replace({ path: `/ledgers/${r.ledger.id}/edit`, query: { ws: workspaceId.value } }) }
    ElMessage.success('递增台账定义已保存'); await load()
  } catch (e) { error.value = e instanceof ApiError ? e.message : '保存失败'; ElMessage.error(error.value) } finally { saving.value = false }
}
async function runPreview() {
  if (!isEdit.value) { ElMessage.warning('请先保存台账定义再预览'); return }
  previewing.value = true; error.value = ''
  try { preview.value = await api.ledgerPreview(ledgerId.value!, period.value) } catch (e) { error.value = e instanceof ApiError ? e.message : '预览失败' } finally { previewing.value = false }
}
async function remove() {
  try { await ElMessageBox.confirm('确认删除这个递增台账定义？不会删除全局发票数据。', '删除确认', { type: 'warning' }); await api.deleteLedger(ledgerId.value!); ElMessage.success('已删除'); router.push({ path: '/workspaces' }) } catch (e: any) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e instanceof ApiError ? e.message : '删除失败') }
}
function fieldFormat(field: string) { return options.value.fields?.find((x: any) => x.code === field)?.format || 'number2' }
function chooseField(col: any) { col.format = fieldFormat(col.field) }
onMounted(load)
</script>

<template>
  <div class="ledger-editor page-wrap">
    <button class="back-link" type="button" @click="router.push('/workspaces')"><el-icon><ArrowLeft /></el-icon>返回项目工作区</button>
    <div class="page-heading"><div><div class="page-kicker">GROWING LEDGER DEFINITION</div><h1 class="page-title">{{ isEdit ? '编辑递增台账' : '新建递增台账' }}</h1><p class="page-desc">与固定网格表样并列的输出资产：在这里定义表头、每列取值和每月新增行规则；保存后生成完整上报表工作簿。</p></div></div>
    <div v-if="error" class="ledger-error">{{ error }}</div>
    <div v-if="loading" class="surface-card ledger-panel">加载中…</div>
    <template v-else>
      <div v-if="builtin" class="ledger-error builtin-note">这是原表格式递增台账：为了保证导出的工作簿与《经济运行分析在建项目产值-开票-收款信息统计表》的版式和累计口径一致，版式模板和完整上报生成器由专用代码维护；这里可以编辑台账名称和说明。需要自由修改表头、列公式和新增行规则，请使用同一工作区下“业主收款明细台账（可编辑）”。</div>
      <section class="surface-card ledger-panel">
        <h3>一、台账基本信息</h3>
        <div class="ledger-form-grid"><label>台账编码<input v-model="form.code" :disabled="isEdit" placeholder="例如 monthly_collection_ledger" /></label><label>台账名称<input v-model="form.name" placeholder="显示在工作区卡片和导出文件标题" /></label></div>
        <label class="full-label">说明<textarea v-model="form.description" rows="2"></textarea></label>
      </section>
      <section v-if="!builtin" class="surface-card ledger-panel">
        <h3>二、新增行规则</h3>
        <div class="rule-row"><label>数据来源<select disabled><option>收业主款台账（全局，每张发票一行）</option></select></label><label>归属月份字段<select v-model="form.rules.periodField"><option value="confirm_date">确认日期</option><option value="receipt_date">收款日期</option></select></label></div>
        <div class="rule-summary"><strong>行生成规则</strong><p>每张符合条件的发票生成一行，按台账序号 <code>seq</code> 升序。生成“完整上报版”时从项目开始生成到报表期末；新增发票进入台账后，下一次生成自动接到历史后面。累计余额类列用 PREV("列编码") 或 RUNSUM("列编码") 定义，不把历史结果复制到数据库。</p></div>
      </section>
      <section v-if="!builtin" class="surface-card ledger-panel">
        <div class="panel-head"><div><h3>三、表头与列定义</h3><p>每列可以是来源字段、公式或常量。列编码供公式引用；表头就是导出工作簿的列标题。</p></div><button class="add-col" type="button" @click="addColumn"><el-icon><Plus /></el-icon>添加列</button></div>
        <div class="column-head"><span>#</span><span>列编码</span><span>表头名称</span><span>取值方式</span><span>字段 / 公式 / 常量</span><span>格式</span><span>宽度</span><span>顺序</span></div>
        <div v-for="(col, i) in form.columns" :key="i" class="column-row">
          <span class="col-index">{{ i + 1 }}</span>
          <input v-model="col.code" class="mono-input" placeholder="col_code" /><input v-model="col.header" placeholder="导出表头" />
          <select v-model="col.type"><option value="field">来源字段</option><option value="formula">公式</option><option value="constant">常量</option></select>
          <select v-if="col.type === 'field'" v-model="col.field" @change="chooseField(col)"><option v-for="f in options.fields" :key="f.code" :value="f.code">{{ f.label }}（{{ f.code }}）</option></select>
          <textarea v-else-if="col.type === 'formula'" v-model="col.expression" rows="2" placeholder='例如 ROUND({{gross_rub}} * {{confirm_rate_frozen}}, 2) 或 PREV("balance") + {{amount}}'></textarea>
          <input v-else v-model="col.value" placeholder="常量值" />
          <select v-model="col.format"><option v-for="f in options.formats" :key="f.value" :value="f.value">{{ f.label }}</option></select>
          <input v-model.number="col.width" type="number" min="60" max="360" />
          <div class="col-actions"><button type="button" title="上移" @click="moveColumn(i, -1)"><el-icon><ArrowUp /></el-icon></button><button type="button" title="下移" @click="moveColumn(i, 1)"><el-icon><ArrowDown /></el-icon></button><button type="button" title="删除列" @click="removeColumn(i)"><el-icon><Delete /></el-icon></button></div>
        </div>
        <div class="formula-help"><strong>公式可用写法</strong><p><code>&#123;&#123;列编码&#125;&#125;</code> 引用任意来源数值字段或前面已定义的数值列；<code>PREV("列编码")</code> 取上一输出行的值（首行按 0）；<code>RUNSUM("列编码")</code> 取该列截至当前行的累计值；支持四则、ROUND/ABS/IF/MAX/MIN/safe_divide。</p><pre v-pre>balance = PREV("balance") + {{gross_cny}} - {{received_cny}}
ratio = RUNSUM("received_cny") / RUNSUM("gross_cny")
fixed = ROUND({{gross_cny}} * 0.9, 2)</pre></div>
      </section>
      <div class="ledger-actions"><el-button type="primary" :loading="saving" @click="save">{{ builtin ? '保存名称和说明' : '保存台账定义' }}</el-button><el-button v-if="isEdit && !builtin" :loading="previewing" @click="runPreview">预览前 50 行</el-button><el-button v-if="isEdit && form.code" tag="a" :href="api.ledgerReportUrl(ledgerId!)">导出 Excel</el-button><el-button v-if="isEdit && !builtin" type="danger" plain @click="remove">删除定义</el-button></div>
      <section v-if="preview" class="surface-card ledger-panel preview-panel"><h3>预览 · 共 {{ preview.total }} 行</h3><div class="preview-scroll"><table><thead><tr><th v-for="c in preview.columns" :key="c.code">{{ c.header }}</th></tr></thead><tbody><tr v-for="(row, i) in preview.rows" :key="i"><td v-for="c in preview.columns" :key="c.code">{{ row[c.code] ?? '' }}</td></tr></tbody></table></div></section>
    </template>
  </div>
</template>

<style scoped>
.ledger-editor{max-width:1500px;margin:0 auto}.back-link{display:inline-flex;align-items:center;gap:4px;margin-bottom:10px;padding:0;color:#6c84a0;font-size:12px;background:transparent;border:0}.ledger-editor .page-title{margin:5px 0}.ledger-error{margin-bottom:10px;padding:10px 13px;color:#9d3f4b;background:#fff3f4;border:1px solid #f3c8ce;border-radius:7px;font-size:12px}.ledger-panel{padding:16px 18px;margin-bottom:12px}.ledger-panel h3{margin:0 0 12px;color:#294c70;font-size:14px}.ledger-panel p{margin:4px 0 0;color:#7f93aa;font-size:11px;line-height:1.7}.ledger-form-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.ledger-panel label{display:flex;flex-direction:column;gap:5px;color:#617b97;font-size:11px}.ledger-panel input,.ledger-panel select,.ledger-panel textarea{box-sizing:border-box;width:100%;padding:7px 8px;color:#2f4c6b;font:inherit;font-size:12px;background:#fff;border:1px solid #d8e4f0;border-radius:6px}.full-label{margin-top:11px}.rule-row{display:grid;grid-template-columns:1fr 1fr;gap:12px}.rule-summary{margin-top:12px;padding:10px 12px;background:#f5f9ff;border:1px solid #dbe9f8;border-radius:7px}.rule-summary strong{color:#315b89;font-size:11px}.rule-summary p{font-size:11.5px}.rule-summary code,.formula-help code{font-family:var(--font-number);font-size:10px;color:#245eaa}.panel-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}.add-col{display:inline-flex;align-items:center;gap:3px;padding:7px 11px;color:#fff;font-size:11px;background:#2e7be6;border:0;border-radius:6px}.column-head,.column-row{display:grid;grid-template-columns:26px 125px 150px 90px minmax(220px,1fr) 92px 58px 82px;gap:6px;align-items:start;margin-top:6px}.column-head{padding:0 4px;color:#8095ad;font-size:10px}.column-row{padding:7px 4px;background:#f8fbff;border:1px solid #e1ebf6;border-radius:7px}.column-row textarea{min-height:48px;resize:vertical;font-family:var(--font-number);font-size:11px}.col-index{padding-top:8px;color:#849ab1;font-size:11px;text-align:center}.mono-input{font-family:var(--font-number);font-size:11px}.col-actions{display:flex;gap:2px}.col-actions button{display:inline-flex;align-items:center;justify-content:center;width:24px;height:29px;padding:0;color:#6d88a6;background:#fff;border:1px solid #dbe7f3;border-radius:4px}.col-actions button:hover{color:#1e66c8;border-color:#a8cbf6}.formula-help{margin-top:12px;padding:10px 12px;background:#fffbf2;border:1px solid #f0dfbd;border-radius:7px}.formula-help strong{color:#8a6426;font-size:11px}.formula-help pre{margin:7px 0 0;padding:8px;color:#5f552f;font-size:10.5px;line-height:1.7;white-space:pre-wrap;background:rgba(255,255,255,.65);border-radius:5px}.ledger-actions{display:flex;gap:7px;flex-wrap:wrap;margin:14px 0}.preview-scroll{max-height:480px;overflow:auto}.preview-panel table{border-collapse:collapse;width:max-content;min-width:100%;font-size:10.5px}.preview-panel th,.preview-panel td{padding:6px 8px;text-align:left;white-space:nowrap;border:1px solid #dce6f0}.preview-panel th{position:sticky;top:0;color:#2c537d;background:#eaf3fc}.preview-panel tr:nth-child(even) td{background:#f8fbff}@media(max-width:1100px){.column-head{display:none}.column-row{grid-template-columns:1fr 1fr;padding:10px}.col-index{padding-top:0;text-align:left}.col-actions{grid-column:span 2}}
</style>
