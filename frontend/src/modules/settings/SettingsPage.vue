<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AdminSettingsPage from '../admin/AdminSettingsPage.vue'
import AccountPage from '../auth/AccountPage.vue'
import { useAuthStore } from '../auth/store'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const isAdmin = computed(() => auth.user?.account_type === 'admin')
const activeTab = computed<'account' | 'runtime'>(() =>
  isAdmin.value && route.query.tab === 'runtime' ? 'runtime' : 'account',
)

function selectTab(tab: 'account' | 'runtime') {
  if (tab === 'runtime' && !isAdmin.value) return
  const query = { ...route.query }
  if (tab === 'runtime') query.tab = 'runtime'
  else delete query.tab
  void router.replace({ query })
}
</script>

<template>
  <div
    class="settings-page"
    :class="{
      'has-tabs': isAdmin,
      'is-wide': isAdmin && activeTab === 'runtime',
    }"
  >
    <div v-if="isAdmin" class="settings-tabs" role="tablist" aria-label="设置">
      <button
        id="settings-tab-account"
        type="button"
        role="tab"
        class="settings-tab"
        :class="{ 'is-active': activeTab === 'account' }"
        :aria-selected="activeTab === 'account'"
        aria-controls="settings-panel-account"
        @click="selectTab('account')"
      >
        个人资料
      </button>
      <button
        id="settings-tab-runtime"
        type="button"
        role="tab"
        class="settings-tab"
        :class="{ 'is-active': activeTab === 'runtime' }"
        :aria-selected="activeTab === 'runtime'"
        aria-controls="settings-panel-runtime"
        @click="selectTab('runtime')"
      >
        运行配置
      </button>
    </div>

    <template v-if="isAdmin">
      <div
        v-if="activeTab === 'account'"
        id="settings-panel-account"
        role="tabpanel"
        aria-labelledby="settings-tab-account"
      >
        <AccountPage />
      </div>
      <div
        v-else
        id="settings-panel-runtime"
        role="tabpanel"
        aria-labelledby="settings-tab-runtime"
      >
        <AdminSettingsPage />
      </div>
    </template>
    <AccountPage v-else />
  </div>
</template>

<style scoped>
.settings-page {
  width: 100%;
}

.settings-tabs {
  display: flex;
  gap: var(--space-1);
  width: 100%;
  max-width: 880px;
  margin-inline: auto;
  padding: var(--space-8) var(--page-gutter) 0;
  border-bottom: 1px solid var(--page2-line);
}

.settings-page.is-wide .settings-tabs {
  max-width: 1240px;
}

.settings-tab {
  min-height: 40px;
  padding: 8px 14px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--page2-muted);
  font: inherit;
  font-size: var(--text-label);
  font-weight: 600;
  cursor: pointer;
}

.settings-tab:hover {
  color: var(--page2-ink);
}

.settings-tab.is-active {
  border-bottom-color: var(--page2-brand);
  color: var(--page2-ink);
}

.settings-tab:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: -2px;
}

.settings-page.has-tabs :deep(.page) {
  padding-top: 0;
}
</style>
