<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AppIcon from '../../shared/ui/AppIcon.vue'
import UserAvatar from '../../shared/ui/UserAvatar.vue'
import { avatarUrl } from '../auth/avatar'
import { useAuthStore } from '../auth/store'
import { SETTINGS_RETURN_KEY } from '../../router'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const isAdmin = computed(() => auth.user?.account_type === 'admin')

const personalSections = [
  { name: 'settings-profile', label: '个人资料', icon: 'user' },
  { name: 'settings-appearance', label: '外观', icon: 'sun' },
  { name: 'settings-privacy', label: '隐私', icon: 'shield' },
] as const

const adminSections = [
  { name: 'settings-users', label: '用户', icon: 'user' },
  { name: 'settings-model', label: '模型', icon: 'sparkle' },
  { name: 'settings-source-discovery', label: '搜索与抓取', icon: 'search' },
  { name: 'settings-source-sites', label: '官方站点', icon: 'external' },
] as const

function backToApp() {
  let path = '/assistant'
  try {
    path = sessionStorage.getItem(SETTINGS_RETURN_KEY) || path
  } catch {
    // 存储不可用时回到默认工作台。
  }
  void router.push(path)
}
</script>

<template>
  <div class="settings-shell">
    <a class="skip-link" href="#settings-content">跳到主要内容</a>
    <aside class="settings-sidebar" aria-label="设置导航">
      <div class="settings-nav-head">
        <button type="button" class="settings-back" @click="backToApp">
          <AppIcon name="chevron-left" :size="18" />
          <span>返回应用</span>
        </button>
        <RouterLink v-if="auth.user" class="settings-identity" :to="{ name: 'settings-profile' }">
          <UserAvatar
            class="settings-avatar"
            :name="auth.user.display_name"
            :src="avatarUrl(auth.user.avatar_version)"
            :size="32"
          />
          <span class="settings-identity-text">
            <strong>{{ auth.user.display_name }}</strong>
            <span>{{ auth.user.email }}</span>
          </span>
        </RouterLink>
      </div>

      <p class="space-label">个人</p>
      <nav class="primary-nav" aria-label="个人设置">
        <RouterLink
          v-for="item in personalSections"
          :key="item.name"
          :to="{ name: item.name }"
          active-class="nav-active"
        >
          <AppIcon :name="item.icon" :size="18" />
          <span class="nav-label">{{ item.label }}</span>
        </RouterLink>
      </nav>

      <template v-if="isAdmin">
        <p class="space-label">管理</p>
        <nav class="primary-nav" aria-label="管理设置">
          <RouterLink
            v-for="item in adminSections"
            :key="item.name"
            :to="{ name: item.name }"
            active-class="nav-active"
          >
            <AppIcon :name="item.icon" :size="18" />
            <span class="nav-label">{{ item.label }}</span>
          </RouterLink>
        </nav>
      </template>

      <nav class="primary-nav settings-about-nav" aria-label="关于">
        <RouterLink :to="{ name: 'settings-about' }" active-class="nav-active">
          <AppIcon name="info" :size="18" />
          <span class="nav-label">关于</span>
        </RouterLink>
      </nav>
    </aside>

    <main id="settings-content" class="settings-main" tabindex="-1">
      <div class="settings-content" :class="{ 'is-wide': route.meta.settingsWide }">
        <RouterView :key="String(route.name)" />
      </div>
    </main>
  </div>
</template>

<style scoped>
.settings-shell {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  height: 100dvh;
  overflow: hidden;
  background: var(--page2-bg);
  color: var(--page2-ink);
}

.settings-sidebar {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-5) var(--space-3) var(--space-4);
  overflow-y: auto;
  background: var(--sidebar-bg);
  color: var(--sidebar-ink);
}

.settings-sidebar :focus-visible {
  outline-color: var(--sidebar-accent);
}

.settings-nav-head {
  display: grid;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
  padding-bottom: var(--space-4);
  border-bottom: 1px solid var(--sidebar-line);
}

.settings-back {
  display: inline-flex;
  justify-self: start;
  align-items: center;
  gap: 10px;
  min-height: 40px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--sidebar-muted);
  font: inherit;
  font-size: var(--text-label);
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out);
}

.settings-back:hover {
  background: var(--sidebar-active);
  color: var(--sidebar-ink);
}

.settings-identity {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: var(--space-2);
  border-radius: var(--radius-control);
  color: var(--sidebar-ink);
  transition: background-color var(--motion-fast) var(--ease-out);
}

.settings-identity:hover {
  background: var(--sidebar-active);
  text-decoration: none;
}

.settings-avatar {
  --avatar-bg: var(--sidebar-accent);
  --avatar-ink: var(--sidebar-bg);
}

.settings-identity-text {
  display: grid;
  min-width: 0;
  gap: 1px;
}

.settings-identity-text strong,
.settings-identity-text span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.settings-identity-text strong {
  font-size: var(--text-label);
}

.settings-identity-text span {
  color: var(--sidebar-muted);
  font-size: var(--text-micro);
}

.settings-main {
  min-width: 0;
  overflow-y: auto;
}

.settings-about-nav {
  margin-top: auto;
  padding-top: var(--space-3);
  border-top: 1px solid var(--sidebar-line);
}

.settings-content {
  width: 100%;
  max-width: 880px;
  margin-inline: auto;
  padding: var(--space-10) clamp(24px, 3.3vw, 48px) var(--space-12);
}

.settings-content.is-wide {
  max-width: 1240px;
}

@media (max-width: 900px) {
  .settings-shell {
    display: block;
    height: auto;
    min-height: 100dvh;
    overflow: visible;
  }

  .settings-sidebar {
    position: sticky;
    z-index: 20;
    top: 0;
    display: block;
    padding: var(--space-3) var(--space-4);
    overflow: visible;
    border-bottom: 1px solid var(--sidebar-line);
  }

  .settings-nav-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    margin-bottom: var(--space-2);
    padding-bottom: var(--space-2);
  }

  .settings-identity {
    padding: 2px 6px;
  }

  .settings-identity-text span {
    display: none;
  }

  .settings-sidebar .space-label {
    display: none;
  }

  .settings-sidebar .primary-nav {
    display: flex;
    gap: 4px;
    overflow-x: auto;
    padding-bottom: 2px;
  }

  .settings-sidebar .primary-nav a {
    flex: 0 0 auto;
    min-height: 36px;
    padding: 6px 10px;
    white-space: nowrap;
  }

  .settings-sidebar .primary-nav + .primary-nav {
    margin-top: var(--space-2);
  }

  .settings-main {
    overflow: visible;
  }

  .settings-content {
    padding: var(--space-6) var(--space-5) var(--space-12);
  }
}
</style>
