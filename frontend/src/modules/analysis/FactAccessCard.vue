<script setup lang="ts">
import { computed } from 'vue'
import { ElMessageBox, ElSwitch } from 'element-plus'
import { factAccessScopeLabel } from './factAccessContracts'
import { useFactAccess } from './useFactAccess'

const factAccess = useFactAccess()
const enabled = computed(() => factAccess.state.value?.enabled)
const disclosure = computed(() => factAccess.state.value?.disclosure ?? null)

async function beforeChange() {
  if (enabled.value === undefined || factAccess.busy.value) return false
  const target = !enabled.value
  const message = target
    ? '打开后，模型可获取个人信息。是否打开常驻授权？'
    : '关闭后，可停止模型获取个人信息，是否关闭常驻授权？'
  try {
    await ElMessageBox.confirm(message, '模型读取个人事实', {
      confirmButtonText: target ? '打开常驻授权' : '关闭常驻授权',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return false
  }
  return factAccess.setEnabled(target)
}
</script>

<template>
  <section class="fact-access" aria-labelledby="fact-access-title">
    <div class="fact-access-row">
      <div class="fact-access-text">
        <h2 id="fact-access-title">模型读取个人事实</h2>
        <p>允许模型读取个人信息。你也可以申请临时同意。</p>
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
    </div>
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
.fact-access {
  display: grid;
  min-width: 0;
}

.fact-access-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3) var(--space-6);
  padding-block: var(--space-4);
  border-top: 1px solid var(--page2-line);
}

.fact-access-text {
  min-width: 0;
}

.fact-access-row h2 {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
}

.fact-access-text p {
  max-width: 56ch;
  margin: 2px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

.fact-access-notice {
  margin: var(--space-3) 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.6;
}

.fact-access-disclosure {
  margin: 0;
  padding-block: var(--space-3);
  border-top: 1px solid var(--page2-line);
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
  justify-self: start;
  margin-top: var(--space-2);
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
