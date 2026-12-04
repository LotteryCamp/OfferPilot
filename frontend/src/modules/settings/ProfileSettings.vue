<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElDialog } from 'element-plus'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import UserAvatar from '../../shared/ui/UserAvatar.vue'
import { avatarUrl } from '../auth/avatar'
import { useAuthStore } from '../auth/store'
import SettingsSection from './SettingsSection.vue'
import SettingsView from './SettingsView.vue'

type FieldFeedback = { kind: 'success' | 'error'; message: string }

const AVATAR_MAX_BYTES = 2 * 1024 * 1024
const AVATAR_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])

const auth = useAuthStore()

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarFeedback = ref<FieldFeedback | null>(null)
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

function chooseAvatar() {
  avatarInput.value?.click()
}

async function onAvatarSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!AVATAR_TYPES.has(file.type)) {
    avatarFeedback.value = {
      kind: 'error',
      message: '仅支持 PNG、JPEG 与 WebP 格式的图片。',
    }
    return
  }
  if (file.size > AVATAR_MAX_BYTES) {
    avatarFeedback.value = { kind: 'error', message: '头像图片不能超过 2 MB。' }
    return
  }
  avatarFeedback.value = null
  const result = await auth.uploadAvatar(file)
  avatarFeedback.value = result.ok
    ? { kind: 'success', message: '头像已更新。' }
    : { kind: 'error', message: result.problem?.message ?? '更新失败，请重试。' }
}

async function removeAvatar() {
  avatarFeedback.value = null
  const result = await auth.removeAvatar()
  avatarFeedback.value = result.ok
    ? { kind: 'success', message: '头像已移除，将显示姓名首字。' }
    : { kind: 'error', message: result.problem?.message ?? '移除失败，请重试。' }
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
  const nextEmail = email.value.trim()
  if (!nextEmail) {
    emailFeedback.value = { kind: 'error', message: '请填写邮箱。' }
    return
  }
  if (!emailPassword.value) {
    passwordFeedback.value = { kind: 'error', message: '修改邮箱需要填写当前密码。' }
    return
  }
  submitting.value = 'email'
  emailFeedback.value = null
  passwordFeedback.value = null
  const result = await auth.updateProfile({
    email: nextEmail,
    current_password: emailPassword.value,
  })
  submitting.value = null
  if (result.ok) {
    email.value = nextEmail
    emailPassword.value = ''
    emailFeedback.value = { kind: 'success', message: '邮箱已更新。' }
  } else {
    passwordFeedback.value = {
      kind: 'error',
      message: result.problem?.message ?? '更新失败，请重试。',
    }
  }
}
</script>

<template>
  <SettingsView title="个人资料" description="管理账户信息与登录邮箱。">
    <div v-if="auth.status === 'authenticated' && auth.user && auth.session">
      <SettingsSection title="账号信息">
        <div class="account-row">
          <UserAvatar
            class="account-avatar"
            :name="auth.user.display_name"
            :src="avatarUrl(auth.user.avatar_version)"
            :size="64"
          />
          <div class="account-name">
            <strong>{{ auth.user.display_name }}</strong>
            <span>{{ auth.user.email }}</span>
          </div>
          <el-button class="account-edit" @click="openProfileEditor">
            <AppIcon name="pencil" :size="16" />
            <span>编辑</span>
          </el-button>
        </div>
        <div class="avatar-actions">
          <input
            ref="avatarInput"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            hidden
            @change="onAvatarSelected"
          />
          <el-button
            :loading="auth.pending === 'avatar'"
            :disabled="Boolean(auth.pending) && auth.pending !== 'avatar'"
            @click="chooseAvatar"
          >
            更换头像
          </el-button>
          <el-button
            v-if="auth.user.avatar_version"
            :disabled="Boolean(auth.pending)"
            @click="removeAvatar"
          >
            移除头像
          </el-button>
          <p
            v-if="avatarFeedback"
            class="field-feedback avatar-feedback"
            :class="avatarFeedback.kind"
            role="status"
            data-testid="avatar-feedback"
          >
            {{ avatarFeedback.message }}
          </p>
        </div>
      </SettingsSection>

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
  </SettingsView>
</template>

<style scoped>
.account-row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding-block: var(--space-3);
}

.account-avatar {
  border: 1px solid var(--page2-line);
  font-family: var(--font-display);
  font-weight: 600;
}

.account-name {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: 2px;
}

.account-name strong {
  color: var(--page2-ink);
  font-size: 1.125rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.account-name span {
  color: var(--page2-muted);
  font-size: var(--text-label);
  overflow-wrap: anywhere;
}

.account-edit {
  flex: 0 0 auto;
  gap: 6px;
}

.avatar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding-bottom: var(--space-3);
}

.avatar-feedback {
  flex: 1 0 100%;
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
