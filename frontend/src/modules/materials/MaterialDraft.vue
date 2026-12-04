<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import {
  cancelFactAccessGrant,
  createFactAccessGrant,
  factAccessError,
  readFactAccess,
} from '../analysis/factAccessApi'
import { factLabel, type Fact } from '../facts/contracts'
import { factsError, listFacts } from '../facts/api'
import { cancelDraft, draftVersion } from './api'
import type { MaterialVersionDetail } from './contracts'
import { describeMaterialFailure, isOperationNotFound } from './errors'
import { factsUnchanged } from './draftFacts'

const MAX_DRAFT_FACTS = 50

const props = defineProps<{
  matterId: string
  materialId: string
  currentVersion: MaterialVersionDetail | null
}>()
const emit = defineEmits<{ created: []; close: []; busy: [boolean]; refresh: [] }>()

const facts = ref<Fact[]>([])
const factsLoading = ref(true)
const factsLoadError = ref('')

const selectedFactIds = ref<string[]>([])
const instruction = ref('')
const revise = ref(false)
const confirmed = ref(false)
const submitting = ref(false)
const cancelling = ref(false)
const draftKey = ref('')
const cancelled = ref(false)
const draftStarted = ref(false)
const draftController = ref<AbortController | null>(null)
const feedback = ref<{ kind: 'success' | 'error'; message: string } | null>(null)

const selectableFacts = computed(() =>
  facts.value.filter((fact) => fact.status === 'active' && fact.version_status === 'confirmed'),
)
const canRevise = computed(() => props.currentVersion?.status === 'draft')
const selectedFacts = computed(() =>
  selectedFactIds.value
    .map((id) => facts.value.find((fact) => fact.fact_id === id))
    .filter((fact): fact is Fact => fact !== undefined),
)

// 指令与修订方式变化时作废幂等键，避免把改动后的输入重放到旧操作；相同输入重试则复用。
watch([instruction, revise], () => {
  draftKey.value = ''
})
watch(submitting, (value) => emit('busy', value))

async function loadFacts() {
  factsLoading.value = true
  factsLoadError.value = ''
  try {
    facts.value = await listFacts(null, new AbortController().signal)
  } catch (cause) {
    factsLoadError.value = factsError(cause)
  } finally {
    factsLoading.value = false
  }
}

function toggleFact(factId: string) {
  const index = selectedFactIds.value.indexOf(factId)
  if (index === -1) {
    if (selectedFactIds.value.length >= MAX_DRAFT_FACTS) {
      feedback.value = {
        kind: 'error',
        message: `一次草拟最多选择 ${MAX_DRAFT_FACTS} 项事实。`,
      }
      return
    }
    selectedFactIds.value.push(factId)
  } else {
    selectedFactIds.value.splice(index, 1)
  }
  // 所选事实变化：作废幂等键，并要求重新确认外发披露。
  draftKey.value = ''
  confirmed.value = false
}

async function selectedFactsUnchanged(): Promise<'ok' | 'changed' | 'unavailable'> {
  let latest: Fact[]
  try {
    latest = await listFacts(null, new AbortController().signal)
  } catch {
    return 'unavailable'
  }
  return factsUnchanged(facts.value, latest, selectedFactIds.value) ? 'ok' : 'changed'
}

async function startDraft() {
  if (!selectedFactIds.value.length) {
    feedback.value = { kind: 'error', message: '请至少选择一项已确认的事实。' }
    return
  }
  if (selectedFactIds.value.length > MAX_DRAFT_FACTS) {
    feedback.value = { kind: 'error', message: `一次草拟最多选择 ${MAX_DRAFT_FACTS} 项事实。` }
    return
  }
  if (!confirmed.value) {
    feedback.value = { kind: 'error', message: '请先确认将以上事实发送给模型用于本次草拟。' }
    return
  }
  submitting.value = true
  cancelled.value = false
  draftStarted.value = false
  feedback.value = null
  let grantId: string | undefined
  try {
    const factCheck = await selectedFactsUnchanged()
    if (factCheck === 'unavailable') {
      feedback.value = { kind: 'error', message: '无法复核所选事实，请稍后重试。' }
      return
    }
    if (factCheck === 'changed') {
      feedback.value = { kind: 'error', message: '所选事实已变化，请重新核对后再草拟。' }
      return
    }

    let mode: 'standing' | 'temporary'
    try {
      const state = await readFactAccess(new AbortController().signal)
      if (cancelled.value) return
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
    } catch (cause) {
      if (!cancelled.value) {
        feedback.value = { kind: 'error', message: factAccessError(cause) }
      }
      return
    }

    if (cancelled.value) {
      if (grantId)
        await cancelFactAccessGrant(grantId, new AbortController().signal).catch(() => {})
      return
    }

    draftKey.value = draftKey.value || crypto.randomUUID()
    const key = draftKey.value
    draftStarted.value = true
    const controller = new AbortController()
    draftController.value = controller
    try {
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
        controller.signal,
      )
      if (cancelled.value) {
        emit('refresh')
        return
      }
      draftKey.value = ''
      emit('created')
    } catch (cause) {
      if (!cancelled.value) {
        feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
      }
    } finally {
      draftController.value = null
    }
  } finally {
    submitting.value = false
  }
}

async function cancelPendingDraft() {
  cancelled.value = true
  draftController.value?.abort()
  if (!draftStarted.value) {
    feedback.value = { kind: 'success', message: '已请求取消草拟。' }
    return
  }
  cancelling.value = true
  let confirmed = false
  try {
    for (let attempt = 0; attempt < 3 && !confirmed; attempt++) {
      try {
        const result = await cancelDraft(
          props.materialId,
          draftKey.value,
          new AbortController().signal,
        )
        confirmed = result.cancelled
      } catch (cause) {
        if (isOperationNotFound(cause) && attempt < 2) {
          await new Promise((resolve) => setTimeout(resolve, 400))
          continue
        }
        throw cause
      }
    }
  } catch {
    // 取消结果无法确认；草拟请求已被中止，客户端不会处理其结果。
  } finally {
    cancelling.value = false
  }
  feedback.value = confirmed
    ? { kind: 'success', message: '草拟已取消。' }
    : { kind: 'success', message: '已请求取消，若已生成草稿请刷新核对。' }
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
      v-else-if="factsLoadError"
      kind="error"
      title="无法读取个人事实"
      :description="factsLoadError"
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

      <div v-if="selectedFacts.length" class="disclosure" aria-label="拟发送给模型的内容">
        <h4>拟发送给模型的内容</h4>
        <p class="muted">目的：材料草拟（生成或修订申请材料草稿）。</p>
        <ul class="disclosure-facts">
          <li v-for="fact in selectedFacts" :key="fact.fact_id">
            {{ factLabel(fact) }} · {{ fact.value_text }} · v{{ fact.version_no }}
          </li>
        </ul>
        <label class="confirm-check">
          <input v-model="confirmed" type="checkbox" :disabled="submitting" />
          本人确认将以上事实发送给模型用于本次草拟。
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
        <el-button v-if="submitting" :loading="cancelling" @click="cancelPendingDraft">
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

.disclosure {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--warning-line);
  border-radius: var(--radius-control);
  background: var(--warning-bg);
}

.disclosure h4 {
  margin: 0;
  font-size: var(--text-label);
  color: var(--warning-ink);
}

.disclosure p {
  margin: 0;
}

.disclosure-facts {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--text-small);
}

.confirm-check {
  display: inline-flex;
  align-items: flex-start;
  gap: var(--space-2);
  font-size: var(--text-label);
}
</style>
