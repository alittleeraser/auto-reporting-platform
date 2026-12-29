<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown,
  Collection,
  Coin,
  DataAnalysis,
  Expand,
  Files,
  Fold,
  Connection,
  Share,
  Setting,
  SwitchButton,
  UserFilled,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { auth, can } from '../auth'
import BrandMark from '../components/BrandMark.vue'
import { api } from '../api'

const route = useRoute()
const router = useRouter()
const collapsed = ref(false)

const user = computed(() => auth.state.user)
const platformRoleLabels: Record<string, string> = { admin: '管理员', editor: '编辑用户', viewer: '查看用户' }
const roleLabel = computed(() => platformRoleLabels[String(user.value?.role || '')] || '用户')
const pageTitle = computed(() => String(route.meta.title || '工作概览'))
const section = computed(() => String(route.meta.section || '总览'))
const sectionPath = computed(() => String(route.meta.sectionPath || '/workspaces'))
const workspaceName = ref('')
const workspaceId = computed(() => Number(route.params.workspaceId) || null)
const crumbs = computed(() => {
  if (workspaceId.value) {
    const items = [
      { label: '自动填报平台', to: '/workspaces' },
      { label: '工作台', to: '/workspaces' },
      { label: '项目工作区', to: '/workspaces' },
      { label: workspaceName.value || `工作区 #${workspaceId.value}`, to: `/workspaces/${workspaceId.value}` },
    ]
    if (route.name !== 'workspace-detail') items.push({ label: pageTitle.value, to: route.fullPath.split('?')[0] })
    return items
  }
  return [
    { label: '自动填报平台', to: '/workspaces' },
    { label: section.value, to: sectionPath.value },
    { label: pageTitle.value, to: route.fullPath.split('?')[0] },
  ]
})

watch(workspaceId, async (id) => {
  if (!id) { workspaceName.value = ''; return }
  try {
    const items = (await api.workspaces()).items
    workspaceName.value = String(items.find((item: any) => Number(item.id) === id)?.name || `工作区 #${id}`)
  } catch { workspaceName.value = `工作区 #${id}` }
}, { immediate: true })

const navGroups = computed(() => {
  const groups: any[] = [
    {
      label: '工作台',
      items: [{ label: '项目工作区', path: '/workspaces', icon: Fold, match: '/workspaces' }],
    },
  ]
  const dataItems: any[] = [
    { label: '数据集', path: '/datasets', icon: Files, match: '/datasets' },
    { label: '公共变量', path: '/public-variables', icon: Share, match: '/public-variables' },
  ]
  if (can(user.value?.role, 'manageSources')) dataItems.push({ label: '数据库连接', path: '/data/sources', icon: Coin, match: '/data/sources' })
  if (can(user.value?.role, 'editManualInputs')) dataItems.push({ label: '手工录入表', path: '/manual-inputs', icon: Collection, match: '/manual-inputs' })
  groups.push({ label: '数据层', items: dataItems })
  groups.push({
    label: '输出层',
    items: [{ label: '表样工作台', path: '/context-templates', icon: DataAnalysis, match: '/context-templates' }],
  })
  if (can(user.value?.role, 'useMcp')) groups.push({ label: '外部接入', items: [{ label: 'MCP 接入与审批', path: '/mcp-access', icon: Connection, match: '/mcp-access' }] })
  if (can(user.value?.role, 'manageUsers')) groups.push({ label: '平台管理', items: [{ label: '用户管理', path: '/admin/users', icon: UserFilled, match: '/admin/users' }] })
  return groups
})

function isActive(match: string): boolean {
  if (match === '/workspaces') return route.path === '/workspaces' || route.path.startsWith('/workspaces/')
  if (match === '/manual-inputs') return route.path === match || route.path.startsWith('/manual-inputs/')
  return route.path === match
}

async function handleCommand(command: string) {
  if (command !== 'logout') return
  try {
    await auth.logout()
  } catch {
    // 即使服务端会话已失效，也清理本地状态并回到登录页。
  }
  ElMessage.success('已安全退出')
  router.replace('/login')
}
</script>

