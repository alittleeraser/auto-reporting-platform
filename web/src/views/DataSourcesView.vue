<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ArrowRight,
  CircleCheck,
  Coin,
  Lock,
  Plus,
  RefreshRight,
  Warning,
} from '@element-plus/icons-vue'
import { api, ApiError } from '../api'
import { auth, can } from '../auth'
import { fmtShortDateTime } from '../format'

const sources = ref<any[]>([])
const loading = ref(true)
const error = ref('')
const testingId = ref<number | null>(null)
const dialogVisible = ref(false)
const submitting = ref(false)
const formError = ref('')
const isAdmin = computed(() => can(auth.state.user?.role, 'manageSources'))

const form = reactive({
  name: '',
  server: '.\\SQLEXPRESS',
  databaseName: '',
  authMode: 'trusted',
  username: '',
  password: '',
  description: '',
})

const authLabel = (mode: string) => (mode === 'sql' ? 'SQL Server 账号密码' : 'Windows 集成认证')
const statusLabel = (status: string | null) =>
  status === 'success' ? '连接正常' : status === 'failed' ? '连接异常' : '尚未检测'

async function load() {
  loading.value = true
  error.value = ''
  try {
    sources.value = (await api.sources()).items
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '加载数据源失败。'
  } finally {
    loading.value = false
  }
}

async function test(source: any) {
  testingId.value = source.id
  try {
    const response = await api.testSource(source.id)
    const index = sources.value.findIndex((item) => item.id === source.id)
    if (index >= 0) sources.value[index] = response.source
    if (response.ok) ElMessage.success(`「${source.name}」连接测试通过`)
    else ElMessage.error(response.message || '连接测试未通过')
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '连接测试失败')
  } finally {
    testingId.value = null
  }
}

function resetForm() {
  Object.assign(form, {
    name: '',
    server: '.\\SQLEXPRESS',
    databaseName: '',
    authMode: 'trusted',
    username: '',
    password: '',
    description: '',
  })
  formError.value = ''
}

function openDialog() {
  resetForm()
  dialogVisible.value = true
}

