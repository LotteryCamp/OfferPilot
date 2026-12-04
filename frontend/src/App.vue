<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { useWorkspace } from './app/useWorkspace'
import workspaceMark from './assets/offerpilot-mark.png'
import { createSessionExpiryTimer } from './modules/auth/sessionExpiry'
import { useAuthStore } from './modules/auth/store'
import type { Matter } from './modules/matters/types'
import { loginLocation } from './router/auth-navigation'
import { matterPath } from './router/paths'
import AppIcon from './shared/ui/AppIcon.vue'
import StatePanel from './shared/ui/StatePanel.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const isMatter = computed(() => typeof route.params.matterId === 'string')
const currentMatterId = computed(() =>
  typeof route.params.matterId === 'string' ? route.params.matterId.toLowerCase() : undefined,
)
const userInitial = computed(() => (auth.user?.display_name ?? '?').trim().slice(0, 1) || '?')
const { mattersApi } = useWorkspace()
const workspaceShortcuts = shallowRef<Matter[]>([])
let shortcutSequence = 0
let shortcutController: AbortController | undefined

function isCurrentWorkspace(matter: Matter) {
  return matter.id.toLowerCase() === currentMatterId.value
}

async function loadWorkspaceShortcuts() {
  if (!mattersApi) return
  const current = ++shortcutSequence
  shortcutController?.abort()
  const request = new AbortController()
  shortcutController = request
  try {
    const matters = await mattersApi.list(request.signal)
    if (current === shortcutSequence) workspaceShortcuts.value = matters
  } catch {
    // 读取失败时保留上一份列表，侧栏不打断当前页面。
  }
}

watch(
  () => [auth.status === 'authenticated', currentMatterId.value] as const,
  ([authenticated]) => {
    if (!authenticated) {
      workspaceShortcuts.value = []
      return
    }
    void loadWorkspaceShortcuts()
  },
  { immediate: true },
)
const sidebarRef = ref<HTMLElement | null>(null)
const menuOpen = ref(false)
const SIDEBAR_COLLAPSED_KEY = 'offerpilot.sidebar.collapsed'
const sidebarCollapsed = ref(readSidebarCollapsed())
const ACCOUNT_MENU_WIDTH = 232
const accountTriggerRef = ref<HTMLButtonElement | null>(null)
const accountMenuRef = ref<HTMLElement | null>(null)
const accountMenuOpen = ref(false)
const accountMenuStyle = ref<Record<string, string>>({})

function readSidebarCollapsed() {
  try {
    return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === 'true'
  } catch {
    return false
  }
}

function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  try {
    localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(sidebarCollapsed.value))
  } catch {
    // 存储不可用时仅在当前页面保留折叠状态。
  }
}

function positionAccountMenu() {
  const trigger = accountTriggerRef.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const gap = 8
  if (sidebarCollapsed.value && window.innerWidth > 700) {
    accountMenuStyle.value = {
      width: `${ACCOUNT_MENU_WIDTH}px`,
      left: `${Math.min(rect.right + gap, window.innerWidth - ACCOUNT_MENU_WIDTH - gap)}px`,
      bottom: `${window.innerHeight - rect.bottom}px`,
    }
    return
  }
  accountMenuStyle.value = {
    width: `${ACCOUNT_MENU_WIDTH}px`,
    left: `${Math.min(
      Math.max(rect.right - ACCOUNT_MENU_WIDTH, gap),
      window.innerWidth - ACCOUNT_MENU_WIDTH - gap,
    )}px`,
    bottom: `${window.innerHeight - rect.top + gap}px`,
  }
}

async function toggleAccountMenu() {
  if (accountMenuOpen.value) {
    accountMenuOpen.value = false
    return
  }
  positionAccountMenu()
  accountMenuOpen.value = true
  await nextTick()
  accountMenuRef.value?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
}

function accountMenuKeydown(event: KeyboardEvent) {
  const items = [
    ...(accountMenuRef.value?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []),
  ]
  if (!items.length || (event.key !== 'ArrowDown' && event.key !== 'ArrowUp')) return
  event.preventDefault()
  const index = items.indexOf(document.activeElement as HTMLElement)
  const step = event.key === 'ArrowDown' ? 1 : -1
  items[(index + step + items.length) % items.length]?.focus()
}

