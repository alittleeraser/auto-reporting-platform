<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, ApiError } from '../api'
import { auth, can } from '../auth'

const route = useRoute(); const router = useRouter()
const activeTab = ref(String(route.query.tab || 'connect'))
const currentUsername = computed(() => String(auth.state.user?.username || ''))
const isAdmin = computed(() => auth.state.user?.role === 'admin')
const canUseMcp = computed(() => can(auth.state.user?.role, 'useMcp'))
const overview = ref<any>({ scopes: [], tools: { read: [], preview: [], propose: [], write: [] }, skills: [], toolCount: 0, toolCounts: {} })
const overviewLoading = ref(true)
const overviewLoaded = ref(false)
const overviewError = ref('')
const accessMode = ref<'guided' | 'manual'>('guided')
const skills = ref<any[]>([]); const skillsLoading = ref(false); const skillsLoaded = ref(false); const skillsError = ref('')
const tokens = ref<any[]>([]); const tokensLoading = ref(false); const tokensError = ref('')
const proposals = ref<any[]>([]); const proposalsLoading = ref(false); const proposalsError = ref('')
const audit = ref<any[]>([]); const auditLoading = ref(false); const auditError = ref('')
let proposalsSeq = 0
let auditSeq = 0
const statusFilter = ref('pending'); const auditTool = ref(''); const highlightProposal = ref(String(route.query.proposal || ''))
const endpoint = computed(() => `${window.location.origin}${overview.value.endpoint || '/mcp'}`)
function countTools(kind: 'read' | 'preview' | 'propose' | 'write'): number {
  const group = overview.value?.tools?.[kind]
  return Array.isArray(group) ? group.length : 0
}
const overviewToolCount = computed(() => {
  if (!overviewLoaded.value || overviewError.value) return '—'
  const declared = Number(overview.value.toolCount)
  if (Number.isFinite(declared) && declared > 0) return String(declared)
  return String(countTools('read') + countTools('preview') + countTools('propose') + countTools('write'))
})
const skillsCountText = computed(() => (skillsLoaded.value && !skillsError.value ? String(skills.value.length) : '—'))
const contractVersionText = computed(() => (overviewLoaded.value && !overviewError.value ? String(overview.value.contractVersion || '—') : '—'))
function overviewCount(kind: 'read' | 'preview' | 'propose' | 'write'): string {
  if (!overviewLoaded.value || overviewError.value) return '—'
  return String(countTools(kind))
}
const tokenForm = reactive<any>({ name: '', scopes: ['read', 'propose'], expiresInDays: 30 })
const createdToken = ref<any>(null); const creating = ref(false); const actingId = ref('')
const sample = computed(() => JSON.stringify({ mcpServers: { 'report-platform': { type: 'http', url: endpoint.value, headers: { Authorization: 'Bearer <在下方创建的个人访问令牌>' } } } }, null, 2))
const autoPrompt = computed(() => [
  '你是我的客户端接入代理。请在你的能力范围内，自主完成“自动填报平台”的 MCP 接入和只读验证。不要让我理解 MCP、令牌、请求头或配置格式；除必要的登录或客户端安全确认外，由你完成全部操作，最后只用平常话告诉我结果。',
  '',
  '【平台信息】',
  `- 平台网页：${window.location.origin}`,
  `- 健康检查：${window.location.origin}/api/health`,
  `- MCP 地址：${endpoint.value}`,
  `- 治理页面：${window.location.origin}/mcp-access`,
  '- 传输：MCP Streamable HTTP，无状态 JSON 响应；认证请求头为 Authorization: Bearer <访问令牌>。',
  '- 本次只完成“接入自检”，不要创建业务数据、不要提交业务提案、不要调用任何直接写工具。',
  '',
  '【一、自己发现并配置你所在客户端的 MCP 连接】',
  '1. 检查你自己当前可用的工具、文档、配置和插件机制，确定如何为当前客户端或当前用户添加一个 MCP Server。使用名为 report-platform 的独立连接；若已有同名连接先核对是否为该平台，不要重复冲突配置。',
  '2. 仅修改你有明确权限修改的客户端配置或凭据。不要读取或修改无关用户数据，不要关闭安全校验，不要修改平台代码、数据库或业务数据。',
  '3. 客户端支持 Streamable HTTP 时，直接配置上述 MCP 地址。令牌只能放在客户端安全凭据存储、环境引用或仅当前用户可读的私有配置中；绝不能写入聊天正文、提示词、普通项目文件、代码仓库、截图、命令输出或最终答复，也不要向我复述。',
  '4. 保存配置后，如果客户端需要重载、重启或新会话才能加载工具，先完成配置；若当前对话无法继续，只留下简短恢复指令，例如“接入配置已保存，请在新对话发送：继续完成 report-platform 接入验证”。不要让我重复理解技术过程。',
  '',
  '【二、自己取得最小权限的访问令牌】',
  '1. 先检查是否已有我本人此前保存的有效令牌；有则复用，不要重复签发。',
  '2. 没有可用令牌时，用你被授权的浏览器或客户端能力打开治理页面的“接入与令牌”。如果浏览器已经登录我的本人账号，直接由你完成后续操作。如果需要我登录，只暂停一次，用平常话请我在浏览器登录自动填报平台；绝对不要向我索要密码、验证码、访问令牌或 API Key。',
  '3. 确认平台映射的是我本人账号。只有管理员或编辑用户能创建令牌；如果是只读查看用户，不要借用、复制或冒充别人的身份或管理员令牌，只需告诉我需要管理员为我的账号开通编辑权限。',
  '4. 自己创建一个个人令牌：用途名称如“本地AI自动接入-当前日期”；有效期默认30天；作用域只保留 read 和 propose，不要勾选 write。点击生成后，令牌明文只显示一次，立刻把它放进客户端的安全凭据并用于正在建立的连接。完成转移后不要在聊天或最终答复中回显。不得绕过登录、权限、CSRF 或客户端安全策略；无法通过浏览器操作时，只走平台明确提供的安全官方接口。',
  '',
  '【三、连接后的强制只读取证】',
  '只有你真正能在当前客户端调用平台 MCP 工具，才算接入成功。依次完成：',
  '1. 确认工具列表出现平台工具（名称可能带客户端前缀）。默认 read + propose 下应能看到只读的 platform_catalog、list_skills、read_skill、guided_source_catalog、read_fixed_template_draft，试算 preview_fixed_template_revision，以及提案 propose_guided_fixed_template、propose_workspace_creation、propose_fixed_template_format_revision、propose_fixed_template_formula_revision。不应看到 create_*/save_*/import_* 等直接写工具，这是正确的最小权限，不要尝试绕过。',
  '2. 读取平台 Skills：客户端支持 resources 时读取 skill://core、skill://workspace_and_approval、skill://draft_revision；不支持则调用 read_skill 读取同名 Skill。然后调用 resources/list 发现官方公开契约：reference://mcp-reference（完整字段/样式/公式参考）、reference://capabilities（机器可读能力）、schema://fixed-template-draft、schema://guided-fixed-template-proposal、schema://format-revision-operations、schema://formula-revision-operations、examples://… 官方示例。它们与 Skills 一样只需本人 MCP 令牌，不需要我的源码、仓库路径或额外文件。guided_source_catalog 也会直接返回 contractVersion、capabilities、contractResources。',
  '3. 调用 platform_catalog，确认映射到我本人账号并取得可见工作区名称和岗位角色；调用 guided_source_catalog 做一次只读元数据检查（报告期间用当前期间或界面可确定的最近期间），确认能取到真实目录即可，不要输出大段原始 JSON。',
  '4. 本次不要提交提案、不要调用确认或令牌管理/审计/用户管理工具；那些确认与治理接口本来就不是 MCP 工具。',
  '',
  '【四、遇到问题】',
  '- 看不到工具：判断是未配置、未重载还是凭证无效，按你的客户端机制修正；令牌失效返回401时，通过上述本人登录的治理页面重新取得最小权限令牌并更新安全凭据，不显示任何令牌。',
  '- 返回403或MCP_SCOPE_REQUIRED：说明是账号角色或令牌作用域不足，不提权、不换用别人的凭据。',
  '- 客户端明确禁止AI修改自身 MCP 配置：不要假装成功，不要给我冗长的技术教程；只需告诉我“当前客户端限制自动配置，需要管理员协助启用 report-platform 连接”和已经完成的步骤。',
  '',
  '【五、最后只向我报告】',
  '成功后用非技术语言简短说明：已连接自动填报平台；当前平台显示名/角色；可见的工作区名称；已加载只读、试算和提案能力；令牌已安全保存（不显示内容）；没有修改任何业务数据；我现在可以直接开始提出业务目标。',
  '如果尚未成功，只说明唯一需要我做的动作或唯一阻塞点。不要声称已经创建、确认、发布或修改任何平台内容，除非工具真实返回了对应结果。'
].join('\n'))
const styleNames: Record<string, string> = { bold: '粗体', italic: '斜体', underline: '下划线', align: '水平对齐', valign: '垂直对齐', fontSize: '字号', color: '文字颜色', bg: '背景色', borderColor: '边框颜色', borders: '边框' }
function styleText(style: any) { if(!style || !Object.keys(style).length) return '无样式'; return Object.entries(style).map(([k,v])=>`${styleNames[k]||k} ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`).join(' · ') }
function variableText(v: any) { return v ? `${v.name}：${v.expression}（${v.format}）` : '未定义' }
function mergeText(m: any) { return `R${Number(m.r1)+1}C${Number(m.c1)+1} – R${Number(m.r2)+1}C${Number(m.c2)+1}` }