async function submit() {
  formError.value = ''
  if (!form.name.trim() || !form.server.trim() || !form.databaseName.trim()) {
    formError.value = '请填写数据源名称、服务器和数据库名。'
    return
  }
  if (form.authMode === 'sql' && (!form.username.trim() || !form.password)) {
    formError.value = 'SQL Server 认证需要填写账号和密码。'
    return
  }
  submitting.value = true
  try {
    await api.createSource({ ...form })
    ElMessage.success('数据源已登记，可以在列表中测试连接')
    dialogVisible.value = false
    await load()
  } catch (e) {
    formError.value = e instanceof ApiError ? e.message : '登记失败，请稍后重试。'
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="sources-page page-wrap">
    <div class="page-heading">
      <div>
        <div class="page-kicker">Data connection</div>
        <h1 class="page-title">全局连接</h1>
        <p class="page-desc">这里只维护数据库连接、只读凭据与连通性。项目特有的手工指标、Excel 数据和取数口径，请进入对应「项目工作区」维护。</p>
      </div>
      <el-tooltip :disabled="isAdmin" content="只读账号不能登记或测试数据源" placement="bottom">
        <span><el-button type="primary" :disabled="!isAdmin" @click="openDialog"><el-icon><Plus /></el-icon>登记数据源</el-button></span>
      </el-tooltip>
    </div>

    <div v-if="error" class="load-error surface-card"><el-icon :size="20"><Warning /></el-icon><span>{{ error }}</span><el-button plain @click="load">重新加载</el-button></div>

    <section v-else class="surface-card sources-card">
      <div class="section-head">
        <h2 class="section-title"><span class="title-icon"><el-icon><Coin /></el-icon></span>已登记的数据源 <span class="count-badge">{{ sources.length }}</span></h2>
        <span class="section-subtitle">演示环境沿用 <code>.\SQLEXPRESS</code> + Windows 集成认证</span>
      </div>
      <div v-loading="loading" class="sources-body">
        <div v-if="sources.length" class="sources-table-wrap">
          <table class="sources-table">
            <thead><tr><th>数据源名称</th><th>连接位置</th><th>认证方式</th><th>平台如何取数使用</th><th>最近检测</th><th class="ta-r">操作</th></tr></thead>
            <tbody>
              <tr v-for="source in sources" :key="source.id">
                <td>
                  <div class="source-name-cell">
                    <span class="db-icon"><el-icon :size="18"><Coin /></el-icon></span>
                    <div><strong>{{ source.name }}</strong><span class="mono">{{ source.code }}</span></div>
                  </div>
                </td>
                <td>
                  <div class="conn-main">{{ source.server }}</div>
                  <div class="conn-sub">数据库 <span class="mono">{{ source.databaseName }}</span></div>
                </td>
                <td>
                  <span class="auth-tag"><el-icon><Lock /></el-icon>{{ authLabel(source.authMode) }}</span>
                  <div class="conn-sub">{{ source.authMode === 'sql' ? `账号：${source.username}` : '凭据不下发浏览器' }}</div>
                </td>
                <td>
                  <div class="source-usage"><span class="usage-state" :class="{ active: source.usage?.status === '在使用' }">{{ source.usage?.status || '已登记' }}</span><em class="usage-kind">{{ source.usage?.kind }}</em><strong>{{ source.usage?.title }}</strong></div>
                  <div class="conn-sub usage-detail">{{ source.usage?.detail }}</div>
                </td>
                <td>
                  <span class="test-status" :class="source.lastTestStatus || 'idle'">
                    <el-icon v-if="source.lastTestStatus === 'success'"><CircleCheck /></el-icon>
                    <el-icon v-else-if="source.lastTestStatus === 'failed'"><Warning /></el-icon>
                    <i v-else></i>{{ statusLabel(source.lastTestStatus) }}
                  </span>
                  <div class="conn-sub">{{ source.lastTestAt ? fmtShortDateTime(source.lastTestAt) : '登记后尚未检测' }}</div>
                </td>
                <td class="ta-r">
                  <el-button v-if="isAdmin" plain size="small" :loading="testingId === source.id" @click="test(source)">测试连接</el-button>
                  <span v-else class="viewer-hint">只读查看</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="!loading" class="empty-state">
          <span class="empty-icon"><el-icon :size="26"><Coin /></el-icon></span>
          <div class="empty-title">还没有登记数据源</div>
          <div class="empty-desc">数据管理员可以登记 SQL Server 实例；报表定义通过数据源编码引用它。</div>
        </div>
        <div v-if="sources.length" class="source-meta-foot">
          <span><el-icon><Lock /></el-icon>连接密码使用本机密钥加密保存，接口与日志均不返回明文。</span>
          <span>最近检测：{{ sources[0].lastTestMessage || '尚未执行连接测试' }}</span>
        </div>
      </div>
    </section>

    <div class="source-flow">
      <div class="flow-step"><span>01</span><div><strong>登记数据源</strong><small>明确服务器、数据库与认证方式</small></div></div>
      <el-icon><ArrowRight /></el-icon>
      <div class="flow-step"><span>02</span><div><strong>只读取数</strong><small>按报表定义执行受控查询</small></div></div>
      <el-icon><ArrowRight /></el-icon>
      <div class="flow-step"><span>03</span><div><strong>进入现场加工</strong><small>仅必要的行列进入本次运行内存</small></div></div>
    </div>

    <el-dialog v-model="dialogVisible" width="548px" title="登记 SQL Server 数据源" :close-on-click-modal="false">
      <div class="dialog-lead">登记后可在列表中测试连接。新数据源可供后续报表定义引用，不会自动改变现有报表口径。</div>
      <el-form label-position="top" class="source-form" @submit.prevent="submit">
        <div class="form-grid two">
          <el-form-item label="数据源名称" required><el-input v-model="form.name" maxlength="120" placeholder="例如：项目成本业务库" /></el-form-item>
          <el-form-item label="服务器 / 实例" required><el-input v-model="form.server" maxlength="200" placeholder=".\SQLEXPRESS" /></el-form-item>
        </div>
        <div class="form-grid two">
          <el-form-item label="数据库名" required><el-input v-model="form.databaseName" maxlength="120" placeholder="输入数据库名称" /></el-form-item>
          <el-form-item label="认证方式" required>
            <el-radio-group v-model="form.authMode"><el-radio-button value="trusted">Windows 集成认证</el-radio-button><el-radio-button value="sql">SQL 账号</el-radio-button></el-radio-group>
          </el-form-item>
        </div>
        <div v-if="form.authMode === 'sql'" class="form-grid two">
          <el-form-item label="账号" required><el-input v-model="form.username" maxlength="120" placeholder="只读查询账号" /></el-form-item>
          <el-form-item label="密码" required><el-input v-model="form.password" type="password" show-password placeholder="仅加密保存在服务端" /></el-form-item>
        </div>
        <el-form-item label="用途说明"><el-input v-model="form.description" type="textarea" :rows="2" maxlength="500" show-word-limit placeholder="说明该数据源包含哪些业务数据（选填）" /></el-form-item>
        <div v-if="formError" class="form-error"><el-icon><Warning /></el-icon>{{ formError }}</div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">登记数据源</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-heading .el-button {
  height: 36px;
}

.page-heading .el-icon {
  margin-right: 5px;
}

.source-principle {
  display: flex;
  align-items: center;
  gap: 11px;
  margin-bottom: 15px;
  padding: 12px 15px;
  color: #456583;
  background: linear-gradient(90deg, #f0f7ff 0%, #f8fbff 65%, #fff 100%);
  border: 1px solid #d9e8fb;
  border-radius: 9px;
}

.principle-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  color: #1c65d8;
  background: #e1efff;
  border-radius: 9px;
  flex-shrink: 0;
}

.source-principle > div:nth-child(2) {
  display: flex;
  flex: 1;
  flex-direction: column;
}

.source-principle strong {
  font-size: 12px;
  font-weight: 650;
}

.source-principle span {
  margin-top: 1px;
  color: #7d94ae;
  font-size: 11px;
  line-height: 1.6;
}

.principle-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  color: #28705e !important;
  font-size: 10px !important;
  font-weight: 550;
  background: #eaf9f3;
  border: 1px solid #c9efdf;
  border-radius: 20px;
  white-space: nowrap;
}

