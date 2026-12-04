<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessageBox, ElTag } from 'element-plus'
import { displayDate } from '../sources/presentation'
import StatePanel from '../../shared/ui/StatePanel.vue'
import UserAvatar from '../../shared/ui/UserAvatar.vue'
import SettingsSection from '../settings/SettingsSection.vue'
import SettingsView from '../settings/SettingsView.vue'
import { useAuthStore } from '../auth/store'
import {
  adminError,
  readAdminUsers,
  resetAdminUserPassword,
  updateAdminUserRole,
  updateAdminUserStatus,
} from './api'
import { adminPasswordResetSchema } from './contracts'
import type { AdminAccountType, AdminUser, AdminUserStatus } from './contracts'

const PAGE_SIZE = 20

const auth = useAuthStore()
const users = ref<AdminUser[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const busy = ref<{ id: string; kind: 'status' | 'role' } | null>(null)
const error = ref('')
const notice = ref('')
const filters = reactive<{
  search: string
  status: '' | AdminUserStatus
  accountType: '' | AdminAccountType
}>({
  search: '',
  status: '',
  accountType: '',
})

const passwordOpen = ref(false)
const passwordTarget = ref<AdminUser | null>(null)
const passwordForm = reactive({ newPassword: '', confirmPassword: '' })
const passwordError = ref('')
const resetting = ref(false)

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const rangeStart = computed(() => (total.value === 0 ? 0 : (page.value - 1) * PAGE_SIZE + 1))
const rangeEnd = computed(() => Math.min(page.value * PAGE_SIZE, total.value))
const passwordTargetLabel = computed(() =>
  passwordTarget.value
    ? `${passwordTarget.value.display_name}（${passwordTarget.value.email}）`
    : '',
)

const statusLabels: Record<AdminUserStatus, string> = {
  active: '有效',
  disabled: '已停用',
  pending: '待激活',
}
const roleLabels: Record<AdminAccountType, string> = {
  admin: '管理员',
  applicant: '普通用户',
}

function statusTagType(status: AdminUserStatus): 'success' | 'warning' | 'info' {
  if (status === 'active') return 'success'
  if (status === 'pending') return 'warning'
  return 'info'
}

function isSelf(user: AdminUser) {
  return auth.user?.id === user.id
}

function rowBusy(user: AdminUser) {
  return busy.value?.id === user.id
}

function busyWith(user: AdminUser, kind: 'status' | 'role') {
  return busy.value?.id === user.id && busy.value.kind === kind
}

function replaceUser(updated: AdminUser) {
  users.value = users.value.map((item) => (item.id === updated.id ? updated : item))
}

let controller: AbortController | undefined

async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  try {
    const result = await readAdminUsers(
      {
        search: filters.search.trim() || undefined,
        status: filters.status || undefined,
        account_type: filters.accountType || undefined,
        limit: PAGE_SIZE,
        offset: (page.value - 1) * PAGE_SIZE,
      },
      request.signal,
    )
    users.value = result.users
    total.value = result.total
    if (page.value > 1 && users.value.length === 0 && result.total > 0) {
      page.value = Math.min(page.value, Math.ceil(result.total / PAGE_SIZE))
      await load()
    }
  } catch (cause) {
    if (!request.signal.aborted)
      error.value = adminError(cause, '当前账户不是管理员，无法管理用户。')
  } finally {
    if (controller === request) loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  void load()
}

function resetFilters() {
  filters.search = ''
  filters.status = ''
  filters.accountType = ''
  applyFilters()
}

function goPage(next: number) {
  if (next < 1 || next > pageCount.value || next === page.value) return
  page.value = next
  void load()
}

async function confirmAction(message: string, title: string, confirmButtonText: string) {
  try {
    await ElMessageBox.confirm(message, title, {
      confirmButtonText,
      cancelButtonText: '取消',
      type: 'warning',
    })
    return true
  } catch {
    return false
  }
}

async function toggleStatus(user: AdminUser) {
  if (rowBusy(user)) return
  const nextStatus: AdminUserStatus = user.status === 'active' ? 'disabled' : 'active'
  if (
    nextStatus === 'disabled' &&
    !(await confirmAction(
      `停用“${user.display_name}”后，该账户的全部登录会话将立即失效。继续？`,
      '停用账户',
      '停用账户',
    ))
  )
    return
  busy.value = { id: user.id, kind: 'status' }
  error.value = ''
  notice.value = ''
  try {
    const updated = await updateAdminUserStatus(user.id, nextStatus, new AbortController().signal)
    replaceUser(updated)
    notice.value =
      nextStatus === 'disabled' ? `已停用 ${user.display_name}。` : `已启用 ${user.display_name}。`
    await load()
  } catch (cause) {
    const message = adminError(cause, '当前账户不是管理员，无法管理用户。')
    await load()
    error.value = message
  } finally {
    busy.value = null
  }
}

async function toggleRole(user: AdminUser) {
  if (rowBusy(user)) return
  const nextRole: AdminAccountType = user.account_type === 'admin' ? 'applicant' : 'admin'
  const message =
    nextRole === 'admin'
      ? `将“${user.display_name}”设为管理员后，该账户可以管理其他用户与运行配置。继续？`
      : `将“${user.display_name}”改为普通用户后，该账户将失去管理权限。继续？`
  if (!(await confirmAction(message, '调整管理员身份', '确认调整'))) return
  busy.value = { id: user.id, kind: 'role' }
  error.value = ''
  notice.value = ''
  try {
    const updated = await updateAdminUserRole(user.id, nextRole, new AbortController().signal)
    replaceUser(updated)
    notice.value =
      nextRole === 'admin'
        ? `已将 ${user.display_name} 设为管理员。`
        : `已将 ${user.display_name} 改为普通用户。`
    await load()
  } catch (cause) {
    const message = adminError(cause, '当前账户不是管理员，无法管理用户。')
    await load()
    error.value = message
  } finally {
    busy.value = null
  }
}

function openPasswordReset(user: AdminUser) {
  passwordTarget.value = user
  passwordForm.newPassword = ''
  passwordForm.confirmPassword = ''
  passwordError.value = ''
  notice.value = ''
  passwordOpen.value = true
}

async function submitPasswordReset() {
  const target = passwordTarget.value
  if (!target || resetting.value) return
  passwordError.value = ''
  if (passwordForm.newPassword !== passwordForm.confirmPassword) {
    passwordError.value = '两次输入的新密码不一致。'
    return
  }
  const parsed = adminPasswordResetSchema.safeParse({
    new_password: passwordForm.newPassword,
  })
  if (!parsed.success) {
    passwordError.value = parsed.error.issues[0]?.message ?? '请核对新密码。'
    return
  }
  resetting.value = true
  try {
    const updated = await resetAdminUserPassword(
      target.id,
      parsed.data.new_password,
      new AbortController().signal,
    )
    replaceUser(updated)
    passwordOpen.value = false
    notice.value = `已重置 ${target.display_name} 的密码，该账户需要重新登录。`
  } catch (cause) {
    passwordError.value = adminError(cause, '当前账户不是管理员，无法管理用户。')
  } finally {
    resetting.value = false
  }
}

onMounted(load)
onUnmounted(() => controller?.abort())
</script>

<template>
  <SettingsView
    title="用户管理"
    description="查看已注册账户，调整访问状态与管理员身份。"
    data-testid="admin-users"
  >
    <form class="user-filters" role="search" @submit.prevent="applyFilters">
      <ElInput
        v-model="filters.search"
        class="user-search"
        aria-label="搜索账户"
        placeholder="搜索邮箱或显示名称"
        maxlength="160"
        clearable
        data-testid="user-search"
        @clear="applyFilters"
      />
      <select
        v-model="filters.status"
        class="user-select"
        aria-label="账户状态"
        data-testid="user-status-filter"
        @change="applyFilters"
      >
        <option value="">全部状态</option>
        <option value="active">有效</option>
        <option value="disabled">已停用</option>
        <option value="pending">待激活</option>
      </select>
      <select
        v-model="filters.accountType"
        class="user-select"
        aria-label="账户类型"
        data-testid="user-account-type-filter"
        @change="applyFilters"
      >
        <option value="">全部账户</option>
        <option value="applicant">普通用户</option>
        <option value="admin">管理员</option>
      </select>
      <ElButton type="primary" native-type="submit" :loading="loading">查询</ElButton>
      <ElButton :disabled="loading" @click="resetFilters">重置</ElButton>
    </form>

    <p v-if="notice" role="status" class="admin-notice-text">{{ notice }}</p>
    <p v-if="error && users.length" role="alert" class="error-text" data-testid="admin-users-error">
      {{ error }}
    </p>

    <StatePanel
      v-if="loading && !users.length"
      kind="loading"
      title="正在读取用户"
      description="请稍候，正在连接账户服务。"
    />
    <StatePanel
      v-else-if="error && !users.length"
      kind="error"
      title="无法读取用户"
      :description="error"
      retry
      @retry="load"
    />
    <SettingsSection v-else title="账户">
      <p v-if="!users.length" class="user-empty" data-testid="user-empty">没有符合条件的账户。</p>
      <div v-else class="user-table">
        <div class="user-table-head" aria-hidden="true">
          <span>账户</span>
          <span>角色与状态</span>
          <span>操作</span>
        </div>
        <article
          v-for="user in users"
          :key="user.id"
          class="user-row"
          data-testid="user-row"
          :data-user-id="user.id"
          :data-status="user.status"
        >
          <div class="user-identity">
            <UserAvatar :name="user.display_name" :src="null" :size="36" />
            <div class="user-text">
              <strong>{{ user.display_name }}</strong>
              <span>{{ user.email }}</span>
              <span class="user-created">创建于 {{ displayDate(user.created_at) }}</span>
            </div>
          </div>
          <div class="user-badges">
            <ElTag effect="plain">{{ roleLabels[user.account_type] }}</ElTag>
            <ElTag :type="statusTagType(user.status)" effect="plain">{{
              statusLabels[user.status]
            }}</ElTag>
            <ElTag v-if="isSelf(user)" type="info" effect="plain">当前账户</ElTag>
          </div>
          <div class="user-actions">
            <span v-if="isSelf(user)" class="user-self-note">在个人资料中管理</span>
            <template v-else>
              <ElButton
                :loading="busyWith(user, 'status')"
                :disabled="rowBusy(user)"
                :data-testid="`user-status-${user.id}`"
                @click="toggleStatus(user)"
                >{{ user.status === 'active' ? '停用' : '启用' }}</ElButton
              >
              <ElButton
                :loading="busyWith(user, 'role')"
                :disabled="rowBusy(user)"
                :data-testid="`user-role-${user.id}`"
                @click="toggleRole(user)"
                >{{ user.account_type === 'admin' ? '设为普通用户' : '设为管理员' }}</ElButton
              >
              <ElButton
                :disabled="rowBusy(user)"
                :data-testid="`user-reset-password-${user.id}`"
                @click="openPasswordReset(user)"
                >重置密码</ElButton
              >
            </template>
          </div>
        </article>
      </div>
      <div class="user-pager">
        <span
          >共 {{ total }} 个账户<template v-if="total">
            ，当前 {{ rangeStart }}–{{ rangeEnd }}</template
          ></span
        >
        <div class="user-pager-actions">
          <ElButton :disabled="loading || page <= 1" @click="goPage(page - 1)">上一页</ElButton>
          <ElButton :disabled="loading || page >= pageCount" @click="goPage(page + 1)"
            >下一页</ElButton
          >
        </div>
      </div>
    </SettingsSection>

    <ElDialog
      v-model="passwordOpen"
      title="重置密码"
      width="min(480px, 92vw)"
      :close-on-click-modal="false"
      @closed="passwordTarget = null"
    >
      <form class="password-form" novalidate @submit.prevent="submitPasswordReset">
        <p v-if="passwordTarget" class="password-target">
          为 {{ passwordTargetLabel }} 设置新密码。重置后该账户的全部登录会话立即失效。
        </p>
        <label class="password-field" for="reset-password">
          <span>新密码</span>
          <ElInput
            id="reset-password"
            v-model="passwordForm.newPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="resetting"
          />
        </label>
        <label class="password-field" for="reset-password-confirm">
          <span>确认新密码</span>
          <ElInput
            id="reset-password-confirm"
            v-model="passwordForm.confirmPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="resetting"
          />
        </label>
        <p v-if="passwordError" role="alert" class="error-text" data-testid="user-password-error">
          {{ passwordError }}
        </p>
        <div class="form-actions">
          <ElButton
            type="primary"
            native-type="submit"
            :loading="resetting"
            data-testid="user-password-submit"
            >重置密码</ElButton
          >
          <ElButton :disabled="resetting" @click="passwordOpen = false">取消</ElButton>
        </div>
      </form>
    </ElDialog>
  </SettingsView>
</template>

<style scoped>
.admin-notice-text {
  color: var(--detail-ink);
  font-size: var(--text-small);
}

.user-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.user-search {
  width: 280px;
  max-width: 100%;
}

.user-select {
  min-height: 40px;
  padding: 0 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font: inherit;
  font-size: var(--text-label);
}

.user-select:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.user-empty {
  margin: 0;
  padding-block: var(--space-4);
  border-top: 1px solid var(--page2-line);
  color: var(--page2-muted);
  font-size: var(--text-label);
  line-height: 1.6;
}

.user-table {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr) auto;
  column-gap: var(--space-5);
  min-width: 0;
}