const statusLabel: Record<string, string> = { pending: '待确认', confirmed: '已确认执行', rejected: '已拒绝', expired: '已过期', failed: '执行失败' }
const scopeLabels: Record<string, string> = { read: 'read · 只读', propose: 'propose · 提案', write: 'write · 直接写入' }

function errText(e: unknown, fallback = '操作失败') { return e instanceof ApiError ? e.message : fallback }
async function loadOverview() {
  overviewLoading.value = true
  overviewError.value = ''
  try {
    overview.value = await api.mcpOverview()
    overviewLoaded.value = true
  } catch (e) {
    overviewLoaded.value = false
    overviewError.value = errText(e, '读取 MCP 接入信息失败')
  } finally {
    overviewLoading.value = false
  }
}
async function loadSkills() {
  skillsLoading.value = true
  skillsError.value = ''
  try {
    skills.value = (await api.mcpSkills()).items
    skillsLoaded.value = true
  } catch (e) {
    skillsLoaded.value = false
    skills.value = []
    skillsError.value = errText(e, '读取 Skills 失败')
  } finally {
    skillsLoading.value = false
  }
}
async function loadTokens() {
  tokensLoading.value = true
  tokensError.value = ''
  try {
    tokens.value = (await api.mcpTokens()).items
  } catch (e) {
    tokens.value = []
    tokensError.value = errText(e, '读取令牌失败')
  } finally {
    tokensLoading.value = false
  }
}
async function loadProposals() {
  const seq = ++proposalsSeq
  const requestedStatus = statusFilter.value
  proposalsLoading.value = true
  proposalsError.value = ''
  proposals.value = []
  try {
    const items = (await api.mcpProposals(requestedStatus)).items
    if (seq !== proposalsSeq) return
    proposals.value = items
    await nextTick()
    if (seq !== proposalsSeq) return
    if (highlightProposal.value) document.getElementById('proposal-' + highlightProposal.value)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  } catch (e) {
    if (seq !== proposalsSeq) return
    proposals.value = []
    proposalsError.value = errText(e, '读取审批列表失败')
  } finally {
    if (seq === proposalsSeq) proposalsLoading.value = false
  }
}
async function loadAudit() {
  const seq = ++auditSeq
  const requestedTool = auditTool.value
  auditLoading.value = true
  auditError.value = ''
  audit.value = []
  try {
    const items = (await api.mcpAudit(requestedTool)).items
    if (seq !== auditSeq) return
    audit.value = items
  } catch (e) {
    if (seq !== auditSeq) return
    audit.value = []
    auditError.value = errText(e, '读取调用审计失败')
  } finally {
    if (seq === auditSeq) auditLoading.value = false
  }
}
async function copyText(text: string, message = '已复制') { try { await navigator.clipboard.writeText(text); ElMessage.success(message) } catch { ElMessage.warning('浏览器未允许剪贴板访问，请手动选择复制。') } }
function clearCreatedToken() { createdToken.value = null }
async function copyToken() {
  const secret = createdToken.value?.secret
  if (!secret) return
  try {
    await navigator.clipboard.writeText(secret)
    ElMessage.success('访问令牌已复制到剪贴板')
    clearCreatedToken()
  } catch {
    ElMessage.warning('浏览器未允许剪贴板访问，请手动选择复制。')
  }
}
function switchTab(next: string) {
  if (next !== activeTab.value) clearCreatedToken()
  activeTab.value = next
}
function setAccessMode(mode: 'guided' | 'manual') {
  if (mode !== accessMode.value) clearCreatedToken()
  accessMode.value = mode
}
async function createToken() {
  if (!tokenForm.name.trim()) { ElMessage.warning('请填写令牌用途名称'); return }
  if (tokenForm.scopes.includes('write')) {
    try { await ElMessageBox.confirm('write 令牌可让外部 Harness 立即创建数据集、写入或覆盖事实行/手工值，不经过平台审批。仅授予你信任的客户端，优先使用只读+提案令牌。确定同时授予 write？', '高风险作用域确认', { type: 'warning', confirmButtonText: '我知道风险，授予 write', cancelButtonText: '取消' }) } catch { return }
  }
  creating.value = true
  try { const r = await api.mcpCreateToken({ name: tokenForm.name.trim(), scopes: tokenForm.scopes, expiresInDays: tokenForm.expiresInDays }); createdToken.value = r; tokenForm.name = ''; await loadTokens(); ElMessage.success('访问令牌已创建，明文只显示这一次') } catch (e) { ElMessage.error(errText(e, '创建令牌失败')) } finally { creating.value = false }
}
async function revokeToken(t: any) {
  try { await ElMessageBox.confirm(`撤销后，使用令牌“${t.name}”（${t.prefix}…）的 Harness 将立即无法访问。`, '撤销 MCP 令牌', { type: 'warning', confirmButtonText: '确认撤销', cancelButtonText: '保留' }) } catch { return }
  try { await api.mcpRevokeToken(t.id); ElMessage.success('令牌已撤销'); await Promise.all([loadTokens(), loadAudit()]) } catch (e) { ElMessage.error(errText(e, '撤销失败')) }
}
function canConfirm(p: any) { return p.status === 'pending' && (isAdmin.value || (p.username === currentUsername.value && p.action !== 'create_workspace')) }
async function confirmProposal(p: any) {
  const what = p.action === 'create_workspace' ? '创建工作区' : p.action === 'revise_fixed_template_draft' ? '保存固定表样草稿的新修订（不发布）' : '创建固定表样草稿（不发布）'
  try { await ElMessageBox.confirm(`你已核对提案“${p.title}”的完整预览与口径。确认后平台将以你的账号执行：${what}。外部 MCP 客户端无法代你确认。`, '人工审批确认', { type: 'warning', confirmButtonText: '确认执行', cancelButtonText: '再看看' }) } catch { return }
  actingId.value = p.id
  try { const r = (await api.mcpConfirmProposal(p.id)).proposal; ElMessage.success(r.execution?.status === 'workspace_created' ? '工作区已创建' : r.execution?.status === 'draft_revised' ? `已保存草稿修订 r${r.execution.draftRevision}` : '已创建固定表样草稿'); statusFilter.value = ''; await Promise.all([loadProposals(), loadAudit()]) } catch (e) { ElMessage.error(errText(e, '确认执行失败')); await loadProposals() } finally { actingId.value = '' }
}
async function rejectProposal(p: any) {
  try { await ElMessageBox.confirm(`拒绝提案“${p.title}”？不会创建任何草稿或工作区。`, '拒绝提案', { type: 'warning', confirmButtonText: '拒绝，不写入', cancelButtonText: '返回' }) } catch { return }
  actingId.value = p.id
  try { await api.mcpRejectProposal(p.id); ElMessage.success('已拒绝，未发生任何业务写入'); statusFilter.value = ''; await Promise.all([loadProposals(), loadAudit()]) } catch (e) { ElMessage.error(errText(e, '拒绝失败')) } finally { actingId.value = '' }
}
function openDraft(p: any) { if (p.execution?.editUrl) router.push(p.execution.editUrl) }
function previewValues(p: any): Array<[string, any]> { return Object.entries(p.preview?.values || {}) }
function pretty(v: any) { return JSON.stringify(v, null, 2) }
function fmtDate(v:any): string { return v ? new Date(v).toLocaleString('zh-CN',{hour12:false}) : '—' }
function fmtDay(v:any): string { return v ? new Date(v).toLocaleDateString() : '—' }
watch(statusFilter, loadProposals)
watch(auditTool, loadAudit)
watch(activeTab, (value) => { if (value !== 'connect') clearCreatedToken() })
watch(accessMode, clearCreatedToken)
onMounted(async () => {
  if (!canUseMcp.value) {
    overviewLoading.value = false
    skillsLoading.value = false
    tokensLoading.value = false
    proposalsLoading.value = false
    auditLoading.value = false
    return
  }
  await loadOverview()
  loadSkills()
  loadTokens()
  loadProposals()
  loadAudit()
})
onBeforeUnmount(clearCreatedToken)
</script>