function closeAccountMenuOnResize() {
  accountMenuOpen.value = false
}

watch(
  () => route.fullPath,
  () => {
    menuOpen.value = false
    accountMenuOpen.value = false
  },
)

function closeMenuOnPointer(event: PointerEvent) {
  const target = event.target
  if (!(target instanceof Node)) return
  const insideAccount =
    accountTriggerRef.value?.contains(target) || accountMenuRef.value?.contains(target)
  if (accountMenuOpen.value && !insideAccount) accountMenuOpen.value = false
  if (!menuOpen.value) return
  if (insideAccount || sidebarRef.value?.contains(target)) return
  menuOpen.value = false
}

function closeMenuOnKey(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  if (accountMenuOpen.value) {
    accountMenuOpen.value = false
    accountTriggerRef.value?.focus()
    return
  }
  menuOpen.value = false
}

onMounted(() => {
  document.addEventListener('pointerdown', closeMenuOnPointer)
  document.addEventListener('keydown', closeMenuOnKey)
  window.addEventListener('resize', closeAccountMenuOnResize)
})

watch(
  () => auth.status,
  async (status) => {
    if (status === 'anonymous' && route.name && !route.meta.public) {
      const destination = loginLocation(
        route.fullPath,
        auth.problem?.code === 'authentication_required',
      )
      await nextTick()
      if (auth.status === 'anonymous' && !route.meta.public) {
        await router.replace(destination)
      }
    }
  },
)

const readSessionExpiry = () =>
  auth.status === 'authenticated' ? auth.session?.expires_at : undefined
const sessionExpiryTimer = createSessionExpiryTimer(readSessionExpiry, () => auth.restoreSession())
watch(readSessionExpiry, sessionExpiryTimer.refresh, { immediate: true })
const stopSessionSync = auth.watchSessionChanges()
function checkVisibleSession() {
  if (document.visibilityState === 'visible') auth.synchronizeSession()
}
function checkRestoredPage(event: PageTransitionEvent) {
  if (event.persisted) void auth.restoreSession()
  else auth.synchronizeSession()
}
window.addEventListener('pageshow', checkRestoredPage)
window.addEventListener('focus', checkVisibleSession)
document.addEventListener('visibilitychange', checkVisibleSession)
onUnmounted(() => {
  stopSessionSync()
  sessionExpiryTimer.dispose()
  window.removeEventListener('pageshow', checkRestoredPage)
  window.removeEventListener('focus', checkVisibleSession)
  document.removeEventListener('visibilitychange', checkVisibleSession)
  document.removeEventListener('pointerdown', closeMenuOnPointer)
  document.removeEventListener('keydown', closeMenuOnKey)
  window.removeEventListener('resize', closeAccountMenuOnResize)
})

async function logout() {
  if (await auth.logout()) await router.replace({ name: 'login' })
}
</script>

