<script setup lang="ts">
import { computed, nextTick, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import workspaceMark from './assets/offerpilot-mark.png'
import { createSessionExpiryTimer } from './modules/auth/sessionExpiry'
import { useAuthStore } from './modules/auth/store'
import { loginLocation } from './router/auth-navigation'
import AppIcon from './shared/ui/AppIcon.vue'
import StatePanel from './shared/ui/StatePanel.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const isMatter = computed(() => typeof route.params.matterId === 'string')
const userInitial = computed(() => (auth.user?.display_name ?? '?').trim().slice(0, 1) || '?')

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
      <aside class="sidebar" aria-label="工作区侧栏">
        <RouterLink class="brand" to="/matters" aria-label="OfferPilot · 事项工作台">
          <img :src="workspaceMark" class="brand-mark" width="84" height="84" alt="" />
          <span class="brand-text">
            <strong>OfferPilot</strong>
            <span>你的大学事项领航员</span>
          </span>
        </RouterLink>
        <p class="space-label">个人空间</p>
        <nav class="primary-nav" aria-label="主导航">
          <RouterLink
            :class="{
              'nav-active': route.name === 'matters' || route.name === 'matter-new' || isMatter,
            }"
            to="/matters"
          >
            <AppIcon name="workbench" /> 事项工作台
          </RouterLink>
          <span class="nav-unavailable" aria-disabled="true" title="时间总览暂未接入">
            <AppIcon name="calendar" /> 时间总览
          </span>
          <RouterLink :class="{ 'nav-active': route.name === 'facts' }" to="/facts">
            <AppIcon name="archive" /> 个人事实库
          </RouterLink>
          <RouterLink to="/account" :class="{ 'nav-active': route.name === 'account' }">
            <AppIcon name="user" /> 个人账户
          </RouterLink>
        </nav>
        <div id="workspace-shortcuts" class="workspace-shortcuts" />
        <div class="sidebar-note">
          <strong><AppIcon name="sparkle" :size="16" /> Pilot 助手</strong>
          <p>从公开来源核对要求，再由你确认下一步。</p>
          <span class="pilot-status"><span class="pilot-dot" aria-hidden="true"></span>待命</span>
        </div>
      </aside>
      <div class="app-main">
        <header class="topbar">
          <nav aria-label="当前位置" class="breadcrumb">
            <RouterLink to="/matters">{{ isMatter ? '事项工作区' : '我的工作区' }}</RouterLink>
            <span aria-hidden="true">/</span>
            <template v-if="isMatter">
              <span id="active-workspace-name" />
              <span class="breadcrumb-fallback">{{ route.meta.title }}</span>
            </template>
            <span v-else>{{ String(route.meta.title ?? '事项工作台') }}</span>
          </nav>
          <div class="account-actions">
            <RouterLink
              class="connection-label"
              to="/account"
              :aria-label="`个人账户：${auth.user.display_name}`"
            >
              <span class="avatar" aria-hidden="true">{{ userInitial }}</span>
              <span class="connection-name">{{ auth.user.display_name }}</span>
            </RouterLink>
            <el-button :loading="auth.pending === 'logout'" @click="logout">退出登录</el-button>
          </div>
        </header>
        <main id="main-content" tabindex="-1"><RouterView /></main>
        <footer class="app-footer">
          仅辅助核对，不作正式资格结论。请在官方入口自行完成对外提交。
        </footer>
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
.account-actions {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-2);
}
.account-actions .connection-label {
  max-width: 220px;
  min-width: 0;
}
.connection-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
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
@media (max-width: 700px) {
  .topbar {
    flex-wrap: wrap;
  }
  .account-actions {
    margin-left: auto;
    flex-wrap: wrap;
  }
  .account-actions .connection-label {
    max-width: 165px;
  }
}
</style>