.principle-badge i {
  width: 5px;
  height: 5px;
  background: #1ab486;
  border-radius: 50%;
}

.load-error {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 17px 20px;
  color: #b34751;
}

.load-error span {
  flex: 1;
}

.sources-card {
  overflow: hidden;
}

.count-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 21px;
  height: 20px;
  padding: 0 6px;
  color: #2a6ed9;
  font-family: var(--font-number);
  font-size: 10px;
  font-weight: 650;
  background: #e6f1ff;
  border: 1px solid #d2e5ff;
  border-radius: 5px;
}

.section-subtitle code {
  color: #5f7ea4;
  font-family: "Cascadia Code", Consolas, monospace;
  font-size: 10.5px;
}

.sources-body {
  min-height: 180px;
}

.sources-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.sources-table th {
  height: 39px;
  padding: 0 20px;
  color: #8295ad;
  font-size: 11px;
  font-weight: 600;
  text-align: left;
  background: #fbfdff;
  border-bottom: 1px solid #e9eff6;
}

.sources-table td {
  height: 76px;
  padding: 12px 20px;
  border-bottom: 1px solid #edf2f8;
  vertical-align: middle;
}

.sources-table tbody tr:hover td {
  background: #fbfdff;
}

.ta-r {
  text-align: right !important;
}

.source-name-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.db-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  color: #1d67da;
  background: linear-gradient(145deg, #edf5ff, #deedff);
  border: 1px solid #d2e4fc;
  border-radius: 9px;
}

