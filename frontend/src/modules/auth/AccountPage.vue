<script setup lang="ts">
import { ref, watch } from 'vue'
import { useAuthStore } from './store'
import StatePanel from '../../shared/ui/StatePanel.vue'

const auth = useAuthStore()

type FieldFeedback = { kind: 'success' | 'error'; message: string }

const displayName = ref('')
const email = ref('')
const emailPassword = ref('')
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
        <p class="muted">查看并编辑当前账户资料。</p>
      </div>
    </header>
    <div v-if="auth.status === 'authenticated' && auth.user && auth.session" class="account-cards">
      <section class="card account-profile" aria-labelledby="profile-title">
        <h2 id="profile-title">个人账户</h2>
        <div class="account-name">
          <span class="account-avatar" aria-hidden="true">{{
            Array.from(auth.user.display_name)[0]
          }}</span>
          <div>
            <strong>{{ auth.user.display_name }}</strong>
            <p>{{ auth.user.email }}</p>
          </div>
        </div>
        <dl class="account-details">
          <div>
            <dt>账户类型</dt>
            <dd>{{ auth.user.account_type === 'admin' ? '管理员' : '普通用户' }}</dd>
          </div>
          <div>
            <dt>账户状态</dt>
            <dd>
              {{ { active: '已启用', pending: '待审批', disabled: '已停用' }[auth.user.status] }}
            </dd>
          </div>
        </dl>
      </section>

      <section class="card account-edit" aria-labelledby="edit-title">
        <h2 id="edit-title">编辑资料</h2>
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
      </section>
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
  grid-template-columns: minmax(0, 0.85fr) minmax(0, 1.15fr);
  grid-template-areas: 'profile edit';
  align-items: start;
  gap: var(--space-5);
}

.account-profile {
  grid-area: profile;
}

.account-edit {
  grid-area: edit;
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

.account-avatar {
  display: inline-grid;
  flex: 0 0 52px;
  height: 52px;
  place-items: center;
  border: 1px solid rgb(255 255 255 / 60%);
  border-radius: var(--radius-pill);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
}

.account-details {
  margin: 0 0 var(--space-3);
}

.account-details div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px var(--space-4);
  padding: var(--space-3) 0;
  border-top: 1px solid var(--page2-line);
  overflow-wrap: anywhere;
}

.account-details dt {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}

.account-details dd {
  margin: 0;
  color: var(--page2-ink);
  font-size: var(--text-label);
  font-weight: 500;
}

.account-profile .account-details {
  margin-bottom: 0;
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

@media (max-width: 900px) {
  .account-cards {
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas:
      'profile'
      'edit';
  }
}
</style>