<template>
  <div class="mcp-page page-wrap">
    <div class="page-heading">
      <div>
        <div class="page-kicker">EXTERNAL MCP · HUMAN-IN-THE-LOOP</div>
        <h1 class="page-title">MCP 接入与治理</h1>
        <p class="page-desc">将平台业务能力接入你的 AI Harness。模型与会话由 Harness 负责，平台提供业务目录、受控取数、试算、人工审批与调用审计。</p>
      </div>
      <div v-if="canUseMcp" class="mcp-pills"><span>MCP {{ overviewToolCount }} tools</span><span>{{ skillsCountText }} Skills</span><span>公开契约 v{{ contractVersionText }}</span><span>默认 read + propose</span></div>
    </div>

    <div v-if="!canUseMcp" class="surface-card mcp-empty mcp-denied">当前账号为只读查看用户，MCP 接入与治理仅对管理员和业务编辑开放。如需接入，请联系管理员调整角色。</div>
    <template v-if="canUseMcp">
    <div class="mcp-tabs">
      <button v-for="tab in [['connect','接入与令牌'],['approvals','审批中心'],['audit','调用审计'],['skills','Skills 与契约']]" :key="tab[0]" type="button" :class="{active:activeTab===tab[0]}" @click="switchTab(tab[0])">
        <span v-if="tab[0]==='approvals' && proposals.some((p:any)=>p.status==='pending')" class="tab-dot"></span>{{ tab[1] }}<small v-if="tab[0]==='approvals' && statusFilter==='pending' && proposals.length"> {{ proposals.length }}</small>
      </button>
    </div>

    <template v-if="activeTab==='connect'">
      <!-- 接入方式：普通用户默认走自接入提示词；技术人员可切到手动配置 -->
      <div class="mode-picker">
        <button type="button" class="mode-card" :class="{active:accessMode==='guided'}" @click="setAccessMode('guided')"><span class="mode-icon">✦</span><div><strong>让本地 AI 帮我连接</strong><small>推荐给普通用户 · 复制一句话，剩下的交给 AI</small></div><em>最简单</em></button>
        <button type="button" class="mode-card" :class="{active:accessMode==='manual'}" @click="setAccessMode('manual')"><span class="mode-icon code">{ }</span><div><strong>手动连接</strong><small>给技术人员 · MCP 地址、令牌和协议参数</small></div></button>
      </div>

      <div v-if="overviewError" class="mcp-error">接入能力概览加载失败：{{ overviewError }}。<el-button text size="small" @click="loadOverview">重试</el-button></div>
      <div v-else-if="overviewLoading && !overviewLoaded" class="mcp-loading">正在加载 MCP 接入能力…</div>

      <template v-if="accessMode==='guided'">
        <section class="surface-card guided-connect">
          <div class="guided-main">
            <span class="recommend-badge">普通用户推荐</span>
            <h2>不懂 MCP，也能让 AI 自己接好</h2>
            <p>复制下面这段提示词，粘贴给你正在使用的本地 AI 助手或 Agent。它会自己寻找 MCP 配置方式、使用你的本人账号创建最小权限令牌、连接并验证。你不需要复制地址或理解令牌。</p>
            <el-button class="copy-prompt-btn" type="primary" size="large" @click="copyText(autoPrompt, '自动接入提示词已复制，请粘贴到你的本地 AI 对话中')">复制自动接入提示词</el-button>
            <small class="guard-note">提示词不包含任何令牌。令牌由 AI 在你的客户端中安全创建和保存，不会要求你粘贴到聊天里。</small>
          </div>
          <div class="guided-flow">
            <div><span>1</span><div><strong>复制提示词</strong><small>点击左侧按钮，打开你的本地 AI Agent 或 Harness 新建一个空白对话。</small></div></div>
            <div><span>2</span><div><strong>粘贴并发送</strong><small>AI 会自行尝试配置当前客户端。如果平台未登录，它只会请你在浏览器完成登录。</small></div></div>
            <div><span>3</span><div><strong>等 AI 回报完成</strong><small>它会验证只读能力并告诉你已连接。之后直接向它描述任务即可；真正修改表样前仍由你在审批中心确认。</small></div></div>
          </div>
          <details class="prompt-preview"><summary>查看提示词内容（会告诉 AI 做什么）</summary><pre>{{ autoPrompt }}</pre></details>
          <p class="guided-footnote">适用前提：你的本地 AI 客户端支持 MCP，并允许 AI 按你的授权添加连接或修改自身配置。若客户端禁止自动配置，AI 会直接告诉你需要管理员协助，不会让你照着技术步骤操作。</p>
        </section>
      </template>

      <template v-else>
        <section class="surface-card access-card">
          <div class="card-intro"><span class="card-no">1</span><div><h2>连接外部 MCP 客户端</h2><p>在 Harness 中登记下面的 MCP 地址，并使用个人访问令牌认证。协议采用 Streamable HTTP，返回无状态 JSON 响应。</p></div></div>
          <div class="connect-grid">
            <div class="field-block"><label>MCP 协议地址</label><div class="copy-field"><code>{{ endpoint }}</code><el-button size="small" @click="copyText(endpoint, 'MCP 地址已复制')">复制地址</el-button></div></div>
            <div class="field-block"><label>认证请求头</label><div class="copy-field"><code>Authorization: Bearer &lt;个人访问令牌&gt;</code></div></div>
          </div>
          <details class="sample-box"><summary>查看通用 MCP 客户端配置示例</summary><pre>{{ sample }}</pre></details>
          <div class="protocol-notes"><span>POST /mcp · JSON-RPC</span><span>DELETE /mcp · 结束通知</span><span>resources · skill://名称</span><span>令牌请存入 Harness 凭据存储，不要写进提示词</span></div>
        </section>
        <div class="access-grid">
          <section class="surface-card create-token">
            <div class="card-intro"><span class="card-no">2</span><div><h2>创建个人访问令牌</h2><p>明文只显示一次，平台仅保存哈希。令牌继承你的角色与工作区权限。</p></div></div>
            <div class="token-form-grid"><label class="field-label">用途名称<input v-model="tokenForm.name" maxlength="80" placeholder="例如：财务分析 Harness" /></label><label class="field-label">有效期<select v-model.number="tokenForm.expiresInDays"><option :value="7">7 天</option><option :value="30">30 天（推荐）</option><option :value="90">90 天</option><option :value="365">365 天</option></select></label></div>
            <div class="field-label scope-title">作用域 <small>read 始终包含；write 默认关闭</small></div>
            <div class="scope-picker"><label class="scope-option locked"><input type="checkbox" checked disabled /><span><strong>read</strong><small>只读目录与 Skills</small></span></label><label class="scope-option" :class="{active:tokenForm.scopes.includes('propose')}"><input v-model="tokenForm.scopes" type="checkbox" value="propose" /><span><strong>propose</strong><small>试算与待审批提案</small></span></label><label class="scope-option write" :class="{active:tokenForm.scopes.includes('write')}"><input v-model="tokenForm.scopes" type="checkbox" value="write" /><span><strong>write</strong><small>直接写入业务数据</small></span></label></div>
            <p class="scope-help" :class="{danger:tokenForm.scopes.includes('write')}">{{ tokenForm.scopes.includes('write') ? 'write 会让外部客户端立即创建或覆盖业务数据，不经过平台审批。请只授予你信任的客户端。' : 'read + propose 可读取草稿、试算差异并提交待审批修订，不会直接修改或发布表样。' }}</p>
            <el-button class="create-button" type="primary" :loading="creating" @click="createToken">生成访问令牌</el-button>
          </section>
          <aside class="surface-card guide-card"><h2>技术人员接入流程</h2><ol class="guide-steps"><li><span>1</span><div><strong>创建最小权限令牌</strong><small>默认只读 + 试算/提案；只有明确授权才勾选 write。</small></div></li><li><span>2</span><div><strong>配置 Harness 连接</strong><small>填写 MCP 地址和 Bearer 令牌，让客户端完成 initialize。</small></div></li><li><span>3</span><div><strong>先读 Skills 与目录</strong><small>从 <code>skill://core</code> 开始；修订已有表样先读 <code>skill://draft_revision</code>。</small></div></li><li><span>4</span><div><strong>在平台审批变更</strong><small>提案提交后回到“审批中心”核对样式或试算差异，再决定确认或拒绝。</small></div></li></ol><p class="guide-tip">跨机接入请通过 HTTPS 反向代理暴露 <code>/mcp</code>，不要暴露数据库或内部管理端口。</p></aside>
        </div>
        <div v-if="createdToken" class="secret-once"><div><strong>请立即保存此访问令牌</strong><small>仅本次显示。把它存入 Harness 的安全凭据存储；离开、切换或刷新后无法再次查看。</small></div><div class="secret-actions"><el-button size="small" type="primary" @click="copyToken">复制令牌</el-button><el-button size="small" @click="clearCreatedToken">我已保存</el-button></div><code>{{ createdToken.secret }}</code></div>
      </template>

      <section class="surface-card list-card">
        <div class="section-head"><div><h2>访问令牌</h2><p>共 {{ tokens.length }} 个记录 · 管理员可查看全部，编辑用户仅查看自己的令牌</p></div><el-button text size="small" @click="loadTokens">刷新</el-button></div>
        <div v-if="tokensError" class="mcp-error">访问令牌加载失败：{{ tokensError }}。<el-button text size="small" @click="loadTokens">重试</el-button></div>
        <div v-else-if="tokensLoading && !tokens.length" class="mcp-loading">正在加载访问令牌…</div>
        <div v-else-if="!tokens.length" class="mcp-empty">还没有访问令牌。{{ accessMode==='guided' ? '本地 AI 接入成功后，它创建的令牌会出现在这里，可随时撤销。' : '创建后会显示在这里，可查看用途、权限、有效期和使用情况。' }}</div>
        <div v-else class="table-scroll"><table class="mcp-table"><thead><tr><th>用途 / 所有者</th><th>令牌前缀</th><th>作用域</th><th>状态</th><th>有效期</th><th>最近使用</th><th></th></tr></thead><tbody><tr v-for="t in tokens" :key="t.id"><td><strong>{{ t.name }}</strong><small>{{ t.username }}</small></td><td><code>{{ t.prefix }}…</code></td><td><div class="tag-row"><span v-for="s in t.scopes" :key="s" class="scope-tag" :class="s">{{ s }}</span></div></td><td><span class="state-tag" :class="t.state">{{ t.state==='active'?'有效':t.state==='revoked'?'已撤销':'已过期' }}</span></td><td><small>{{ fmtDay(t.expiresAt) }}</small></td><td><small>{{ t.lastUsedAt ? fmtDate(t.lastUsedAt) : '尚未使用' }}</small></td><td class="action-cell"><el-button v-if="t.state==='active'" text type="danger" size="small" @click="revokeToken(t)">撤销</el-button><small v-else class="muted">不可再用</small></td></tr></tbody></table></div>
      </section>

      <section v-if="accessMode==='manual'" class="surface-card policy-section">
        <div class="section-head"><div><h2>工具边界与权限分级</h2><p>服务端同时校验令牌作用域、所属用户当前角色及工作区成员关系。普通用户直接使用上面的自动接入即可，不必了解这些参数。</p></div></div>
        <div class="policy-list">
          <div class="policy-card read"><div class="policy-title"><span class="policy-dot"></span><div><h3>read</h3><small>只读 · {{ overviewCount('read') }} 个工具</small></div></div><p>查看业务目录、真实科目、变量、Skills和固定表样当前草稿结构；不产生业务写入。</p><div class="tool-chips"><code v-for="t in overview.tools.read" :key="t.name">{{ t.name }}</code></div></div>
          <div class="policy-card preview"><div class="policy-title"><span class="policy-dot"></span><div><h3>preview</h3><small>只读试算 · {{ overviewCount('preview') }} 个工具 · propose作用域</small></div></div><p>校验格式/公式修订候选，返回样式差异或真实试算前后值与差额；不保存草稿、不创建提案。</p><div class="tool-chips"><code v-for="t in overview.tools.preview" :key="t.name">{{ t.name }}</code></div></div>
          <div class="policy-card propose"><div class="policy-title"><span class="policy-dot"></span><div><h3>propose</h3><small>待人工审批 · {{ overviewCount('propose') }} 个工具</small></div></div><p>提交新建表样、工作区或草稿格式/公式修订提案并冻结；确认前不写入，基线过期不覆盖。</p><div class="tool-chips"><code v-for="t in overview.tools.propose" :key="t.name">{{ t.name }}</code><em>需要平台人工审批</em></div></div>
          <div class="policy-card write"><div class="policy-title"><span class="policy-dot"></span><div><h3>write</h3><small>直接写入 · {{ overviewCount('write') }} 个工具</small></div></div><p>仅在显式授权后可见。立即生效，部分操作会覆盖事实或手工值；不包含固定表样格式/公式修订工具。</p><div class="tool-chips"><code v-for="t in overview.tools.write" :key="t.name">{{ t.name }}</code></div></div>
        </div>
        <p class="doc-hint">公开契约 v{{ contractVersionText }} · {{ overview.contractResources?.length || 0 }} 个机器可读资源：正式参考、能力清单、4份JSON Schema与7个官方示例。外部AI可通过 MCP <code>resources/list/read</code> 直接发现，不依赖源码。<a href="/api/mcp/reference" target="_blank" rel="noopener">查看正式参考</a>；同样内容也可读取 <code>reference://mcp-reference</code> 与 <code>skill://draft_revision</code>。</p>
        <details class="boundary-details"><summary>安全边界与不提供的能力</summary><p>不提供任意 SQL、代码或 Shell 执行、服务器文件读取、用户与权限管理、令牌签发或读取、审批确认、模型配置、工作区删除或重命名、固定表样发布。草稿修订不改变行列数、不覆盖固定内容或手填输入、不改数据集查询定义；确认后只保存未发布草稿新修订。令牌失效返回401，权限或作用域不足返回403；单令牌限流为每分钟120次。</p></details>
      </section>
    </template>

    <template v-else-if="activeTab==='approvals'">
      <section class="surface-card tab-card">
        <div class="section-head"><div><h2>平台审批中心</h2><p>外部 Harness 只能提交冻结提案。请核对试算值与口径，确认后平台才以你的账号执行；确认人与时间会记入审计。</p></div><div class="filter-line"><select v-model="statusFilter"><option value="pending">待确认</option><option value="">全部状态</option><option value="confirmed">已确认</option><option value="rejected">已拒绝</option><option value="expired">已过期</option><option value="failed">执行失败</option></select><el-button text size="small" @click="loadProposals">刷新</el-button></div></div>
        <div v-if="proposalsError" class="mcp-error">审批列表加载失败：{{ proposalsError }}。<el-button text size="small" @click="loadProposals">重试</el-button></div>
        <div v-else-if="proposalsLoading && !proposals.length" class="mcp-loading">正在加载审批列表…</div>
        <div v-else-if="!proposals.length" class="mcp-empty">{{ statusFilter==='pending' ? '没有待确认提案。外部 Harness 提交固定表样或工作区提案后会显示在这里。' : '当前筛选条件下没有提案。' }}</div>
        <article v-for="p in proposals" :key="p.id" :id="'proposal-'+p.id" class="proposal" :class="[p.status,{highlight: highlightProposal===p.id}]">
          <div class="proposal-head"><div><span class="proposal-kind">{{ p.action==='create_workspace'?'工作区创建提案':p.action==='revise_fixed_template_draft'?(p.preview.kind==='format'?'固定表样格式修订提案':'固定表样公式修订提案'):'固定表样草稿提案' }}</span><h3>{{ p.title }}</h3><small>提案号 <code>{{ p.id }}</code></small></div><span class="state-tag" :class="p.status">{{ statusLabel[p.status] || p.status }}</span></div>
          <p class="proposal-summary">{{ p.summary }}</p>
          <div class="proposal-meta"><span><b>提交人</b>{{ p.displayName || p.username }}（{{ p.username }}）</span><span><b>外部客户端</b>{{ p.clientName }} {{ p.clientVersion }}</span><span><b>工具</b><code>{{ p.toolName }}</code></span><span><b>提交</b>{{ fmtDate(p.createdAt) }}</span><span><b>截止</b>{{ fmtDate(p.expiresAt) }}</span></div>
          <template v-if="p.action==='create_workspace'"><div class="workspace-preview"><div><small>工作区名称</small><strong>{{ p.preview?.workspace?.name }}</strong></div><div><small>编码</small><code>{{ p.preview?.workspace?.code }}</code></div><p>{{ p.preview?.workspace?.description || '未填写说明' }}</p></div></template>
          <template v-else-if="p.action==='revise_fixed_template_draft'">
            <div class="revision-head"><span class="revision-kind">{{ p.preview.kind==='format'?'格式修订':'公式修订' }}</span><div><strong>{{ p.preview.templateName }}</strong><code>{{ p.preview.templateCode }}</code></div><em>草稿 r{{ p.preview.baseRevision }} → 保存后 r{{ p.preview.baseRevision + 1 }}</em><em v-if="p.preview.kind==='formula'">试算期间 {{ p.preview.period }}</em></div>
            <template v-if="p.preview.kind==='format'">
              <div v-if="p.preview.diff?.styles?.length" class="revision-block"><h4>样式变更 <small>{{ p.preview.diff.styles.length }} 格</small></h4><div v-for="ch in p.preview.diff.styles" :key="'st'+ch.at" class="revision-row"><span class="revision-at">{{ ch.at }}</span><div><small>修改前</small><p>{{ styleText(ch.before) }}</p></div><div><small>修改后</small><p class="after">{{ styleText(ch.after) }}</p></div></div></div>
              <div v-if="p.preview.diff?.columnWidths?.length" class="revision-block"><h4>列宽变更</h4><div v-for="ch in p.preview.diff.columnWidths" :key="'w'+ch.index" class="revision-inline"><code>{{ ch.column }} 列</code><span>{{ ch.before }} px</span><b>→</b><span class="after">{{ ch.after }} px</span></div></div>
              <div v-if="p.preview.diff?.merges?.added?.length || p.preview.diff?.merges?.removed?.length" class="revision-block"><h4>合并区域变更</h4><div v-for="m in p.preview.diff.merges.added" :key="'ma'+JSON.stringify(m)" class="revision-inline"><span class="rev-add">新增合并</span><code>{{ mergeText(m) }}</code></div><div v-for="m in p.preview.diff.merges.removed" :key="'mr'+JSON.stringify(m)" class="revision-inline"><span class="rev-del">移除合并</span><code>{{ mergeText(m) }}</code><s>{{ mergeText(m) }}</s></div></div>
              <p class="revision-unchanged">仅调整样式、列宽或合并，不改变公式与计算结果。</p>
            </template>
            <template v-else>
              <div v-if="p.preview.variableChanges?.length" class="revision-block"><h4>表内变量变化 <small>{{ p.preview.variableChanges.length }} 项</small></h4><div v-for="vc in p.preview.variableChanges" :key="'v'+vc.code" class="variable-change"><div class="var-head"><span class="state-tag" :class="{confirmed:vc.action==='added',failed:vc.action==='removed'}">{{ vc.action==='added'?'新增':vc.action==='removed'?'删除':'修改' }}</span><code>{{ vc.code }}</code></div><p v-if="vc.before"><small>修改前</small>{{ variableText(vc.before) }}</p><p v-if="vc.after" class="after"><small>修改后</small>{{ variableText(vc.after) }}</p></div></div>
              <div v-if="p.preview.diff?.changedCount" class="revision-block"><h4>试算值变化 <small>报告期 {{ p.preview.period }} · 共 {{ p.preview.diff.changedCount }} 格 · 已检查 {{ p.preview.diff.checkedCells }} 格</small></h4><div class="table-scroll"><table class="mcp-table revision-table"><thead><tr><th>单元格</th><th>变化前</th><th>变化后</th><th>差额（后 − 前）</th></tr></thead><tbody><tr v-for="ch in p.preview.diff.changes" :key="'c'+ch.at"><td><code>{{ ch.at }}</code><em class="rev-status">{{ ch.status==='added'?'新增':ch.status==='removed'?'无值':'变化' }}</em></td><td>{{ ch.before ? ch.before.text : '—' }}</td><td class="after-cell">{{ ch.after ? ch.after.text : '—' }}</td><td>{{ ch.delta ?? '—' }}</td></tr></tbody></table></div><p v-if="p.preview.diff.truncated" class="preview-warning">差异超过200格，仅展示前200项；changedCount为完整数量。</p></div>
              <p v-else class="revision-unchanged">真实试算后没有单元格值变化（可能是等价改写或仅变量定义整理）。</p>
              <p v-for="w in (p.preview.warnings?.after || [])" :key="w" class="preview-warning">试算提示：{{ w }}</p>
            </template>
            <p class="revision-boundary">确认后只保存为新的未发布草稿修订 r{{ p.preview.baseRevision + 1 }}，已发布版本保持不变。若提交后草稿被其他人修改，本次确认会拒绝覆盖，需要重新读取并提交。</p>
          </template>
          <template v-else><div class="preview-meta"><span>模板编码 <code>{{ p.preview?.template?.code }}</code></span><span>名称 {{ p.preview?.template?.name }}</span><span>目标工作区 ID {{ p.preview?.template?.workspaceId }}</span><span>试算期间 {{ p.preview?.period }}</span></div><div class="preview-grid"><div v-for="[addr,pv] in previewValues(p)" :key="addr" class="preview-value"><span>{{ addr }}</span><div><small>{{ pv.label }}</small><strong>{{ pv.formatted || '—' }}</strong></div></div></div><p v-for="w in (p.preview?.warnings || [])" :key="w" class="preview-warning">提示：{{ w }}</p></template>
          <div v-if="p.status==='pending'" class="proposal-actions"><el-button v-if="canConfirm(p)" type="primary" :loading="actingId===p.id" @click="confirmProposal(p)">{{ p.action==='create_workspace'?'确认创建工作区（管理员）':'确认并创建为固定表样草稿' }}</el-button><span v-else-if="p.action==='create_workspace'" class="perm-note">工作区创建仅管理员可确认。</span><span v-else class="perm-note">仅提案本人或管理员可确认。</span><el-button :disabled="actingId===p.id" @click="rejectProposal(p)">拒绝，不写入</el-button></div>
          <div v-else-if="p.status==='confirmed' && p.execution" class="exec-result"><strong>✓ {{ p.execution.status==='workspace_created'?'已创建工作区《'+p.execution.name+'》 ID '+p.execution.workspaceId:p.execution.status==='draft_revised'?('已保存'+(p.execution.kind==='format'?'格式':'公式')+'修订为草稿 r'+p.execution.draftRevision+'，尚未发布'):'已创建草稿 r'+p.execution.draftRevision+'，尚未发布' }}</strong><span>确认人：{{ p.confirmedBy }} · {{ fmtDate(p.confirmedAt) }}</span><el-button v-if="p.execution.editUrl" type="primary" plain size="small" @click="openDraft(p)">打开草稿核对 →</el-button><small class="exec-note">{{ p.execution.note }}</small></div>
          <div v-else-if="p.status==='failed'" class="exec-failed"><strong>执行失败</strong><span>{{ p.error }}</span></div><div v-else-if="p.status==='rejected'" class="exec-muted">已由 {{ p.confirmedBy || '用户' }} 拒绝，没有发生业务写入。</div><div v-else-if="p.status==='expired'" class="exec-muted">提案超过 24 小时有效期待确认，已自动过期，不可再确认。</div>
        </article>
      </section>
    </template>

    <template v-else-if="activeTab==='audit'">
      <section class="surface-card tab-card">
        <div class="section-head"><div><h2>MCP 调用审计</h2><p>每次业务工具调用、资源读取及平台确认或拒绝都会留痕。管理员可查看全部，其他用户仅查看自己的记录；审计不保存令牌明文。</p></div><div class="filter-line"><select v-model="auditTool"><option value="">全部操作</option><option v-for="t in [...overview.tools.read,...overview.tools.propose,...overview.tools.write]" :key="t.name" :value="t.name">{{ t.name }}</option><option value="proposal/create_fixed_template_draft">proposal/confirm 固定草稿</option><option value="proposal/create_workspace">proposal/confirm 工作区</option></select><el-button text size="small" @click="loadAudit">刷新</el-button></div></div>
        <div v-if="auditError" class="mcp-error">调用审计加载失败：{{ auditError }}。<el-button text size="small" @click="loadAudit">重试</el-button></div>
        <div v-else-if="auditLoading && !audit.length" class="mcp-loading">正在加载调用审计…</div>
        <div v-else-if="!audit.length" class="mcp-empty">还没有 MCP 调用记录。连接 Harness 并调用工具后会出现。</div>
        <div v-else class="table-scroll"><table class="mcp-table audit"><thead><tr><th>时间 / 操作者</th><th>外部客户端</th><th>方法 / 工具</th><th>结果</th><th>耗时</th><th>参数</th></tr></thead><tbody><tr v-for="a in audit" :key="a.id"><td><small>{{ fmtDate(a.createdAt) }}</small><strong class="operator">{{ a.displayName || a.username }}<em>{{ a.username }}</em></strong></td><td><small>{{ a.clientName || '—' }} {{ a.clientVersion }}</small></td><td><code class="method-code">{{ a.method }}</code><strong v-if="a.toolName" class="audit-tool">{{ a.toolName }}</strong></td><td><span class="state-tag" :class="a.ok?'confirmed':'failed'">{{ a.ok?'成功':'失败' }}</span><small v-if="a.errorCode" class="error-code">{{ a.errorCode }}</small></td><td><small>{{ a.durationMs }} ms<br />{{ a.resultBytes }} bytes</small></td><td><details v-if="a.arguments" class="args-detail"><summary>查看参数</summary><pre>{{ pretty(a.arguments) }}</pre></details><small v-else>—</small></td></tr></tbody></table></div>
      </section>
    </template>

    <template v-else>
      <section class="surface-card tab-card">
        <div class="section-head"><div><h2>版本化业务 Skills</h2><p>通过 MCP <code>resources/list</code> 与 <code>resources/read</code> 获取，URI 为 <code>skill://名称</code>。Skills 说明工作方法和业务约束，权限仍由服务端独立校验。</p></div><el-button text size="small" @click="loadSkills">刷新</el-button></div>
        <div v-if="overviewError" class="mcp-error">MCP 概览加载失败：{{ overviewError }}。<el-button text size="small" @click="loadOverview">重试</el-button></div>
        <div v-if="skillsError" class="mcp-error">Skills 加载失败：{{ skillsError }}。<el-button text size="small" @click="loadSkills">重试</el-button></div>
        <div v-else-if="skillsLoading && !skills.length" class="mcp-loading">正在加载 Skills…</div>
        <div v-else-if="!skills.length" class="mcp-empty">暂无可用 Skills。</div>
        <div v-else class="skills-grid"><article v-for="(s,i) in skills" :key="s.name" class="skill-card"><div class="skill-head"><span>{{ String(i+1).padStart(2,'0') }}</span><div><h3>{{ s.name }}</h3><small>{{ s.title }}</small></div><el-button size="small" text @click="copyText('skill://'+s.name, '资源 URI 已复制')">复制 URI</el-button></div><details :open="s.name==='core' || s.name==='workspace_and_approval'"><summary>查看 Skill 内容</summary><pre>{{ s.content }}</pre></details></article></div>
        <div class="contract-section">
          <div class="contract-title"><div><h3>官方公开契约</h3><small>持有任意有效 MCP 令牌的外部 AI 都可读取；字段含义与平台工具一致，无需访问平台源码。</small></div><span>v{{ contractVersionText }}</span></div>
          <div class="contract-grid"><article v-for="r in (overview.contractResources || [])" :key="r.uri" class="contract-card"><div class="contract-kind"><span :class="r.kind">{{ r.kind==='json-schema'?'JSON Schema':r.kind==='example'?'官方示例':r.kind==='capability'?'能力清单':'正式参考' }}</span><el-button text size="small" @click="copyText(r.uri, '资源 URI 已复制')">复制 URI</el-button></div><h4>{{ r.name }}</h4><code>{{ r.uri }}</code><p>{{ r.description }}</p></article></div>
        </div>
      </section>
    </template>
    </template>
  </div>
