<script setup lang="ts">
import { computed } from 'vue'
import { ElSwitch } from 'element-plus'
import { factAccessScopeLabel } from './factAccessContracts'
import { useFactAccess } from './useFactAccess'

const factAccess = useFactAccess()
const enabled = computed(() => factAccess.state.value?.enabled)
const consent = computed(() => factAccess.state.value?.consent ?? null)
const disclosure = computed(() => factAccess.state.value?.disclosure ?? null)

async function beforeChange() {
  if (enabled.value === undefined || factAccess.busy.value) return false
  const target = !enabled.value
  const message = target
    ? '打开后，外部模型可在本人全部事项中读取个人信息。是否打开常驻授权？'
    : '关闭后可停止模型获取个人信息，是否关闭？'
  if (!window.confirm(message)) return false
  return factAccess.setEnabled(target)
}
</script>

<template>
  <section class="card fact-access-card" aria-labelledby="fact-access-title">
    <header class="fact-access-head">
      <div>
        <h2 id="fact-access-title">模型读取个人事实</h2>
        <p class="muted">允许模型读取个人信息。你也可以申请临时同意。</p>
      </div>
      <ElSwitch
        v-if="enabled !== undefined"
        data-testid="fact-access-switch"
        aria-label="允许外部模型读取个人事实"
        size="large"
        :model-value="enabled"
        :loading="factAccess.busy.value"
        :disabled="factAccess.busy.value"
        :before-change="beforeChange"
      />
    </header>
    <p v-if="consent" class="fact-access-version">
      常驻授权 v{{ consent.version_no }} 已生效，覆盖全部事项与后续更换的外部模型服务。
    </p>
    <details v-if="disclosure" class="fact-access-disclosure">
      <summary>查看披露详情</summary>
      <dl data-testid="fact-access-disclosure">
        <div>
          <dt>服务商</dt>
          <dd>{{ disclosure.provider }}</dd>
        </div>
        <div>
          <dt>模型名称</dt>
          <dd>{{ disclosure.model || '服务端尚未提供' }}</dd>
        </div>
        <div class="wide">
          <dt>用途</dt>
          <dd>{{ disclosure.purposes.map(factAccessScopeLabel).join('、') }}</dd>
        </div>
        <div class="wide">
          <dt>读取范围</dt>
          <dd>{{ disclosure.fact_categories.map(factAccessScopeLabel).join('、') }}</dd>
        </div>
        <div class="wide">
          <dt>授权范围</dt>
          <dd>{{ disclosure.consent_scope }}</dd>
        </div>
        <div class="wide">
          <dt>数据处理说明</dt>
          <dd>{{ disclosure.data_handling }}</dd>
        </div>
      </dl>
    </details>
    <p
      v-if="factAccess.error.value"
      class="error-text"
      role="alert"
      data-testid="fact-access-error"
    >
      {{ factAccess.error.value }}
    </p>
    <p
      v-if="factAccess.notice.value"
      class="fact-access-notice"
      role="status"
      data-testid="fact-access-notice"
    >
      {{ factAccess.notice.value }}
    </p>
    <button
      v-if="!factAccess.state.value && !factAccess.busy.value"
      type="button"
      class="fact-access-retry"
      @click="factAccess.refresh"
    >
      重新读取授权状态
    </button>
  </section>
</template>

<style scoped>
.fact-access-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3) var(--space-5);
}

.fact-access-head h2 {
  margin: 0;
}

.fact-access-head .muted {
  max-width: 60ch;
  margin: 6px 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
}

.fact-access-head > .el-switch {
  margin-left: auto;
}

.fact-access-version,
.fact-access-notice {
  margin: var(--space-3) 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.6;
}

.fact-access-disclosure {
  margin-top: var(--space-4);
}

.fact-access-disclosure summary {
  color: var(--page2-brand);
  font-size: var(--text-label);
  font-weight: 600;
  cursor: pointer;
}

.fact-access-disclosure dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-5);
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
}

.fact-access-disclosure dl .wide {
  grid-column: 1 / -1;
}

.fact-access-disclosure dt {
  margin-bottom: 3px;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.fact-access-disclosure dd {
  margin: 0;
  color: var(--page2-ink);
  overflow-wrap: anywhere;
}

.fact-access-retry {
  margin-top: var(--space-3);
  padding: 0;
  border: 0;
  background: none;
  color: var(--page2-brand);
  cursor: pointer;
  font-family: inherit;
  font-size: var(--text-label);
  font-weight: 600;
}

@media (max-width: 700px) {
  .fact-access-disclosure dl {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
