<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useAuthStore } from './store'
import StatePanel from '../../shared/ui/StatePanel.vue'

const auth = useAuthStore()
const expiration = computed(() => {
  if (!auth.session) return '—'
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(auth.session.expires_at),
  )
})

const displayName = ref('')
const email = ref('')
const emailPassword = ref('')
const submitting = ref<'display_name' | 'email' | null>(null)
const feedback = ref<{ kind: 'success' | 'error'; message: string } | null>(null)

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

function clearFeedback() {
  feedback.value = null
}

async function saveDisplayName() {
  if (submitting.value) return
  const name = displayName.value.trim()
  if (!name || Array.from(name).length > 60) {
    feedback.value = { kind: 'error', message: '显示名称须为 1–60 个字符。' }
    return
  }
  submitting.value = 'display_name'
  feedback.value = null
  const result = await auth.updateProfile({ display_name: name })
  submitting.value = null
  if (result.ok) {
    displayName.value = name
    feedback.value = { kind: 'success', message: '显示名称已更新。' }
  } else {
    feedback.value = {
      kind: 'error',
      message: result.problem?.message ?? '更新失败，请重试。',
    }
  }
}

async function saveEmail() {
  if (submitting.value) return
  const value = email.value.trim()
  if (value.toLowerCase() === auth.user?.email?.toLowerCase()) {
    feedback.value = { kind: 'success', message: '邮箱未发生变化。' }
    emailPassword.value = ''
    return
  }
  if (!/^[^\s@]+@[^\s@]+$/.test(value) || Array.from(value).length > 160) {
    feedback.value = { kind: 'error', message: '请输入有效的邮箱地址。' }
    return
  }
  if (!emailPassword.value) {
    feedback.value = { kind: 'error', message: '修改邮箱需要输入当前密码。' }
    return
  }
  submitting.value = 'email'
  feedback.value = null
  const result = await auth.updateProfile({
    email: value,
    current_password: emailPassword.value,
  })
  submitting.value = null
  emailPassword.value = ''
  if (result.ok) {
    // 邮箱修改撤销全部会话，store 置为 anonymous，App 会自动跳转登录页。
    feedback.value = { kind: 'success', message: '邮箱已更新，请使用新邮箱重新登录。' }
  } else {
    feedback.value = {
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
        <p class="muted">查看并编辑当前账户资料和登录会话。</p>
      </div>
      <RouterLink class="secondary-link" to="/matters">返回事项工作台</RouterLink>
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
        <div
          v-if="feedback"
          class="account-feedback"
          :class="feedback.kind"
          role="status"
          data-testid="account-feedback"
        >
          {{ feedback.message }}
        </div>
        <form class="edit-form" novalidate @submit.prevent="saveDisplayName">
          <div class="edit-field">
            <label for="edit-display-name">显示名称</label>
            <input
              id="edit-display-name"
              v-model="displayName"
              name="display_name"
              autocomplete="nickname"
              :disabled="Boolean(submitting)"
              @input="clearFeedback"
            />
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
              :disabled="Boolean(submitting)"
              @input="clearFeedback"
            />
          </div>
          <div class="edit-field">
            <label for="edit-email-password">当前密码（修改邮箱时必填）</label>
            <input
              id="edit-email-password"
              v-model="emailPassword"
              name="current_password"
              type="password"
              autocomplete="current-password"
              :disabled="Boolean(submitting)"
              @input="clearFeedback"
            />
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

      <section class="card account-session" aria-labelledby="session-title">
        <h2 id="session-title">登录会话</h2>
        <dl class="account-details">
          <div>
            <dt>会话有效期</dt>
            <dd>
              <time :datetime="auth.session.expires_at">{{ expiration }}</time>
            </dd>
          </div>
          <div>
            <dt>记住登录</dt>
            <dd>{{ auth.session.remember ? '已启用' : '未启用' }}</dd>
          </div>
        </dl>
        <el-button :disabled="Boolean(auth.pending)" @click="auth.restoreSession()"
          >重新核对会话</el-button
        >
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
  grid-template-areas:
    'profile edit'
    'session edit';
  align-items: start;
  gap: var(--space-5);
}

.account-profile {
  grid-area: profile;
}

.account-edit {
  grid-area: edit;
}

.account-session {
  grid-area: session;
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

.account-details time {
  font-family: var(--font-mono);
  font-size: var(--text-small);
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

.edit-actions {
  display: flex;
  justify-content: flex-end;
}

.account-feedback {
  margin-bottom: var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font-size: var(--text-small);
  overflow-wrap: anywhere;
}

.account-feedback.success {
  border-color: var(--review-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}

.account-feedback.error {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

@media (max-width: 900px) {
  .account-cards {
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas:
      'profile'
      'edit'
      'session';
  }
}
</style>