</template>

<style scoped>
.mcp-page{color:#264d70;--m-line:#d9e6f2;--m-muted:#6f8ba5;--m-soft:#f5f9fd}
.mcp-page .page-heading{align-items:flex-end;gap:24px;margin-bottom:18px}
.mcp-page .page-desc{max-width:880px;margin-top:8px;color:#607f9b;font-size:13px;line-height:1.8}
.mcp-pills{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:7px;padding-bottom:4px}
.mcp-pills span{padding:5px 11px;border:1px solid #cfe2f4;border-radius:14px;background:#f4faff;color:#2b6ead;font-size:11px;font-weight:600;white-space:nowrap}
.mcp-tabs{display:inline-flex;gap:4px;margin:0 0 16px;padding:4px;border:1px solid #d9e7f3;border-radius:12px;background:#eff6fc}
.mcp-tabs button{position:relative;display:flex;align-items:center;gap:4px;padding:9px 20px;border:0;border-radius:8px;background:transparent;color:#63829e;font-size:13px;font-weight:600;cursor:pointer;transition:.16s}
.mcp-tabs button:hover{color:#276aab}
.mcp-tabs button.active{background:#fff;color:#1d67b4;box-shadow:0 2px 7px rgba(43,101,160,.12)}
.mcp-tabs small{font-size:11px;font-weight:600;color:#6789a7}
.tab-dot{position:absolute;top:6px;right:8px;width:6px;height:6px;border-radius:50%;background:#e8a033}
.mcp-page .surface-card{margin-bottom:14px;border:1px solid var(--m-line);border-radius:14px;background:#fff;box-shadow:0 2px 10px rgba(39,94,149,.035)}
.access-card{padding:22px 24px}
.card-intro{display:flex;align-items:flex-start;gap:12px;margin-bottom:16px}
.card-no{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;flex:none;border-radius:9px;background:#e6f2ff;color:#1c6abc;font:700 13px var(--font-number)}
.card-intro h2{margin:0 0 3px;color:#244f76;font-size:16px;font-weight:650;line-height:1.4}
.card-intro p{margin:0;color:#6f8ba5;font-size:12px;line-height:1.7}
.connect-grid{display:grid;grid-template-columns:1.15fr .85fr;gap:16px}
.field-block>label{display:block;margin-bottom:6px;color:#41688b;font-size:12px;font-weight:600}
.copy-field{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:44px;padding:0 8px 0 14px;border:1px solid #d3e2f0;border-radius:9px;background:#f8fbfe}
.copy-field code{min-width:0;flex:1;color:#1f619e;font:12px/1.65 var(--font-number);word-break:break-all}
.copy-field .el-button{flex:none}
.sample-box{margin-top:14px;border:1px solid #dce8f3;border-radius:9px;background:#fbfdff}
.sample-box summary{padding:10px 14px;color:#426b8f;font-size:12px;font-weight:500;cursor:pointer}
.sample-box pre{margin:0;padding:12px 14px;border-top:1px solid #e5eef6;border-radius:0 0 9px 9px;background:#f8fbfe;color:#315d84;font:11.5px/1.75 var(--font-number);white-space:pre-wrap;word-break:break-all}
.protocol-notes{display:flex;flex-wrap:wrap;gap:6px 8px;margin-top:12px}
.protocol-notes span{padding:3px 8px;border-radius:6px;background:#f2f7fc;color:#738ca5;font-size:10.5px;line-height:1.6}
.protocol-notes span:last-child{background:#fff7e9;color:#8a6b35}
.access-grid{display:grid;grid-template-columns:minmax(0,1.85fr) minmax(290px,.85fr);gap:14px;align-items:stretch;margin-bottom:14px}
.access-grid>.surface-card{margin-bottom:0;padding:22px 24px}
.token-form-grid{display:grid;grid-template-columns:minmax(0,1fr) 180px;gap:14px}
.field-label{display:flex;flex-direction:column;gap:5px;color:#41688b;font-size:12px;font-weight:600}
.field-label input,.field-label select,.filter-line select{box-sizing:border-box;width:100%;height:40px;padding:0 12px;border:1px solid #cddfee;border-radius:8px;background:#fff;color:#294f73;font-size:13px;outline:none;transition:.15s}
.field-label input::placeholder{color:#9aafc2}
.field-label input:focus,.field-label select:focus,.filter-line select:focus{border-color:#65a8e8;box-shadow:0 0 0 3px rgba(87,161,232,.13)}
.scope-title{margin-top:14px}
.scope-title small{margin-left:4px;color:#8ca1b6;font-size:10.5px;font-weight:400}
.scope-picker{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.scope-option{display:flex;align-items:center;gap:8px;padding:10px 11px;border:1px solid #d9e6f2;border-radius:9px;background:#fbfdff;color:#3a6489;cursor:pointer;transition:.15s}
.scope-option>span{min-width:0}
.scope-option strong{display:block;font:650 12px var(--font-number)}
.scope-option small{display:block;margin-top:2px;color:#8298ae;font-size:10.5px;line-height:1.45}
.scope-option input{width:15px;height:15px;flex:none;margin:0;accent-color:#287bd7}
.scope-option.active{border-color:#70aee9;background:#eff8ff;color:#1967ad}
.scope-option.write.active{border-color:#e6a4a4;background:#fff5f5;color:#a64747}
.scope-option.locked{background:#f4f8fb;cursor:default}
.scope-help{min-height:38px;margin:10px 0 12px;color:#738da5;font-size:11px;line-height:1.7}
.scope-help.danger{color:#a45151}
.create-button{width:100%;height:40px;font-weight:600}
.guide-card{background:linear-gradient(160deg,#f6fbff,#fff)!important}
.guide-card h2{margin:0 0 12px;color:#28567e;font-size:15px;font-weight:650}
.guide-steps{display:flex;flex-direction:column;gap:11px;margin:0;padding:0;list-style:none}
.guide-steps li{display:flex;align-items:flex-start;gap:9px}
.guide-steps li>span{display:inline-flex;align-items:center;justify-content:center;width:21px;height:21px;flex:none;margin-top:1px;border-radius:50%;background:#e3f1ff;color:#2471bd;font:600 10px var(--font-number)}
.guide-steps strong{display:block;color:#355f84;font-size:12px;font-weight:600}
.guide-steps small{display:block;margin-top:2px;color:#7d96ad;font-size:10.5px;line-height:1.6}
.guide-steps code,.guide-tip code{color:#2b70af;font:10.5px var(--font-number)}
.guide-tip{margin:13px 0 0;padding:9px 10px;border-radius:7px;background:#fff8eb;color:#886c3e;font-size:10.5px;line-height:1.7}
.secret-once{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:9px 14px;margin-bottom:14px;padding:15px 18px;border:1px solid #efd18c;border-radius:12px;background:#fffaf0}
.secret-once strong{display:block;color:#8f5c14;font-size:13px}
.secret-once small{display:block;margin-top:2px;color:#937d59;font-size:11px;line-height:1.6}
.secret-once code{grid-column:1/-1;grid-row:2;padding:10px 12px;border:1px solid #f0d9a4;border-radius:7px;background:#fff;color:#754d15;font:12px/1.65 var(--font-number);word-break:break-all;user-select:all}
.list-card,.policy-section,.tab-card{padding:20px 24px}
.section-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:13px}
.section-head h2{margin:0 0 4px;color:#264f74;font-size:15px;font-weight:650}
.section-head p{margin:0;color:#7892aa;font-size:11.5px;line-height:1.7}
.section-head code{color:#2b70af;font:11px var(--font-number)}
.mcp-empty{padding:24px 14px;border:1px dashed #cadfef;border-radius:9px;background:#f9fcff;color:#819bb3;font-size:12px;text-align:center;line-height:1.7}
.mcp-error{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;margin-bottom:12px;padding:9px 12px;border:1px solid #f0c5ce;border-radius:8px;background:#fff3f5;color:#9f3d4a;font-size:12px;line-height:1.7}
.mcp-loading{margin-bottom:12px;padding:20px 12px;border:1px dashed #cadfef;border-radius:9px;background:#f9fcff;color:#718ca5;font-size:12px;text-align:center}
.secret-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.table-scroll{overflow-x:auto;border:1px solid #e1ebf4;border-radius:9px}
.mcp-table{width:100%;border-collapse:collapse;font-size:12px}
.mcp-table th{padding:10px 12px;border-bottom:1px solid #dce9f4;background:#f4f9fd;color:#6a87a2;font-size:11px;font-weight:600;text-align:left;white-space:nowrap}
.mcp-table td{padding:11px 12px;border-bottom:1px solid #edf3f8;color:#315b80;line-height:1.65;vertical-align:middle}
.mcp-table tbody tr:last-child td{border-bottom:0}
.mcp-table tbody tr:hover td{background:#fbfdff}
.mcp-table td strong{display:block;color:#2b557b;font-weight:600}
.mcp-table td small{display:inline-block;color:#7690a8;font-size:11px;line-height:1.65}
.mcp-table td>strong+small{margin-top:2px}
.mcp-table td>code{padding:3px 5px;border-radius:4px;background:#f1f7fc;color:#477194;font:11px var(--font-number)}
.mcp-table .action-cell{text-align:right;white-space:nowrap}
.mcp-table .action-cell .el-button{padding:4px 6px}
.muted{color:#97aabc!important}
.tag-row{display:flex;flex-wrap:wrap;gap:4px}
.scope-tag{display:inline-block;padding:2px 7px;border-radius:5px;font:600 10.5px var(--font-number)}
.scope-tag.read{background:#e9f4fd;color:#2b70ad}.scope-tag.propose{background:#fff1d6;color:#896219}.scope-tag.write{background:#ffe8e8;color:#ae4646}
.state-tag{display:inline-block;padding:3px 9px;border-radius:10px;background:#edf3f8;color:#627f99;font-size:11px;font-weight:600;white-space:nowrap}
.state-tag.active,.state-tag.confirmed{background:#e1f6eb;color:#19775b}.state-tag.pending{background:#fff0cc;color:#8f6017}.state-tag.revoked,.state-tag.expired,.state-tag.rejected{background:#f0f3f6;color:#70869b}.state-tag.failed{background:#ffe7e9;color:#ae4652}
.policy-section.policy-section{padding-bottom:18px}
.policy-list{display:flex;flex-direction:column;gap:8px}
.policy-card{display:grid;grid-template-columns:150px minmax(210px,.9fr) minmax(0,1.65fr);align-items:center;gap:14px;padding:12px 15px;border:1px solid #dfeaf3;border-radius:10px;background:#fcfdff}
.policy-card.read{border-left:3px solid #3b8fd4}.policy-card.propose{border-left:3px solid #dfa33f}.policy-card.write{border-left:3px solid #d16d73}
.policy-title{display:flex;align-items:center;gap:9px}
.policy-dot{width:7px;height:7px;flex:none;border-radius:50%;background:#3b8fd4}.policy-card.propose .policy-dot{background:#dfa33f}.policy-card.write .policy-dot{background:#d16d73}
.policy-title h3{margin:0;color:#2b557b;font:650 13px var(--font-number)}
.policy-title small{display:block;margin-top:2px;color:#7d96ae;font-size:10.5px}
.policy-card>p{margin:0;color:#66829d;font-size:11.5px;line-height:1.7}
.tool-chips{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:5px}
.tool-chips code{padding:3px 7px;border-radius:5px;background:#eef5fc;color:#3c6b96;font:10.5px/1.5 var(--font-number)}
.tool-chips em{padding:3px 7px;border-radius:5px;background:#fff0d3;color:#896219;font-size:10px;font-style:normal}
.boundary-details{margin-top:10px;border-radius:8px;background:#f8fbfe}
.boundary-details summary{padding:8px 11px;color:#69869f;font-size:11px;cursor:pointer}
.boundary-details p{margin:0;padding:0 11px 10px;color:#7890a7;font-size:11px;line-height:1.8}
.tab-card{padding:22px 24px}
.filter-line{display:flex;align-items:center;gap:4px;flex:none}
.filter-line select{width:auto;height:34px;padding:0 28px 0 10px;font-size:12px}
.proposal{margin-top:12px;padding:16px 18px;border:1px solid #d9e6f1;border-radius:12px;background:#fff;scroll-margin-top:20px}
.proposal.highlight{border-color:#60a4e6;box-shadow:0 0 0 3px rgba(78,153,228,.14)}
.proposal.pending{border-left:3px solid #dfa33f}.proposal.confirmed{border-left:3px solid #45a984}.proposal.failed{border-left:3px solid #cf6570}
.proposal-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.proposal-kind{display:inline-block;margin-bottom:4px;padding:2px 7px;border-radius:5px;background:#e9f3ff;color:#2b6eb4;font-size:10.5px;font-weight:600}
.proposal-head h3{margin:0 0 4px;color:#244e74;font-size:15px;font-weight:650}
.proposal-head small{color:#8199af;font-size:11px}
.proposal-head code{color:#48779f;font:11px var(--font-number)}
.proposal-summary{margin:9px 0 8px;color:#496c8a;font-size:12.5px;line-height:1.75}
.proposal-meta{display:flex;flex-wrap:wrap;gap:5px 18px;padding:9px 11px;border-radius:7px;background:#f6fafe;color:#718ba3;font-size:11px;line-height:1.7}
.proposal-meta b{margin-right:5px;color:#5f7e99;font-weight:600}
.proposal-meta code{color:#3973a2;font:11px var(--font-number)}
.workspace-preview{display:flex;align-items:flex-end;flex-wrap:wrap;gap:8px 24px;margin-top:10px;padding:12px 14px;border:1px solid #d9e7f3;border-radius:9px;background:#f8fbff}
.workspace-preview small{display:block;margin-bottom:2px;color:#8199af;font-size:11px}
.workspace-preview strong{color:#285c87;font-size:15px}
.workspace-preview code{color:#286baa;font:12px var(--font-number)}
.workspace-preview p{width:100%;margin:0;color:#5e7e9a;font-size:12px}
.preview-meta{display:flex;flex-wrap:wrap;gap:5px 16px;margin-top:10px;color:#68859f;font-size:11.5px}
.preview-meta code{color:#2b6fab;font:11.5px var(--font-number)}
.preview-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px;margin-top:9px}
.preview-value{display:flex;align-items:center;gap:10px;padding:9px 11px;border:1px solid #d7e6f2;border-radius:9px;background:#fbfdff}
.preview-value>span{display:inline-flex;align-items:center;justify-content:center;width:38px;height:30px;flex:none;border-radius:6px;background:#e8f3fd;color:#1c67ae;font:650 11px var(--font-number)}
.preview-value small{display:block;color:#6c89a3;font-size:11px}
.preview-value strong{display:block;margin-top:2px;color:#166d7f;font:650 15px var(--font-number)}
.preview-warning{margin:7px 0 0;color:#906326;font-size:11px;line-height:1.7}
.proposal-actions{display:flex;align-items:center;flex-wrap:wrap;gap:9px;margin-top:13px}
.perm-note{color:#8e6427;font-size:11.5px}
.exec-result{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px;margin-top:12px;padding:11px 13px;border-radius:9px;background:#eaf8f2;color:#1b735b;font-size:12px}
.exec-result strong{font-weight:650}.exec-result span{color:#5a857a;font-size:11px}.exec-result .el-button{margin-left:auto}.exec-note{width:100%;color:#688b81;font-size:11px;line-height:1.65}
.exec-failed{margin-top:11px;padding:10px 12px;border-radius:8px;background:#fff1f2;color:#9d4553;font-size:12px}.exec-failed strong{display:block;margin-bottom:2px}
.exec-muted{margin-top:11px;padding:10px 12px;border-radius:8px;background:#f4f6f9;color:#6d849a;font-size:12px}
.audit td{vertical-align:top}
.operator{display:block!important;font-size:12px!important}.operator em{margin-left:5px;color:#7f98ae;font-size:10.5px;font-style:normal;font-weight:400}
.method-code{display:inline-block;padding:3px 6px;border-radius:4px;background:#eef5fc;color:#3b6f9e;font:10.5px var(--font-number)}
.audit-tool{display:block;margin-top:3px;color:#2e6b9f;font:600 11px var(--font-number)}
.error-code{display:block;margin-top:3px;color:#ab4c59!important;font:10.5px var(--font-number)}
.args-detail summary{color:#356fa4;font-size:11px;cursor:pointer}
.args-detail pre{margin:7px 0 0;max-width:360px;max-height:220px;overflow:auto;padding:9px;border-radius:6px;background:#f3f8fc;color:#3f6685;font:10.5px/1.65 var(--font-number);white-space:pre-wrap;word-break:break-all}
.skills-grid{display:flex;flex-direction:column;gap:8px}
.skill-card{border:1px solid #dbe8f3;border-radius:10px;background:#fbfdff;overflow:hidden}
.skill-head{display:flex;align-items:center;gap:10px;padding:11px 13px}
.skill-head>span{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;flex:none;border-radius:8px;background:#e7f3ff;color:#2b70b2;font:650 11px var(--font-number)}
.skill-head>div{flex:1;min-width:0}.skill-head h3{margin:0;color:#29577f;font:650 13px var(--font-number)}.skill-head small{display:block;margin-top:2px;color:#7c96ae;font-size:11px}
.skill-card details{border-top:1px solid #e5eef6}.skill-card summary{padding:8px 13px;color:#4d7394;font-size:11.5px;font-weight:500;cursor:pointer}.skill-card pre{margin:0;padding:14px 16px;border-top:1px solid #ebf2f8;background:#fff;color:#345e80;font:12px/1.85 var(--font-sans);white-space:pre-wrap;word-break:break-word}
@media(max-width:1180px){.access-grid{grid-template-columns:1fr}.guide-card{display:none}.connect-grid{grid-template-columns:1fr}.policy-card{grid-template-columns:140px 1fr}.policy-card .tool-chips{grid-column:2;justify-content:flex-start}}
@media(max-width:760px){.mcp-page .page-heading{align-items:flex-start;flex-direction:column}.mcp-pills{justify-content:flex-start}.token-form-grid{grid-template-columns:1fr}.scope-picker{grid-template-columns:1fr}.policy-card{grid-template-columns:1fr}.policy-card .tool-chips{grid-column:1}.filter-line{flex-wrap:wrap}}

/* 两种接入方式：普通用户默认走自接入提示词，手动配置按需切换 */
.mode-picker{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:14px}
.mode-card{position:relative;display:flex;align-items:center;gap:12px;padding:14px 16px;border:1px solid #d7e5f1;border-radius:13px;background:#fff;color:#365f83;text-align:left;cursor:pointer;transition:.18s}
.mode-card:hover{border-color:#8bbbe8;background:#fafdff}
.mode-card.active{border-color:#65a7e6;background:linear-gradient(135deg,#f1f8ff,#fbfdff);box-shadow:0 3px 12px rgba(49,120,191,.10)}
.mode-icon{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;flex:none;border-radius:10px;background:#eaf4ff;color:#2470bb;font:700 17px var(--font-number)}
.mode-icon.code{font-size:12px;background:#eef2fb;color:#526e9c}
.mode-card>div{min-width:0;flex:1}.mode-card strong{display:block;color:#24557f;font-size:14px;font-weight:650}.mode-card small{display:block;margin-top:3px;color:#768fa7;font-size:11.5px;line-height:1.5}.mode-card em{flex:none;padding:3px 8px;border-radius:9px;background:#e4f5ee;color:#1d7a61;font-size:10.5px;font-style:normal;font-weight:600}
.guided-connect{padding:28px 30px;border-color:#bedcf5;background:radial-gradient(circle at 92% 0,#e8f5ff 0,transparent 38%),linear-gradient(145deg,#f7fbff,#fff 70%)}
.guided-main{max-width:980px}.recommend-badge{display:inline-block;margin-bottom:9px;padding:3px 9px;border-radius:10px;background:#e1f4ec;color:#19785e;font-size:11px;font-weight:650;letter-spacing:.2px}
.guided-main h2{margin:0 0 9px;color:#1e4d78;font-size:24px;font-weight:700;line-height:1.35;letter-spacing:.1px}
.guided-main p{max-width:860px;margin:0 0 18px;color:#527592;font-size:14px;line-height:1.9}
.copy-prompt-btn{height:48px!important;padding:0 27px!important;border-radius:11px!important;font-size:15px!important;font-weight:650!important;box-shadow:0 5px 14px rgba(38,119,207,.22)}
.guard-note{display:block;margin-top:10px;color:#7d95ac;font-size:11.5px;line-height:1.65}
.guided-flow{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:24px}
.guided-flow>div{display:flex;align-items:flex-start;gap:10px;padding:13px 14px;border:1px solid #d9e9f6;border-radius:11px;background:rgba(255,255,255,.78)}
.guided-flow span{display:inline-flex;align-items:center;justify-content:center;width:25px;height:25px;flex:none;border-radius:50%;background:#2480d8;color:#fff;font:650 11px var(--font-number)}
.guided-flow strong{display:block;color:#315d82;font-size:12.5px;font-weight:650}.guided-flow small{display:block;margin-top:4px;color:#728da5;font-size:11.5px;line-height:1.7}
.prompt-preview{margin-top:16px;border:1px solid #d7e6f2;border-radius:10px;background:rgba(255,255,255,.82)}
.prompt-preview summary{padding:11px 14px;color:#426d92;font-size:12px;font-weight:550;cursor:pointer}
.prompt-preview pre{margin:0;max-height:420px;overflow:auto;padding:16px 18px;border-top:1px solid #e1edf6;border-radius:0 0 10px 10px;background:#fbfdff;color:#315d82;font:12px/1.9 var(--font-sans);white-space:pre-wrap;word-break:break-word}
.guided-footnote{margin:13px 0 0;color:#8198ae;font-size:11px;line-height:1.75}
.policy-card.preview{border-left:3px solid #7a94d4}.policy-card.preview .policy-dot{background:#7a94d4}
.doc-hint{margin:11px 5px 0;color:#6f8ca5;font-size:11.5px;line-height:1.75}.doc-hint a{color:#1f6ab3;font-weight:600;text-decoration:none}.doc-hint a:hover{text-decoration:underline}.doc-hint code{padding:1px 5px;border-radius:4px;background:#eff6fc;font:11px var(--font-number)}
/* 草稿修订提案的差异预览 */
.revision-head{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;margin-top:10px;padding:10px 12px;border:1px solid #d8e5f4;border-radius:9px;background:#f6faff}
.revision-kind{padding:3px 8px;border-radius:6px;background:#e1efff;color:#1e67b2;font-size:11px;font-weight:650}
.revision-head strong{color:#2b587f;font-size:12.5px}.revision-head code{margin-left:7px;color:#48779f;font:11px var(--font-number)}.revision-head em{margin-left:auto;color:#6c88a1;font-size:11px;font-style:normal}.revision-head em+em{margin-left:0}
.revision-block{margin-top:10px;padding:11px 12px;border:1px solid #dde9f3;border-radius:9px;background:#fcfdff}.revision-block h4{margin:0 0 8px;color:#355f85;font-size:12px;font-weight:650}.revision-block h4 small{margin-left:6px;color:#8098ae;font-size:10.5px;font-weight:400}
.revision-row{display:grid;grid-template-columns:44px minmax(0,1fr) minmax(0,1fr);gap:9px;align-items:start;padding:7px 0;border-top:1px dashed #e4edf5}.revision-row:first-of-type{border-top:0;padding-top:0}.revision-at{display:inline-flex;align-items:center;justify-content:center;width:38px;height:27px;border-radius:6px;background:#e8f3fd;color:#1d67af;font:650 11px var(--font-number)}
.revision-row small{display:block;margin-bottom:2px;color:#8198ae;font-size:10px}.revision-row p{margin:0;color:#5f7b95;font-size:11.5px;line-height:1.7}.revision-row p.after,.revision-inline .after,.revision-table .after-cell{color:#176e62;font-weight:550}
.revision-inline{display:flex;align-items:center;gap:8px;margin-top:5px;color:#708ba3;font-size:11.5px}.revision-inline code{padding:2px 6px;border-radius:5px;background:#edf5fc;color:#366e9f;font:11px var(--font-number)}.revision-inline b{color:#76a6c8}.revision-inline s{color:#bd737d;font-size:11px}.rev-add{padding:2px 6px;border-radius:5px;background:#e5f6ee;color:#1d7b61;font-size:10.5px}.rev-del{padding:2px 6px;border-radius:5px;background:#ffeaec;color:#a64b58;font-size:10.5px}
.variable-change{padding:8px 0;border-top:1px dashed #e4edf5}.variable-change:first-of-type{border-top:0;padding-top:0}.var-head{display:flex;align-items:center;gap:7px}.var-head code{color:#285f92;font:600 11.5px var(--font-number)}.variable-change p{margin:5px 0 0;color:#617f99;font-size:11.5px;line-height:1.7}.variable-change p small{margin-right:6px;color:#839ab0;font-size:10px}.variable-change p.after{color:#176e62}
.revision-table th,.revision-table td{padding:7px 10px;font-size:11.5px}.revision-table code{padding:2px 5px;border-radius:4px;background:#e9f3fd;color:#1d67af;font:600 11px var(--font-number)}.rev-status{margin-left:5px;color:#839bb0;font-size:10px;font-style:normal}
.revision-unchanged{margin:9px 0 0;padding:8px 10px;border-radius:7px;background:#f0f7fd;color:#5e809e;font-size:11.5px;line-height:1.7}.revision-boundary{margin:9px 0 0;color:#7a92a9;font-size:10.5px;line-height:1.75}
@media(max-width:1000px){.guided-flow{grid-template-columns:1fr}.revision-row{grid-template-columns:40px 1fr}.revision-row>div:last-child{grid-column:2}.revision-head em{margin-left:0}}
@media(max-width:760px){.mode-picker{grid-template-columns:1fr}.guided-main h2{font-size:21px}.guided-connect{padding:22px 18px}.revision-head{align-items:flex-start}}

/* MCP原生公开契约资源 */
.contract-section{margin-top:22px;padding-top:18px;border-top:1px solid #dfeaf3}.contract-title{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px}.contract-title h3{margin:0 0 4px;color:#264f74;font-size:15px;font-weight:650}.contract-title small{display:block;color:#7892aa;font-size:11.5px;line-height:1.7}.contract-title>span{flex:none;padding:4px 9px;border-radius:9px;background:#e9f4ff;color:#246bb1;font:600 10.5px var(--font-number)}
.contract-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:9px}.contract-card{padding:11px 12px;border:1px solid #dbe8f3;border-radius:10px;background:#fbfdff}.contract-kind{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}.contract-kind>span{padding:2px 7px;border-radius:5px;background:#eaf4ff;color:#286bb0;font-size:10px;font-weight:600}.contract-kind>span.example{background:#e7f6ef;color:#1a795f}.contract-kind>span.json-schema{background:#fff0d5;color:#87611b}.contract-kind>span.capability{background:#edeaff;color:#5a49a5}.contract-kind .el-button{padding:2px 4px;font-size:10px}.contract-card h4{margin:0 0 3px;color:#2e5b82;font:650 12px var(--font-number);word-break:break-all}.contract-card code{display:block;color:#246da9;font:10.5px/1.6 var(--font-number);word-break:break-all}.contract-card p{margin:5px 0 0;color:#748fa7;font-size:10.5px;line-height:1.65}
</style>