<template>
  <div class="app-shell" :class="{ 'is-collapsed': collapsed }">
    <aside class="sidebar">
      <router-link to="/workspaces" class="brand" aria-label="自动填报平台 · 项目工作区">
        <BrandMark :size="36" />
        <span class="brand-copy">
          <span class="brand-name">自动填报平台</span>
          <span class="brand-en">AUTOMATED REPORTING PLATFORM</span>
        </span>
      </router-link>

      <nav class="nav" aria-label="主导航">
        <div v-for="group in navGroups" :key="group.label" class="nav-group">
          <div class="nav-group-label">{{ group.label }}</div>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav-item"
            :class="{ active: isActive(item.match) }"
            :title="collapsed ? item.label : undefined"
          >
            <el-icon :size="17"><component :is="item.icon" /></el-icon>
            <span class="nav-text">{{ item.label }}</span>
            <span v-if="isActive(item.match)" class="nav-active-dot"></span>
          </router-link>
        </div>
      </nav>

      <div class="sidebar-bottom">
        <div class="sidebar-version" :title="collapsed ? '自动填报平台 0.1 · 演示版' : undefined">
          <span class="version-dot"></span>
          <span class="nav-text">自动填报平台 0.1 · 演示版</span>
        </div>
      </div>
    </aside>

    <div class="main-shell">
      <header class="topbar">
        <button class="collapse-btn" type="button" :aria-label="collapsed ? '展开导航' : '收起导航'" @click="collapsed = !collapsed">
          <el-icon :size="18"><component :is="collapsed ? Expand : Fold" /></el-icon>
        </button>
        <div class="breadcrumb">
          <template v-for="(item, index) in crumbs" :key="item.to + item.label">
            <span v-if="index" class="crumb-sep">/</span>
            <router-link :to="item.to" :class="index === crumbs.length - 1 ? 'crumb-current' : (index === 0 ? 'crumb-root' : 'crumb-section')" :aria-current="index === crumbs.length - 1 ? 'page' : undefined">{{ item.label }}</router-link>
          </template>
        </div>
        <div class="topbar-right">
          <el-dropdown trigger="click" @command="handleCommand">
            <button type="button" class="user-button">
              <span class="user-avatar">{{ user?.displayName?.slice(0, 1) || '自' }}</span>
              <span class="user-copy">
                <strong>{{ user?.displayName }}</strong>
                <small>{{ roleLabel }}</small>
              </span>
              <el-icon class="user-caret" :size="13"><ArrowDown /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  <el-icon><Setting /></el-icon>
                  {{ user?.username }} · {{ roleLabel }}
                </el-dropdown-item>
                <el-dropdown-item divided command="logout">
                  <el-icon><SwitchButton /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>
      <main class="page-content">
        <router-view v-slot="{ Component }">
          <transition name="page-fade" mode="out-in">
            <component :is="Component" :key="route.fullPath.split('?')[0]" />
          </transition>
        </router-view>
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  --sidebar-w: 222px;
}

.app-shell.is-collapsed {
  --sidebar-w: 74px;
}

.sidebar {
  position: fixed;
  inset: 0 auto 0 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  width: var(--sidebar-w);
  background: #fff;
  border-right: 1px solid #e3eaf3;
  box-shadow: 2px 0 14px rgba(29, 61, 108, 0.025);
  transition: width 0.22s ease;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 68px;
  padding: 0 19px;
  overflow: hidden;
  border-bottom: 1px solid #eef2f7;
  flex-shrink: 0;
}

.brand-copy {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
  white-space: nowrap;
  transition: opacity 0.15s ease;
}

.brand-name {
  color: #153b73;
  font-size: 19px;
  font-weight: 730;
  letter-spacing: 0.025em;
}

.brand-en {
  margin-top: 5px;
  color: #8291a7;
  font-size: 7px;
  font-weight: 650;
  letter-spacing: 0.035em;
}

.nav {
  flex: 1;
  padding: 14px 10px 10px;
  overflow-y: auto;
  overflow-x: hidden;
}

.nav-group + .nav-group {
  margin-top: 10px;
}

