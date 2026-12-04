<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElDialog } from 'element-plus'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import UserAvatar from '../../shared/ui/UserAvatar.vue'
import { avatarUrl } from '../auth/avatar'
import { useAuthStore } from '../auth/store'
import SettingsSection from './SettingsSection.vue'
import SettingsView from './SettingsView.vue'

type FieldFeedback = { kind: 'success' | 'error'; message: string }
type AvatarAction = { type: 'upload'; file: File } | { type: 'remove' } | null

const AVATAR_MAX_BYTES = 2 * 1024 * 1024
const AVATAR_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])

const auth = useAuthStore()

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarAction = ref<AvatarAction>(null)
const avatarPreview = ref<string | null>(null)
const avatarFeedback = ref<FieldFeedback | null>(null)
const displayName = ref('')
const email = ref('')
const emailPassword = ref('')
const editingProfile = ref(false)
const saving = ref(false)
const nameFeedback = ref<FieldFeedback | null>(null)
const emailFeedback = ref<FieldFeedback | null>(null)
const passwordFeedback = ref<FieldFeedback | null>(null)

const avatarPreviewSrc = computed(() => {
  if (avatarAction.value?.type === 'upload') return avatarPreview.value
  if (avatarAction.value?.type === 'remove') return null
  return avatarUrl(auth.user?.avatar_version ?? null)
})

const canRemoveAvatar = computed(
  () => Boolean(auth.user?.avatar_version) || avatarAction.value?.type === 'upload',
)

const hasChanges = computed(
  () =>
    displayName.value.trim() !== (auth.user?.display_name ?? '') ||
    email.value.trim() !== (auth.user?.email ?? '') ||
    avatarAction.value !== null,
)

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

function revokeAvatarPreview() {
  if (avatarPreview.value) {
    URL.revokeObjectURL(avatarPreview.value)
    avatarPreview.value = null
  }
}

onBeforeUnmount(revokeAvatarPreview)

function openProfileEditor() {
  if (auth.user) {
    displayName.value = auth.user.display_name
    email.value = auth.user.email
  }
  emailPassword.value = ''
  revokeAvatarPreview()
  avatarAction.value = null
  nameFeedback.value = null
  emailFeedback.value = null
  passwordFeedback.value = null
  avatarFeedback.value = null
  editingProfile.value = true
}

function cancelProfileEdit() {
  editingProfile.value = false
}