<template>
  <el-config-provider :locale="zhCn">
    <RouterView v-if="route.meta.public" :key="String(route.name)" />
    <div
      v-else-if="auth.status === 'authenticated' && auth.user"
      :key="auth.workspaceVersion"
      class="app-shell"
    >
      <a class="skip-link" href="#main-content">跳到主要内容</a>
      <aside
        ref="sidebarRef"
        class="sidebar"
        :class="{ collapsed: sidebarCollapsed }"
        aria-label="工作区侧栏"
      >
        <div class="sidebar-head">
          <RouterLink
            class="brand"
            to="/matters"
            aria-label="OfferPilot · 事项工作台"
            :title="sidebarCollapsed ? 'OfferPilot' : undefined"
          >
            <img :src="workspaceMark" class="brand-mark" width="84" height="84" alt="" />
            <span class="brand-text">
              <strong>OfferPilot</strong>
            </span>
          </RouterLink>
          <button
            type="button"
            class="sidebar-collapse-toggle"
            aria-controls="sidebar-menu"
            :aria-expanded="!sidebarCollapsed"
            :aria-label="sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
            :title="sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
            @click="toggleSidebar"
          >
            <AppIcon :name="sidebarCollapsed ? 'chevron-right' : 'chevron-left'" :size="18" />
          </button>
          <button
            type="button"
            class="sidebar-menu-toggle"
            aria-controls="sidebar-menu"
            :aria-expanded="menuOpen"
            :aria-label="menuOpen ? '关闭菜单' : '打开菜单'"
            @click="menuOpen = !menuOpen"
          >
            <AppIcon :name="menuOpen ? 'close' : 'menu'" :size="20" />
          </button>
        </div>
        <div id="sidebar-menu" class="sidebar-menu" :class="{ open: menuOpen }">
          <p class="space-label">个人空间</p>
          <nav class="primary-nav" aria-label="主导航">
            <RouterLink
              :class="{
                'nav-active': route.name === 'matters' || route.name === 'matter-new' || isMatter,
              }"
              to="/matters"
              :title="sidebarCollapsed ? '事项工作台' : undefined"
            >
              <AppIcon name="workbench" /><span class="nav-label">事项工作台</span>
            </RouterLink>
            <RouterLink
              :class="{ 'nav-active': route.name === 'timeline' }"
              to="/timeline"
              :title="sidebarCollapsed ? '时间总览' : undefined"
            >
              <AppIcon name="calendar" /><span class="nav-label">时间总览</span>
            </RouterLink>
            <RouterLink
              :class="{ 'nav-active': route.name === 'facts' }"
              to="/facts"
              :title="sidebarCollapsed ? '个人事实库' : undefined"
            >
              <AppIcon name="archive" /><span class="nav-label">个人事实库</span>
            </RouterLink>
          </nav>
          <template v-if="auth.user.account_type === 'admin'">
            <p class="space-label">系统管理</p>
            <nav class="primary-nav" aria-label="系统管理">
              <RouterLink
                :class="{ 'nav-active': route.name === 'admin-source-sites' }"
                to="/admin/source-sites"
                :title="sidebarCollapsed ? '官方站点' : undefined"
              >
                <AppIcon name="search" /><span class="nav-label">官方站点</span>
              </RouterLink>
              <RouterLink
                :class="{ 'nav-active': route.name === 'admin-settings' }"
                to="/admin/settings"
                :title="sidebarCollapsed ? '运行配置' : undefined"
              >
                <AppIcon name="info" /><span class="nav-label">运行配置</span>
              </RouterLink>
            </nav>
          </template>
          <div
            v-if="workspaceShortcuts.length"
            id="workspace-shortcuts"
            class="workspace-shortcuts"
          >
            <div class="sidebar-workspaces">
              <p>我的工作区</p>
              <RouterLink
                v-for="matter in workspaceShortcuts"
                :key="matter.id"
                :to="matterPath(matter.id)"
                :class="{ 'current-workspace-link': isCurrentWorkspace(matter) }"
              >
                <span class="shortcut-dot" aria-hidden="true" /> {{ matter.goal }}
              </RouterLink>
            </div>
          </div>
          <div class="sidebar-account">
            <button
              ref="accountTriggerRef"
              type="button"
              class="sidebar-user"
              aria-haspopup="menu"
              aria-controls="account-menu"
              :aria-expanded="accountMenuOpen"
              :aria-label="`个人账户：${auth.user.display_name}`"
              :title="sidebarCollapsed ? auth.user.display_name : undefined"
              @click="toggleAccountMenu"
            >
              <span class="avatar" aria-hidden="true">{{ userInitial }}</span>
              <span class="sidebar-user-text">
                <span class="sidebar-user-name">{{ auth.user.display_name }}</span>
              </span>
              <AppIcon class="sidebar-user-more" name="more" :size="16" />
            </button>
            <Teleport to="body">
              <Transition name="account-menu">
                <div
                  v-if="accountMenuOpen"
                  id="account-menu"
                  ref="accountMenuRef"
                  class="account-menu"
                  role="menu"
                  :style="accountMenuStyle"
                  @keydown="accountMenuKeydown"
                >
                  <div class="account-menu-identity">
                    <span class="avatar" aria-hidden="true">{{ userInitial }}</span>
                    <span class="account-menu-identity-text">
                      <strong>{{ auth.user.display_name }}</strong>
                      <span>{{ auth.user.email }}</span>
                    </span>
                  </div>
                  <RouterLink
                    class="account-menu-item"
                    role="menuitem"
                    to="/account"
                    @click="accountMenuOpen = false"
                  >
                    <AppIcon name="user" :size="18" />
                    <span>个人账户</span>
                  </RouterLink>
                  <button
                    type="button"
                    class="account-menu-item"
                    role="menuitem"
                    :disabled="Boolean(auth.pending)"
                    @click="logout"
                  >
                    <AppIcon name="logout" :size="18" />
                    <span>{{ auth.pending === 'logout' ? '正在退出…' : '退出登录' }}</span>
                  </button>
                </div>
              </Transition>
            </Teleport>
          </div>
        </div>
      </aside>
      <div class="app-main">
        <main id="main-content" tabindex="-1"><RouterView /></main>
      </div>
    </div>
    <main v-else id="main-content" class="auth-gate" tabindex="-1">
      <div class="auth-gate-brand">
        <img :src="workspaceMark" width="76" height="76" alt="" />
        <h1>OfferPilot</h1>
      </div>
      <StatePanel
        v-if="auth.status === 'checking' || auth.status === 'idle'"
        kind="loading"
        :title="auth.pending === 'logout' ? '正在退出登录' : '正在确认登录状态'"
        description="请稍候，正在连接账户服务。"
      />
      <StatePanel
        v-else-if="auth.status === 'unavailable'"
        kind="error"
        :title="
          auth.problem?.code === 'logout_unconfirmed' ? '暂未确认退出' : '暂时无法确认登录状态'
        "
        :description="auth.problem?.message"
      >
        <el-button
          v-if="auth.problem?.code === 'logout_unconfirmed'"
          type="primary"
          @click="logout"
        >
          重新尝试退出
        </el-button>
        <div v-else class="form-actions">
          <el-button type="primary" @click="auth.restoreSession">重新确认登录状态</el-button>
          <RouterLink class="secondary-link" :to="loginLocation(route.fullPath)"
            >前往登录</RouterLink
          >
        </div>
      </StatePanel>
      <StatePanel
        v-else
        kind="unavailable"
        title="请先登录"
        description="登录后即可进入你的个人工作区。"
      >
        <RouterLink class="button-link" :to="loginLocation(route.fullPath)">前往登录</RouterLink>
      </StatePanel>
    </main>
  </el-config-provider>