.nav-group-label {
  height: 28px;
  padding: 0 12px;
  color: #98a5b7;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  line-height: 28px;
  white-space: nowrap;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
  height: 40px;
  margin: 2px 0;
  padding: 0 13px;
  color: #455872;
  font-size: 13.5px;
  font-weight: 520;
  border-radius: 7px;
  white-space: nowrap;
  transition: background 0.15s ease, color 0.15s ease;
}

.nav-item:hover {
  color: #1d5fc8;
  background: #f4f8ff;
}

.nav-item.active {
  color: #1761d8;
  font-weight: 650;
  background: linear-gradient(90deg, #e7f2ff 0%, #eff7ff 100%);
  box-shadow: inset 0 0 0 1px rgba(196, 221, 255, 0.45);
}

.nav-item.active::before {
  position: absolute;
  top: 10px;
  bottom: 10px;
  left: -10px;
  width: 3px;
  background: linear-gradient(180deg, #2b84fb, #1b62dd);
  border-radius: 0 3px 3px 0;
  content: "";
}

.nav-text {
  overflow: hidden;
  transition: opacity 0.14s ease;
}

.nav-active-dot {
  width: 5px;
  height: 5px;
  margin-left: auto;
  background: #3d8af4;
  border-radius: 50%;
  box-shadow: 0 0 0 3px rgba(61, 138, 244, 0.13);
}

.sidebar-bottom {
  padding: 10px 12px 14px;
  overflow: hidden;
}

.sidebar-note {
  position: relative;
  margin: 0 2px 12px;
  padding: 15px 14px 14px;
  overflow: hidden;
  color: #fff;
  background: linear-gradient(145deg, #1e63ce 0%, #1a51b7 58%, #163f94 100%);
  border-radius: 10px;
  box-shadow: 0 8px 18px rgba(26, 82, 183, 0.18);
}

.note-orbit {
  position: absolute;
  border: 1px solid rgba(141, 198, 255, 0.22);
  border-radius: 50%;
}

.orbit-one {
  top: -28px;
  right: -27px;
  width: 95px;
  height: 95px;
}

.orbit-two {
  top: -2px;
  right: -2px;
  width: 46px;
  height: 46px;
  background: rgba(42, 143, 255, 0.2);
}

.note-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  margin-bottom: 10px;
  color: #dcecff;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 7px;
}

.note-title {
  position: relative;
  margin-bottom: 5px;
  font-size: 12.5px;
  font-weight: 650;
  letter-spacing: 0.01em;
}

.note-desc {
  color: rgba(226, 239, 255, 0.75);
  font-size: 11px;
  line-height: 1.75;
}

.sidebar-version {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 28px;
  padding: 0 9px;
  color: #8896a9;
  font-size: 11px;
  white-space: nowrap;
}

.version-dot {
  width: 6px;
  height: 6px;
  background: #33c592;
  border-radius: 50%;
  box-shadow: 0 0 0 3px rgba(51, 197, 146, 0.12);
  flex-shrink: 0;
}

.main-shell {
  min-width: 0;
  min-height: 100vh;
  margin-left: var(--sidebar-w);
  transition: margin-left 0.22s ease;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  height: 62px;
  padding: 0 24px 0 14px;
  background: rgba(255, 255, 255, 0.96);
  border-bottom: 1px solid #e8eef6;
  backdrop-filter: blur(10px);
}

.collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  margin-right: 8px;
  color: #61728a;
  background: transparent;
  border: 0;
  border-radius: 7px;
}

.collapse-btn:hover {
  color: var(--brand);
  background: #f0f6ff;
}

.breadcrumb {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 13px;
}

.crumb-root {
  color: #7b8da5;
}

.breadcrumb a {
  text-decoration: none;
  border-radius: 4px;
  transition: color 0.15s, background 0.15s;
}

.breadcrumb a:hover {
  color: #1f67c9;
  background: #edf5ff;
}

.breadcrumb a:focus-visible {
  outline: 2px solid #79aef3;
  outline-offset: 2px;
}

.crumb-sep {
  color: #bdc8d6;
  font-size: 12px;
}

.crumb-section {
  color: #5e718b;
}

.crumb-current {
  color: #223a59;
  font-weight: 620;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-left: auto;
}

.top-status {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 10px;
  color: #277065;
  font-size: 11.5px;
  background: #effaf7;
  border: 1px solid #d5f0e8;
  border-radius: 20px;
}

.pulse-dot {
  width: 6px;
  height: 6px;
  background: #1eb98a;
  border-radius: 50%;
  box-shadow: 0 0 0 3px rgba(30, 185, 138, 0.13);
}

.top-divider {
  width: 1px;
  height: 22px;
  background: #e4ebf4;
}

.user-button {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 4px 5px;
  color: inherit;
  background: transparent;
  border: 0;
  border-radius: 8px;
}

.user-button:hover {
  background: #f4f8fd;
}

.user-avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  color: #fff;
  font-size: 13px;
  font-weight: 650;
  background: linear-gradient(145deg, #4c9bff 0%, #246fe1 100%);
  border: 2px solid #fff;
  border-radius: 50%;
  box-shadow: 0 0 0 1px #d5e4f9, 0 3px 7px rgba(36, 111, 225, 0.18);
}

.user-copy {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.25;
}

.user-copy strong {
  color: #263d5b;
  font-size: 12.5px;
  font-weight: 620;
}

.user-copy small {
  margin-top: 2px;
  color: #91a0b3;
  font-size: 10.5px;
}

.user-caret {
  margin-left: 2px;
  color: #8b9bb0;
}

.tab-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 40px;
  padding: 0 24px;
  background: #fff;
  border-bottom: 1px solid #e4ebf4;
}