function discardProfileEditor() {
  revokeAvatarPreview()
  avatarAction.value = null
  avatarFeedback.value = null
  nameFeedback.value = null
  emailFeedback.value = null
  passwordFeedback.value = null
  emailPassword.value = ''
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

function onAvatarSelected(event: Event) {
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
  revokeAvatarPreview()
  avatarPreview.value = URL.createObjectURL(file)
  avatarAction.value = { type: 'upload', file }
  avatarFeedback.value = null
}

function stageAvatarRemoval() {
  revokeAvatarPreview()
  avatarAction.value = auth.user?.avatar_version ? { type: 'remove' } : null
  avatarFeedback.value = null
}

async function saveProfile() {
  if (saving.value || !auth.user) return
  const name = displayName.value.trim()
  if (!name || Array.from(name).length > 60) {
    nameFeedback.value = { kind: 'error', message: '显示名称须为 1–60 个字符。' }
    return
  }
  const nextEmail = email.value.trim()
  if (!nextEmail) {
    emailFeedback.value = { kind: 'error', message: '请填写邮箱。' }
    return
  }
  const nameChanged = name !== auth.user.display_name
  const emailChanged = nextEmail !== auth.user.email
  if (emailChanged && !emailPassword.value) {
    passwordFeedback.value = { kind: 'error', message: '修改邮箱需要填写当前密码。' }
    return
  }
  saving.value = true
  nameFeedback.value = null
  emailFeedback.value = null
  passwordFeedback.value = null
  avatarFeedback.value = null
  try {
    const action = avatarAction.value
    if (action?.type === 'upload') {
      const result = await auth.uploadAvatar(action.file)
      if (!result.ok) {
        avatarFeedback.value = {
          kind: 'error',
          message: result.problem?.message ?? '更新失败，请重试。',
        }
        return
      }
      revokeAvatarPreview()
      avatarAction.value = null
      avatarFeedback.value = { kind: 'success', message: '头像已更新。' }
    } else if (action?.type === 'remove') {
      const result = await auth.removeAvatar()
      if (!result.ok) {
        avatarFeedback.value = {
          kind: 'error',
          message: result.problem?.message ?? '移除失败，请重试。',
        }
        return
      }
      avatarAction.value = null
      avatarFeedback.value = { kind: 'success', message: '头像已移除，将显示姓名首字。' }
    }

    if (!nameChanged && !emailChanged) return
    const result = await auth.updateProfile(
      emailChanged
        ? {
            email: nextEmail,
            current_password: emailPassword.value,
            ...(nameChanged ? { display_name: name } : {}),
          }
        : { display_name: name },
    )
    if (!result.ok) {
      const message = result.problem?.message ?? '更新失败，请重试。'
      if (emailChanged) {
        passwordFeedback.value = { kind: 'error', message }
      } else {
        nameFeedback.value = { kind: 'error', message }
      }
      return
    }
    if (nameChanged) {
      displayName.value = name
      nameFeedback.value = { kind: 'success', message: '显示名称已更新。' }
    }
    if (emailChanged) {
      email.value = nextEmail
      emailPassword.value = ''
      emailFeedback.value = { kind: 'success', message: '邮箱已更新。' }
    }
  } finally {
    saving.value = false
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
      </SettingsSection>

      <ElDialog
        v-model="editingProfile"
        title="更新个人信息"
        width="min(600px, 92vw)"
        :close-on-click-modal="false"
        @closed="discardProfileEditor"
      >
        <form class="edit-form" novalidate @submit.prevent="saveProfile">
          <div class="avatar-field">
            <div class="avatar-editor">
              <span class="avatar-label">头像</span>
              <input
                ref="avatarInput"
                type="file"
                accept="image/png,image/jpeg,image/webp"
                hidden
                @change="onAvatarSelected"
              />
              <button
                type="button"
                class="avatar-trigger"
                aria-label="更换头像"
                :disabled="saving"
                @click="chooseAvatar"
              >
                <UserAvatar
                  class="edit-avatar"
                  :name="auth.user.display_name"
                  :src="avatarPreviewSrc"
                  :size="56"
                />
              </button>
              <button
                v-if="canRemoveAvatar"
                type="button"
                class="avatar-remove"
                aria-label="移除头像"
                :disabled="saving"
                @click="stageAvatarRemoval"
              >
                <AppIcon name="close" :size="16" />
              </button>
            </div>
            <p
              v-if="avatarFeedback"
              class="field-feedback"
              :class="avatarFeedback.kind"
              role="status"
              data-testid="avatar-feedback"
            >
              {{ avatarFeedback.message }}
            </p>
          </div>

          <div class="edit-field">
            <label for="edit-display-name">显示名称</label>
            <input
              id="edit-display-name"
              v-model="displayName"
              name="display_name"
              autocomplete="nickname"
              :class="{ 'has-error': nameFeedback?.kind === 'error' }"
              :aria-invalid="nameFeedback?.kind === 'error'"
              :disabled="saving"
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
              :disabled="saving"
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
              :disabled="saving"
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
            <el-button :disabled="saving" @click="cancelProfileEdit">取消</el-button>
            <el-button
              type="primary"
              native-type="submit"
              :loading="saving"
              :disabled="saving || !hasChanges"
            >
              保存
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

.avatar-field {
  display: grid;
  gap: var(--space-2);
}

.avatar-editor {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.avatar-label {
  color: var(--page2-ink);
  font-size: var(--text-body);
  font-weight: 500;
}

.avatar-trigger {
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: none;
  line-height: 0;
  cursor: pointer;
}

.avatar-trigger:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}

.avatar-trigger:disabled {
  cursor: default;
  opacity: 0.7;
}

.edit-avatar {
  border: 1px solid var(--page2-line);
  font-family: var(--font-display);
  font-weight: 600;
}

.avatar-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: none;
  color: var(--page2-muted);
  cursor: pointer;
}

.avatar-remove:hover {
  color: var(--page2-ink);
}

.avatar-remove:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.avatar-remove:disabled {
  cursor: default;
  opacity: 0.7;
}

.edit-form {
  display: grid;
  gap: var(--space-5);
}

.edit-field {
  display: grid;
  gap: var(--space-2);
}

.edit-field label {
  color: var(--page2-ink);
  font-size: var(--text-body);
  font-weight: 500;
}

.edit-field input {
  width: 100%;
  min-height: 44px;
  padding: 10px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font-size: var(--text-body);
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
  gap: var(--space-2);
  padding-top: var(--space-2);
}

:deep(.el-dialog__title) {
  color: var(--page2-ink);
  font-size: var(--text-section);
  font-weight: 600;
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