.user-table-head,
.user-row {
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
  align-items: center;
}

.user-table-head {
  padding-block: var(--space-2);
  border-top: 1px solid var(--page2-line);
  color: var(--page2-muted);
  font-size: var(--text-micro);
  font-weight: 600;
}

.user-table-head span:last-child {
  justify-self: end;
}

.user-row {
  padding-block: var(--space-4);
  border-top: 1px solid var(--page2-line);
}

.user-identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}

.user-text {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.user-text strong {
  font-size: var(--text-label);
}

.user-text span {
  color: var(--page2-muted);
  font-size: var(--text-small);
  overflow-wrap: anywhere;
}

.user-text .user-created {
  font-size: var(--text-micro);
}

.user-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.user-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}

.user-actions .el-button + .el-button {
  margin-left: 0;
}

.user-self-note {
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.user-pager {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.user-pager-actions {
  display: flex;
  gap: var(--space-2);
}

.user-pager-actions .el-button + .el-button {
  margin-left: 0;
}

.password-form {
  display: grid;
  gap: var(--space-4);
}

.password-target {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.6;
}

.password-field {
  display: grid;
  gap: var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
}

@media (max-width: 720px) {
  .user-search,
  .user-select {
    width: 100%;
  }

  .user-table {
    display: block;
  }

  .user-table-head {
    display: none;
  }

  .user-row {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
  }

  .user-actions {
    justify-content: flex-start;
  }
}
</style>