.current-tab {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 29px;
  padding: 0 11px;
  color: #1a61d6;
  font-size: 12px;
  font-weight: 600;
  background: #edf5ff;
  border: 1px solid #d5e6ff;
  border-radius: 5px;
}

.current-tab i {
  width: 5px;
  height: 5px;
  margin-left: 4px;
  background: #3183f5;
  border-radius: 50%;
}

.tab-strip-right {
  display: flex;
  align-items: center;
  gap: 10px;
  color: #93a0b2;
  font-size: 11.5px;
}

.tab-strip-sep {
  width: 1px;
  height: 11px;
  background: #dfe6ef;
}

.page-content {
  padding: 22px 24px 38px;
}

.app-shell.is-collapsed .brand {
  padding: 0 19px;
}

.app-shell.is-collapsed .brand-copy,
.app-shell.is-collapsed .nav-group-label,
.app-shell.is-collapsed .nav-text,
.app-shell.is-collapsed .nav-active-dot,
.app-shell.is-collapsed .sidebar-note {
  display: none;
}

.app-shell.is-collapsed .nav-group + .nav-group {
  padding-top: 9px;
  border-top: 1px solid #edf2f8;
}

.app-shell.is-collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.app-shell.is-collapsed .nav-item.active::before {
  left: -10px;
}

.app-shell.is-collapsed .sidebar-version {
  justify-content: center;
  padding: 0;
}

.page-fade-enter-active,
.page-fade-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}

.page-fade-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

.page-fade-leave-to {
  opacity: 0;
}

@media (max-width: 1280px) {
  .page-content {
    padding: 18px 18px 32px;
  }

  .topbar,
  .tab-strip {
    padding-left: 16px;
    padding-right: 18px;
  }

  .top-status {
    display: none;
  }
}

@media (max-width: 900px) {
  .app-shell {
    --sidebar-w: 72px;
  }

  .brand {
    padding: 0 16px;
  }

  .brand-copy,
  .nav-group-label,
  .nav-text,
  .nav-active-dot,
  .sidebar-note {
    display: none;
  }

  .nav-group + .nav-group {
    padding-top: 9px;
    border-top: 1px solid #edf2f8;
  }

  .nav-item {
    justify-content: center;
    padding: 0;
  }

  .topbar {
    padding-left: 10px;
    padding-right: 10px;
  }

  .breadcrumb {
    min-width: 0;
    overflow: hidden;
    white-space: nowrap;
  }

  .crumb-root,
  .crumb-section,
  .crumb-sep {
    display: none;
  }

  .user-copy {
    display: none;
  }

  .page-content {
    padding: 14px 12px 28px;
    overflow-x: auto;
  }
}
</style>
