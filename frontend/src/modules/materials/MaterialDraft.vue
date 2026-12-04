<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { createFactAccessGrant, factAccessError, readFactAccess } from '../analysis/factAccessApi'
import { factLabel, type Fact } from '../facts/contracts'
import { listFacts } from '../facts/api'
import { cancelDraft, draftVersion } from './api'
import type { MaterialVersionDetail } from './contracts'
import { describeMaterialFailure } from './errors'

const props = defineProps<{
  matterId: string
  materialId: string
  currentVersion: MaterialVersionDetail | null
}>()
const emit = defineEmits<{ created: []; close: [] }>()

const facts = ref<Fact[]>([])
const factsLoading = ref(true)
const factsError = ref('')

const selectedFactIds = ref<string[]>([])
const instruction = ref('')
const revise = ref(false)
const submitting = ref(false)
const cancelling = ref(false)
const draftKey = ref('')
const feedback = ref<{ kind: 'success' | 'error'; message: string } | null>(null)

const selectableFacts = computed(() =>
  facts.value.filter((fact) => fact.status === 'active' && fact.version_status === 'confirmed'),
)
const canRevise = computed(() => props.currentVersion?.status === 'draft')

async function loadFacts() {
  factsLoading.value = true
  factsError.value = ''
  try {
    facts.value = await listFacts(null, new AbortController().signal)
  } catch (cause) {
    factsError.value = factAccessError(cause)
  } finally {
    factsLoading.value = false
  }
}

function toggleFact(factId: string) {
  const index = selectedFactIds.value.indexOf(factId)
  if (index === -1) selectedFactIds.value.push(factId)
  else selectedFactIds.value.splice(index, 1)
}

async function startDraft() {
  if (!selectedFactIds.value.length) {
    feedback.value = { kind: 'error', message: '请至少选择一项已确认的事实。' }
    return
  }
  submitting.value = true
  feedback.value = null
  draftKey.value = crypto.randomUUID()
  const key = draftKey.value
  try {
    const state = await readFactAccess(new AbortController().signal)
    let mode: 'standing' | 'temporary'
    let grantId: string | undefined
    if (state.enabled) {
      mode = 'standing'
    } else {
      const grant = await createFactAccessGrant(
        props.matterId,
        new AbortController().signal,
        'material_draft',
        selectedFactIds.value,
      )
      grantId = grant.grant_id
      mode = 'temporary'
    }
    await draftVersion(
      props.materialId,
      {
        fact_ids: selectedFactIds.value,
        instruction: instruction.value.trim() || undefined,
        base_version_id: revise.value ? props.currentVersion?.version_id : undefined,
        fact_access_grant_id: grantId,
        expected_fact_access_mode: mode,
      },
      key,
      new AbortController().signal,
    )
    emit('created')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    submitting.value = false
  }
}

async function cancelPendingDraft() {
  cancelling.value = true
  feedback.value = null
  try {
    const result = await cancelDraft(props.materialId, draftKey.value, new AbortController().signal)
    feedback.value = {
      kind: result.cancelled ? 'success' : 'error',
      message: result.cancelled ? '已请求取消草拟。' : '草拟已结束，无法取消。',
    }
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    cancelling.value = false
  }
}

onMounted(loadFacts)
</script>

<template>
  <section class="card draft-panel" aria-label="模型草拟">
    <h3>模型草拟</h3>
    <p class="muted">
      选择要用于草拟的个人事实，模型据此生成或修订申请材料草稿。草拟不自动定稿，需逐块审阅后接受、拒绝或编辑。
    </p>

    <p v-if="feedback" class="draft-feedback" :class="feedback.kind" role="status">
      {{ feedback.message }}
    </p>

    <StatePanel v-if="factsLoading" kind="loading" title="正在读取个人事实" />
    <StatePanel
      v-else-if="factsError"
      kind="error"
      title="无法读取个人事实"
      :description="factsError"
      retry
      @retry="loadFacts"
    />
    <template v-else>
      <p v-if="!selectableFacts.length" class="muted">
        暂无可用于草拟的已确认事实，请先在个人事实库补充并确认。
      </p>
      <div v-else class="fact-picker" role="group" aria-label="选择事实">
        <label v-for="fact in selectableFacts" :key="fact.fact_id" class="fact-option">
          <input
            type="checkbox"
            :checked="selectedFactIds.includes(fact.fact_id)"
            :disabled="submitting"
            @change="toggleFact(fact.fact_id)"
          />
          <span>{{ factLabel(fact) }}</span>
        </label>
      </div>

      <el-input
        v-model="instruction"
        type="textarea"
        :rows="3"
        placeholder="草拟或改写指令（可选，最多 500 字）"
        maxlength="500"
        :disabled="submitting"
      />

      <label v-if="canRevise" class="revise-check">
        <input v-model="revise" type="checkbox" :disabled="submitting" /> 修订当前草稿 v{{
          currentVersion!.version_no
        }}
      </label>

      <div class="panel-actions">
        <el-button type="primary" :loading="submitting" @click="startDraft">开始草拟</el-button>
        <el-button v-if="submitting && draftKey" :loading="cancelling" @click="cancelPendingDraft">
          取消草拟
        </el-button>
        <el-button :disabled="submitting" @click="emit('close')">收起</el-button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.draft-panel {
  display: grid;
  gap: var(--space-3);
}

.draft-feedback {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-control);
  font-size: var(--text-label);
}

.draft-feedback.success {
  background: var(--success-bg);
  color: var(--success-ink);
}

.draft-feedback.error {
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.fact-picker {
  display: grid;
  gap: var(--space-2);
  max-height: 260px;
  overflow-y: auto;
  padding: var(--space-2);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
}

.fact-option {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-label);
}

.revise-check {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-label);
}
</style>
