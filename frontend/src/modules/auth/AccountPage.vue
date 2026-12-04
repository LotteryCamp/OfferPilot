<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElDialog } from 'element-plus'
import { useAuthStore } from './store'
import FactAccessCard from '../analysis/FactAccessCard.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { useTheme, type ThemePreference } from '../../app/theme'

const auth = useAuthStore()
const { preference, resolved, setThemePreference } = useTheme()
const themeOptions: { value: ThemePreference; label: string }[] = [
  { value: 'system', label: '跟随系统' },
  { value: 'light', label: '浅色' },
  { value: 'dark', label: '深色' },
]

type FieldFeedback = { kind: 'success' | 'error'; message: string }

const displayName = ref('')
const email = ref('')
const emailPassword = ref('')
const editingProfile = ref(false)
const submitting = ref<'display_name' | 'email' | null>(null)
const nameFeedback = ref<FieldFeedback | null>(null)
const emailFeedback = ref<FieldFeedback | null>(null)
const passwordFeedback = ref<FieldFeedback | null>(null)

watch(
  () => auth.user,
  (user, previous) => {
    if (!user) return
    if (!previous || previous.display_name !== user.display_name) {
      displayName.value = user.display_name
    }
    if (!previous || previous.email !== user.email) {
      email.value = user.email
    }
  },
  { immediate: true },
)

function openProfileEditor() {
  if (auth.user) {
    displayName.value = auth.user.display_name
    email.value = auth.user.email
  }
  emailPassword.value = ''
  nameFeedback.value = null
  emailFeedback.value = null
  passwordFeedback.value = null
  editingProfile.value = true
}

function clearNameFeedback() {
  nameFeedback.value = null
}

function clearEmailFeedback() {
  emailFeedback.value = null
}

function clearPasswordFeedback() {
  passwordFeedback.value = null
}

async function saveDisplayName() {
  if (submitting.value) return
  const name = displayName.value.trim()
  if (!name || Array.from(name).length > 60) {
    nameFeedback.value = { kind: 'error', message: '显示名称须为 1–60 个字符。' }
    return
  }
  submitting.value = 'display_name'
  nameFeedback.value = null
  const result = await auth.updateProfile({ display_name: name })
  submitting.value = null
  if (result.ok) {
    displayName.value = name
    nameFeedback.value = { kind: 'success', message: '显示名称已更新。' }
  } else {
    nameFeedback.value = {
      kind: 'error',
      message: result.problem?.message ?? '更新失败，请重试。',
    }
  }
}

async function saveEmail() {
  if (submitting.value) return
  const value = email.value.trim()
  if (value.toLowerCase() === auth.user?.email?.toLowerCase()) {
    emailFeedback.value = { kind: 'success', message: '邮箱未发生变化。' }
    emailPassword.value = ''
    passwordFeedback.value = null
    return
  }
  if (!/^[^\s@]+@[^\s@]+$/.test(value) || Array.from(value).length > 160) {
    emailFeedback.value = { kind: 'error', message: '请输入有效的邮箱地址。' }
    return
  }
  if (!emailPassword.value) {
    passwordFeedback.value = { kind: 'error', message: '修改邮箱需要输入当前密码。' }
    return
  }
  submitting.value = 'email'
  emailFeedback.value = null
  passwordFeedback.value = null
  const result = await auth.updateProfile({
    email: value,
    current_password: emailPassword.value,
  })
  submitting.value = null
  emailPassword.value = ''
  if (result.ok) {
    // 邮箱修改撤销全部会话，store 置为 anonymous，App 会自动跳转登录页。
    emailFeedback.value = { kind: 'success', message: '邮箱已更新，请使用新邮箱重新登录。' }
  } else if (result.problem?.code === 'invalid_current_password') {
    passwordFeedback.value = {
      kind: 'error',
      message: result.problem.message,
    }
  } else {
    emailFeedback.value = {
      kind: 'error',
      message: result.problem?.message ?? '更新失败，请重试。',
    }
  }
}
</script>