.source-name-cell div {
  display: flex;
  flex-direction: column;
  line-height: 1.45;
}

.source-name-cell strong {
  color: #2c4565;
  font-size: 12.5px;
  font-weight: 650;
}

.source-name-cell div span {
  margin-top: 3px;
  color: #7b91ac;
  font-size: 10px;
}

.conn-main {
  color: #3d5878;
  font-family: "Cascadia Code", Consolas, monospace;
  font-size: 11px;
}

.conn-sub {
  margin-top: 3px;
  color: #91a1b4;
  font-size: 10.5px;
}

.conn-sub .mono {
  color: #6782a3;
  font-size: 10px;
}

.auth-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #3f5f83;
  font-size: 11.5px;
}

.auth-tag .el-icon {
  color: #7b9bc1;
  font-size: 12px;
}

.test-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 7px;
  font-size: 10.5px;
  font-weight: 600;
  border: 1px solid transparent;
  border-radius: 5px;
}

.test-status.success { color: #087e5e; background: #eaf9f2; border-color: #c8eedc; }
.test-status.failed { color: #b63e4a; background: #fff1f2; border-color: #ffd6da; }
.test-status.idle { color: #6b7e95; background: #f2f6fa; border-color: #e1e9f2; }

.test-status i {
  width: 4px;
  height: 4px;
  background: currentColor;
  border-radius: 50%;
}

.viewer-hint {
  color: #9aa9ba;
  font-size: 11px;
}

.source-meta-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 15px;
  padding: 10px 20px;
  color: #8b9eb4;
  font-size: 10.5px;
  background: #fbfdff;
}

.source-meta-foot span {
  display: flex;
  align-items: center;
  gap: 5px;
}

.source-meta-foot .el-icon {
  color: #6895d4;
}

.source-flow {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 22px;
  margin-top: 17px;
  padding: 7px 10px;
}

.source-flow > .el-icon {
  color: #b6c6d9;
  font-size: 15px;
}

.flow-step {
  display: flex;
  align-items: center;
  gap: 9px;
}

.flow-step > span {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  color: #2b6dcf;
  font-family: var(--font-number);
  font-size: 9px;
  font-weight: 650;
  background: #e9f3ff;
  border: 1px solid #d5e6ff;
  border-radius: 8px;
}

.flow-step div {
  display: flex;
  flex-direction: column;
  line-height: 1.45;
}

.flow-step strong {
  color: #506987;
  font-size: 11px;
  font-weight: 600;
}

.flow-step small {
  color: #96a6b8;
  font-size: 10px;
}

.dialog-lead {
  margin-bottom: 16px;
  padding: 9px 11px;
  color: #5d7b9d;
  font-size: 11.5px;
  line-height: 1.7;
  background: #f3f8ff;
  border: 1px solid #e1edfc;
  border-radius: 7px;
}

.source-form :deep(.el-form-item) {
  margin-bottom: 15px;
}

.source-form :deep(.el-form-item__label) {
  margin-bottom: 4px;
  padding: 0;
  color: #4b617d;
  font-size: 11.5px;
  font-weight: 550;
  line-height: 1.5;
}

.form-grid.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 13px;
}

.form-error {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  color: #ad3e49;
  font-size: 11.5px;
  background: #fff3f4;
  border: 1px solid #ffd6da;
  border-radius: 6px;
}
.source-usage{display:flex;align-items:center;gap:6px;margin-bottom:3px}.usage-kind{padding:1px 5px;color:#3473b9;font-size:9px;font-style:normal;white-space:nowrap;background:#eef6ff;border:1px solid #d5e7fa;border-radius:5px}.source-usage strong{color:#355b80;font-size:11px;font-weight:600}.usage-state{padding:2px 6px;color:#8b6a32;font-size:9px;white-space:nowrap;background:#fff7e5;border:1px solid #f0dfb8;border-radius:8px}.usage-state.active{color:#16735b;background:#e8f7f0;border-color:#c4ead9}.usage-detail{max-width:380px;line-height:1.65;white-space:normal}
</style>
