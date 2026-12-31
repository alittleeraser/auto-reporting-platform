<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowRight, CircleCheck, Lock, User } from '@element-plus/icons-vue'
import BrandMark from '../components/BrandMark.vue'
import heroShot from '../assets/login-hero.png'
import { auth } from '../auth'
import { ApiError } from '../api'
import { clearRememberedLogin, loadRememberedLogin, saveRememberedLogin } from '../composables/rememberedLogin'

const route = useRoute()
const router = useRouter()
const form = reactive({ username: '', password: '' })
const rememberPassword = ref(false)
const loading = ref(false)
const errorMessage = ref('')

onMounted(() => {
  const saved = loadRememberedLogin()
  if (!saved) return
  form.username = saved.username
  form.password = saved.password
  rememberPassword.value = true
})

function handleRememberChange(value: string | number | boolean) {
  if (!value) clearRememberedLogin()
}

async function submit() {
  if (!form.username.trim() || !form.password) {
    errorMessage.value = '请输入账号和密码。'
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    const username = form.username.trim()
    const user = await auth.login(username, form.password)
    if (rememberPassword.value) saveRememberedLogin(username, form.password)
    else clearRememberedLogin()
    ElMessage.success(`欢迎回来，${user.displayName}`)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/workspaces'
    await router.replace(redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : '/workspaces')
  } catch (error) {
    errorMessage.value = error instanceof ApiError ? error.message : '登录失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

</script>

<template>
  <div class="login-page">
    <section class="hero-pane">
      <div class="hero-grid"></div>
      <div class="hero-glow glow-a"></div>
      <div class="hero-glow glow-b"></div>
      <div class="hero-inner">
        <div class="hero-brand">
          <span class="logo-frame"><BrandMark :size="38" /></span>
          <div>
            <div class="logo-name">自动填报平台</div>
            <div class="logo-en">AUTOMATED REPORTING PLATFORM</div>
          </div>
        </div>

        <div class="hero-main">
          <div class="hero-copy">
            <div class="hero-pill"><span></span>管理会计报告自动化</div>
            <h1>让每一张报表，<br />都有<span>据</span>可查。</h1>
            <p>
              从年度会计凭证、版本化数据集和手工填报出发，<br />
              把口径、计算、发布与快照连成一条清晰、可核验的报表生产线。
            </p>
            <div class="hero-features">
              <div class="feature"><span class="feature-icon"><CircleCheck /></span><div><strong>数据有源</strong><small>余额与损益、数据集、手工台账同源管理</small></div></div>
              <div class="feature"><span class="feature-icon"><CircleCheck /></span><div><strong>计算有据</strong><small>受控公式先预览再发布，正式结果自动留存快照</small></div></div>
              <div class="feature"><span class="feature-icon"><CircleCheck /></span><div><strong>成果可用</strong><small>固定表样、上下文表样与可继续编辑的 Excel 导出</small></div></div>
            </div>
          </div>

          <div class="hero-preview" aria-hidden="true">
            <div class="preview-window">
              <img :src="heroShot" alt="" draggable="false" />
            </div>
            <div class="preview-caption">
              <div><strong>固定表样 · 项目月度产值汇总表</strong><small>合成演示工作台预览</small></div>
              <div class="preview-tags"><span>受控公式</span><span>版本快照</span><span>Excel 导出</span></div>
            </div>
          </div>
        </div>

        <div class="hero-foot">FROM LEDGER TO REPORT · TRACEABLE BY DESIGN <span>© 2026</span></div>
      </div>
    </section>

    <section class="form-pane">
      <div class="form-top"><span class="env-dot"></span>统一身份登录</div>
      <div class="form-box">
        <div class="form-kicker">WELCOME BACK</div>
        <h2>登录工作台</h2>
        <p class="form-lead">请输入平台账号和密码登录。</p>

        <form class="login-form" @submit.prevent="submit">
          <label class="field-label" for="login-username">账号</label>
          <el-input id="login-username" v-model="form.username" size="large" placeholder="请输入账号" autocomplete="username" :prefix-icon="User" />
          <label class="field-label" for="login-password">密码</label>
          <el-input id="login-password" v-model="form.password" size="large" type="password" show-password placeholder="请输入密码" autocomplete="current-password" :prefix-icon="Lock" @keyup.enter="submit" />
          <div class="login-options">
            <el-checkbox v-model="rememberPassword" @change="handleRememberChange">记住密码</el-checkbox>
            <span class="remember-hint">仅保存在当前浏览器</span>
          </div>
          <transition name="error-fade">
            <div v-if="errorMessage" class="login-error"><span>!</span>{{ errorMessage }}</div>
          </transition>
          <el-button class="login-button" type="primary" size="large" native-type="submit" :loading="loading">
            {{ loading ? '正在进入…' : '进入工作台' }}
            <el-icon v-if="!loading" class="button-arrow"><ArrowRight /></el-icon>
          </el-button>
        </form>

      </div>
      <div class="form-foot">数据来源透明 · 加工过程受控 · 输出结果可核验</div>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  min-height: 100vh;
  background: #fff;
}

.hero-pane {
  position: relative;
  flex: 1.15;
  min-width: 610px;
  min-height: 760px;
  overflow: hidden;
  color: #fff;
  background: linear-gradient(142deg, #0d3a9a 0%, #1254cd 43%, #1e6fe5 76%, #3690f4 100%);
}

.hero-grid {
  position: absolute;
  inset: 0;
  opacity: 0.26;
  background-image: linear-gradient(rgba(255, 255, 255, 0.11) 1px, transparent 1px), linear-gradient(90deg, rgba(255, 255, 255, 0.11) 1px, transparent 1px);
  background-size: 54px 54px;
  mask-image: linear-gradient(125deg, #000 0%, rgba(0, 0, 0, 0.55) 46%, transparent 80%);
}

.hero-glow {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
  filter: blur(2px);
}

.glow-a {
  top: -240px;
  right: -170px;
  width: 650px;
  height: 650px;
  background: radial-gradient(circle, rgba(82, 197, 255, 0.36) 0%, rgba(52, 151, 255, 0.12) 38%, transparent 68%);
}

.glow-b {
  bottom: -280px;
  left: -130px;
  width: 670px;
  height: 670px;
  background: radial-gradient(circle, rgba(46, 168, 255, 0.25) 0%, transparent 67%);
}

.hero-inner {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  padding: 39px 56px 28px;
}

.hero-main {
  display: block;
}

.hero-brand {
  display: flex;
  align-items: center;
  gap: 11px;
}

.logo-frame {
  display: inline-flex;
  border-radius: 12px;
  box-shadow: 0 7px 20px rgba(1, 18, 65, 0.32), 0 0 0 1px rgba(255, 255, 255, 0.22);
}

.logo-name {
  font-size: 21px;
  font-weight: 720;
  letter-spacing: 0.1em;
  line-height: 1.2;
}

.logo-en {
  margin-top: 5px;
  color: rgba(223, 238, 255, 0.68);
  font-size: 8.5px;
  font-weight: 650;
  letter-spacing: 0.16em;
}

.hero-copy {
  max-width: 620px;
  margin-top: clamp(58px, 10vh, 110px);
}

.hero-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 29px;
  padding: 0 12px;
  color: #dceeff;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.11em;
  background: rgba(148, 216, 255, 0.1);
  border: 1px solid rgba(176, 227, 255, 0.28);
  border-radius: 20px;
}

.hero-pill span {
  width: 5px;
  height: 5px;
  background: #87e9ff;
  border-radius: 50%;
  box-shadow: 0 0 0 3px rgba(135, 233, 255, 0.16);
}

.hero-copy h1 {
  margin: 22px 0 17px;
  font-size: clamp(36px, 2.8vw, 54px);
  font-weight: 680;
  letter-spacing: -0.045em;
  line-height: 1.27;
  text-wrap: balance;
}

.hero-copy h1 span {
  position: relative;
  display: inline-block;
  margin: 0 2px;
  color: #a4e8ff;
}

.hero-copy h1 span::after {
  position: absolute;
  right: 0;
  bottom: 2px;
  left: 0;
  height: 5px;
  background: linear-gradient(90deg, rgba(115, 228, 255, 0.8), rgba(115, 228, 255, 0.16));
  border-radius: 10px;
  content: "";
}

.hero-copy p {
  margin: 0;
  color: rgba(226, 239, 255, 0.78);
  font-size: 14.5px;
  line-height: 1.95;
  letter-spacing: 0.015em;
}

.hero-features {
  display: grid;
  gap: 15px;
  margin-top: 34px;
}

.feature {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.feature-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  margin-top: 1px;
  color: #b7f0ff;
  background: rgba(180, 235, 255, 0.11);
  border: 1px solid rgba(164, 231, 255, 0.27);
  border-radius: 6px;
}

.feature-icon :deep(svg) {
  width: 13px;
  height: 13px;
}

.feature div {
  display: flex;
  flex-direction: column;
}

.feature strong {
  color: #f3f9ff;
  font-size: 13.5px;
  font-weight: 600;
}

.feature small {
  margin-top: 2px;
  color: rgba(209, 229, 255, 0.64);
  font-size: 12px;
}

.hero-preview {
  position: relative;
  display: none;
  justify-self: end;
  align-self: center;
  width: 100%;
  max-width: 420px;
  padding: 10px;
  color: #203650;
  background: rgba(255, 255, 255, 0.97);
  border: 1px solid rgba(255, 255, 255, 0.88);
  border-radius: 18px;
  box-shadow: 0 24px 54px rgba(3, 20, 75, 0.32), 0 0 0 5px rgba(255, 255, 255, 0.08);
  transform: rotate(-0.75deg);
  animation: float-card 7s ease-in-out infinite;
}

.preview-window {
  overflow: hidden;
  background: #fff;
  border: 1px solid #dce8f5;
  border-radius: 12px;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.6);
}

.preview-window img {
  display: block;
  width: 100%;
  height: auto;
  user-select: none;
  -webkit-user-drag: none;
}

.preview-caption {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 4px 2px;
}

.preview-caption > div:first-child {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.preview-caption strong {
  color: #183a5a;
  font-size: 12px;
  font-weight: 680;
  line-height: 1.4;
}

.preview-caption small {
  margin-top: 2px;
  color: #7b8fa7;
  font-size: 9.5px;
}

.preview-tags {
  display: flex;
  flex-shrink: 0;
  gap: 5px;
}

.preview-tags span {
  padding: 3px 6px;
  color: #175b91;
  font-size: 9px;
  font-weight: 600;
  background: #eaf4ff;
  border: 1px solid #d3e8fb;
  border-radius: 5px;
}

@keyframes float-card {
  0%, 100% { transform: rotate(-0.75deg) translateY(0); }
  50% { transform: rotate(-0.45deg) translateY(-5px); }
}

.hero-foot {
  display: flex;
  justify-content: space-between;
  margin-top: auto;
  color: rgba(211, 230, 255, 0.46);
  font-size: 9.5px;
  font-weight: 550;
  letter-spacing: 0.15em;
}

.hero-foot span {
  letter-spacing: 0.06em;
}

.form-pane {
  position: relative;
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-width: 520px;
  padding: 68px 50px 58px;
  background:
    radial-gradient(circle at 100% 0%, rgba(225, 240, 255, 0.8) 0%, transparent 36%),
    #fff;
}

.form-top {
  position: absolute;
  top: 37px;
  right: 43px;
  display: flex;
  align-items: center;
  gap: 7px;
  color: #8c9caf;
  font-size: 10.5px;
  font-weight: 550;
  letter-spacing: 0.06em;
}

.env-dot {
  width: 6px;
  height: 6px;
  background: #21bf8e;
  border-radius: 50%;
  box-shadow: 0 0 0 3px rgba(33, 191, 142, 0.12);
}

.form-top-divider {
  width: 1px;
  height: 9px;
  margin: 0 2px;
  background: #dce5ef;
}

.form-box {
  width: min(100%, 376px);
}

.form-kicker {
  color: #2b73df;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.18em;
}

.form-box h2 {
  margin: 9px 0 7px;
  color: #172d49;
  font-size: 29px;
  font-weight: 680;
  letter-spacing: -0.025em;
  line-height: 1.35;
}

.form-lead {
  margin: 0 0 27px;
  color: #8492a5;
  font-size: 13px;
}

.login-form {
  display: flex;
  flex-direction: column;
}

.field-label {
  margin: 0 0 7px;
  color: #3f536d;
  font-size: 12px;
  font-weight: 600;
}

.field-label:not(:first-child) {
  margin-top: 16px;
}

.login-form :deep(.el-input__wrapper) {
  min-height: 43px;
  padding: 0 12px;
  background: #fbfdff;
  border-radius: 7px;
}

.login-form :deep(.el-input__prefix) {
  margin-right: 4px;
  color: #8fa3bd;
}

.login-options {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 22px;
  margin-top: 12px;
}

.login-options :deep(.el-checkbox) {
  height: 22px;
  margin-right: 0;
  color: #566b83;
  font-weight: 500;
}

.login-options :deep(.el-checkbox__label) {
  padding-left: 7px;
  color: #566b83;
  font-size: 12px;
}

.remember-hint {
  color: #9aa9ba;
  font-size: 10.5px;
}

.login-error {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
  padding: 8px 10px;
  color: #b33d48;
  font-size: 12px;
  background: #fff4f4;
  border: 1px solid #ffdce0;
  border-radius: 6px;
}

.login-error span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 15px;
  height: 15px;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  background: #db626d;
  border-radius: 50%;
}

.login-button {
  width: 100%;
  height: 44px;
  margin-top: 17px;
  font-size: 14px;
  letter-spacing: 0.04em;
  border-radius: 7px;
}

.button-arrow {
  margin-left: 8px;
  transition: transform 0.18s ease;
}

.login-button:hover .button-arrow {
  transform: translateX(3px);
}

.form-foot {
  position: absolute;
  bottom: 27px;
  color: #a2afbe;
  font-size: 10px;
  letter-spacing: 0.04em;
}

.error-fade-enter-active,
.error-fade-leave-active {
  transition: opacity 0.18s ease;
}

.error-fade-enter-from,
.error-fade-leave-to {
  opacity: 0;
}

@media (min-width: 1550px) and (min-height: 740px) {
  .hero-inner {
    padding: 46px 56px 32px;
  }

  .hero-main {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(280px, 0.68fr);
    align-items: center;
    gap: clamp(28px, 2vw, 44px);
    margin-top: clamp(34px, 6vh, 68px);
  }

  .hero-copy {
    margin-top: 0;
    max-width: 620px;
  }

  .hero-preview {
    display: block;
  }
}

@media (prefers-reduced-motion: reduce) {
  .hero-preview {
    animation: none;
  }
}

@media (max-height: 760px) {
  .hero-copy {
    margin-top: 45px;
  }

  .hero-features {
    margin-top: 24px;
    gap: 10px;
  }
}

@media (max-width: 1180px) {
  .hero-pane {
    min-width: 530px;
    flex: 1;
  }

  .hero-inner {
    padding-left: 42px;
    padding-right: 42px;
  }

  .form-pane {
    min-width: 480px;
    padding-left: 42px;
    padding-right: 42px;
  }
}

@media (max-width: 900px) {
  .login-page {
    flex-direction: column;
  }

  .hero-pane {
    display: none;
  }

  .form-pane {
    min-width: 0;
    width: 100%;
    min-height: 100vh;
    padding: 84px 22px 64px;
  }

  .form-top {
    top: 26px;
    right: 22px;
  }

  .form-foot {
    right: 16px;
    bottom: 18px;
    left: 16px;
    text-align: center;
  }
}
</style>