<template>
  <section class="page narrow account-page" aria-labelledby="account-title">
    <header class="page-header">
      <div>
        <h1 id="account-title">账户信息</h1>
      </div>
    </header>
    <div v-if="auth.status === 'authenticated' && auth.user && auth.session" class="account-cards">
      <section class="card account-profile" aria-labelledby="profile-title">
        <header class="account-head">
          <h2 id="profile-title">个人账户</h2>
          <el-button @click="openProfileEditor">编辑资料</el-button>
        </header>
        <div class="account-name">
          <span class="account-avatar" aria-hidden="true">{{
            Array.from(auth.user.display_name)[0]
          }}</span>
          <div>
            <div class="account-name-line">
              <strong>{{ auth.user.display_name }}</strong>
              <el-tag type="info" effect="plain">{{
                auth.user.account_type === 'admin' ? '管理员' : '普通用户'
              }}</el-tag>
            </div>
            <p>{{ auth.user.email }}</p>
          </div>
        </div>
        <ElDialog
          v-model="editingProfile"
          title="编辑资料"
          width="min(480px, 92vw)"
          :close-on-click-modal="false"
        >
          <form class="edit-form" novalidate @submit.prevent="saveDisplayName">
            <div class="edit-field">
              <label for="edit-display-name">显示名称</label>
              <input
                id="edit-display-name"
                v-model="displayName"
                name="display_name"
                autocomplete="nickname"
                :class="{ 'has-error': nameFeedback?.kind === 'error' }"
                :aria-invalid="nameFeedback?.kind === 'error'"
                :disabled="Boolean(submitting)"
                @input="clearNameFeedback"
              />
              <p
                v-if="nameFeedback"
                class="field-feedback"
                :class="nameFeedback.kind"
                role="status"
                data-testid="account-feedback"
              >
                {{ nameFeedback.message }}
              </p>
            </div>
            <div class="edit-actions">
              <el-button
                type="primary"
                native-type="submit"
                :loading="submitting === 'display_name'"
                :disabled="Boolean(submitting) && submitting !== 'display_name'"
              >
                保存显示名称
              </el-button>
            </div>
          </form>

          <form class="edit-form" novalidate @submit.prevent="saveEmail">
            <div class="edit-field">
              <label for="edit-email">邮箱</label>
              <input
                id="edit-email"
                v-model="email"
                name="email"
                type="email"
                inputmode="email"
                autocomplete="email"
                :class="{ 'has-error': emailFeedback?.kind === 'error' }"
                :aria-invalid="emailFeedback?.kind === 'error'"
                :disabled="Boolean(submitting)"
                @input="clearEmailFeedback"
              />
              <p
                v-if="emailFeedback"
                class="field-feedback"
                :class="emailFeedback.kind"
                role="status"
              >
                {{ emailFeedback.message }}
              </p>
            </div>
            <div class="edit-field">
              <label for="edit-email-password">当前密码（修改邮箱时必填）</label>
              <input
                id="edit-email-password"
                v-model="emailPassword"
                name="current_password"
                type="password"
                autocomplete="current-password"
                :class="{ 'has-error': passwordFeedback?.kind === 'error' }"
                :aria-invalid="passwordFeedback?.kind === 'error'"
                :disabled="Boolean(submitting)"
                @input="clearPasswordFeedback"
              />
              <p
                v-if="passwordFeedback"
                class="field-feedback"
                :class="passwordFeedback.kind"
                role="status"
              >
                {{ passwordFeedback.message }}
              </p>
            </div>
            <div class="edit-actions">
              <el-button
                type="primary"
                native-type="submit"
                :loading="submitting === 'email'"
                :disabled="Boolean(submitting) && submitting !== 'email'"
              >
                保存邮箱
              </el-button>
            </div>
          </form>
        </ElDialog>
      </section>

      <section class="card account-appearance" aria-labelledby="appearance-title">
        <h2 id="appearance-title">外观</h2>
        <p class="appearance-copy">选择界面配色。跟随系统会随操作系统的深浅色设置自动切换。</p>
        <div class="appearance-options" role="group" aria-label="外观主题">
          <button
            v-for="option in themeOptions"
            :key="option.value"
            type="button"
            class="appearance-option"
            :class="{ 'is-active': preference === option.value }"
            :aria-pressed="preference === option.value"
            @click="setThemePreference(option.value)"
          >
            {{ option.label }}
          </button>
        </div>
        <p class="appearance-current" aria-live="polite">
          当前显示：{{ resolved === 'dark' ? '深色' : '浅色' }}
        </p>
      </section>

      <FactAccessCard class="account-fact-access" />
    </div>
    <StatePanel
      v-else-if="auth.status === 'checking' || auth.status === 'idle'"
      kind="loading"
      title="正在核对账户信息"
    />
    <StatePanel
      v-else
      kind="error"
      title="暂时无法获取账户信息"
      :description="auth.problem?.message"
      retry
      @retry="auth.restoreSession()"
    />
  </section>
</template>

<style scoped>
.account-cards {
  display: grid;
  gap: var(--space-5);
}

.account-name {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-2) 0 var(--space-4);
}

.account-name > div {
  min-width: 0;
  overflow-wrap: anywhere;
}

.account-name-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.account-name strong {
  color: var(--page2-ink);
  font-family: var(--font-display);
  font-size: 1.25rem;
  font-weight: 600;
}

.account-name p {
  margin: 4px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.account-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
}

.account-head h2 {
  margin: 0;
}

.account-appearance {
  display: grid;
  gap: var(--space-3);
}

.account-appearance h2 {
  margin: 0;
}

.appearance-copy {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
}

.appearance-options {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  width: fit-content;
  padding: 4px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
}

.appearance-option {
  min-height: 36px;
  padding: 6px 16px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--page2-muted);
  font: inherit;
  font-size: var(--text-label);
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out);
}

.appearance-option:hover {
  color: var(--page2-ink);
}

.appearance-option.is-active {
  background: var(--surface);
  color: var(--page2-brand);
  box-shadow: 0 1px 2px rgb(35 32 49 / 12%);
}

.appearance-current {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.account-avatar {
  display: inline-grid;
  flex: 0 0 52px;
  height: 52px;
  place-items: center;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
}

.edit-form {
  display: grid;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}

.edit-form + .edit-form {
  padding-top: var(--space-5);
  border-top: 1px solid var(--page2-line);
}

.edit-field {
  display: grid;
  gap: 6px;
}

.edit-field label {
  color: var(--page2-ink);
  font-size: var(--text-small);
  font-weight: 500;
}

.edit-field input {
  width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font-size: var(--text-label);
}

.edit-field input:focus-visible {
  border-color: var(--page2-brand);
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.edit-field input.has-error {
  border-color: var(--danger-line);
}

.edit-field input.has-error:focus-visible {
  border-color: var(--danger-line);
}

.edit-actions {
  display: flex;
  justify-content: flex-end;
}

.field-feedback {
  margin: 0;
  font-size: var(--text-small);
  overflow-wrap: anywhere;
}

.field-feedback.success {
  color: var(--page2-brand);
}

.field-feedback.error {
  color: var(--danger-ink);
}
</style>