</template>

<style scoped>
.avatar {
  display: grid;
  flex: 0 0 28px;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 50%;
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-size: var(--text-small);
  font-weight: 700;
}
.auth-gate {
  width: min(100% - 32px, 520px);
  margin: 8vh auto;
}
.auth-gate-brand {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-6);
  color: var(--page2-brand);
}
.auth-gate-brand img {
  width: 56px;
  height: 56px;
  object-fit: contain;
}
.auth-gate-brand h1 {
  margin: 0;
  font-size: 1.75rem;
}
.account-menu {
  position: fixed;
  z-index: 60;
  display: grid;
  gap: 2px;
  padding: 8px;
  border: 1px solid var(--sidebar-line);
  border-radius: var(--radius-panel);
  background: var(--sidebar-bg);
  color: var(--sidebar-ink);
  box-shadow: var(--shadow-raised);
}
.account-menu-identity {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px 12px;
  border-bottom: 1px solid var(--sidebar-line);
}
.account-menu-identity-text {
  display: grid;
  min-width: 0;
  line-height: 1.4;
}
.account-menu-identity-text strong,
.account-menu-identity-text span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.account-menu-identity-text strong {
  font-size: var(--text-small);
  font-weight: 600;
}
.account-menu-identity-text span {
  color: var(--sidebar-muted);
  font-size: 11px;
}
.account-menu-item {
  display: flex;
  width: 100%;
  min-height: 38px;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--sidebar-ink);
  font: inherit;
  font-size: var(--text-label);
  font-weight: 500;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
  transition: background-color var(--motion-fast) var(--ease-out);
}
.account-menu-item:hover {
  background: var(--sidebar-active);
  text-decoration: none;
}
.account-menu-item:disabled {
  color: var(--sidebar-muted);
  cursor: default;
}
.account-menu-item svg {
  flex: 0 0 auto;
  color: var(--sidebar-muted);
}
.account-menu-item:focus-visible {
  outline: 2px solid var(--sidebar-accent);
  outline-offset: -2px;
}
.account-menu-enter-active,
.account-menu-leave-active {
  transition:
    opacity var(--motion-fast) var(--ease-out),
    transform var(--motion-fast) var(--ease-out);
}
.account-menu-enter-from,
.account-menu-leave-to {
  opacity: 0;
  transform: translateY(4px);
}
</style>
