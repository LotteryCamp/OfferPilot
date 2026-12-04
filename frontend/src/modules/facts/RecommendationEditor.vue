<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { ElButton, ElInput } from 'element-plus'
import { deleteFactDocument, factsError, uploadFactDocument } from './api'
import type { Fact, FactDocumentReference, FactWriteBody } from './contracts'
import {
  factDocumentUrl,
  formatDocumentSize,
  recommendationDocumentAccept,
  recommendationValueOf,
  validateRecommendationDocument,
} from './recommendation'

const props = defineProps<{
  fact: Fact | null
  blocked: boolean
  submitting: boolean
}>()
const emit = defineEmits<{ save: [body: FactWriteBody]; cancel: [] }>()

const recommender = ref('')
const rank = ref('')
const organization = ref('')
const signedDate = ref('')
const document = ref<FactDocumentReference | null>(null)
const originalDocumentId = ref<string | null>(null)
const uploading = ref(false)
const problem = ref('')
const initial = ref('')
let uploadController: AbortController | undefined
let saved = false
let released = false

const draft = computed(() =>
  JSON.stringify([recommender.value, rank.value, organization.value, signedDate.value]),
)
const pendingDocumentId = computed(() => {
  const id = document.value?.document_id ?? null
  return id && id !== originalDocumentId.value ? id : null
})
const dirty = computed(
  () => uploading.value || draft.value !== initial.value || pendingDocumentId.value !== null,
)
defineExpose({ dirty, commit })

function applyFact(fact: Fact | null) {
  const value = recommendationValueOf(fact)
  recommender.value = value?.recommender ?? ''
  rank.value = value?.rank ?? ''
  organization.value = value?.organization ?? ''
  signedDate.value = value?.signed_date ?? ''
  document.value = value?.document ?? null
  originalDocumentId.value = value?.document.document_id ?? null
  problem.value = ''
  initial.value = draft.value
}
watch(() => props.fact, applyFact, { immediate: true })

function optionalText(raw: string, label: string, maximum: number) {
  const value = raw.trim()
  if (!value) return null
  if (value.length > maximum) throw new Error(`${label}最长 ${maximum} 字符`)
  return value
}

async function removeUnreferenced(documentId: string) {
  try {
    await deleteFactDocument(documentId, new AbortController().signal)
  } catch {
    return
  }
}

async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || props.blocked || props.submitting || uploading.value) return
  const invalid = validateRecommendationDocument(file)
  if (invalid) {
    problem.value = invalid
    return
  }
  const previous = pendingDocumentId.value
  problem.value = ''
  uploading.value = true
  const controller = new AbortController()
  uploadController = controller
  try {
    const uploaded = await uploadFactDocument(file, controller.signal)
    document.value = uploaded
    if (previous && previous !== uploaded.document_id) await removeUnreferenced(previous)
  } catch (cause) {
    if (!controller.signal.aborted) problem.value = factsError(cause)
  } finally {
    if (uploadController === controller) uploadController = undefined
    uploading.value = false
  }
}

function submit() {
  if (props.blocked || props.submitting || uploading.value) return
  problem.value = ''
  try {
    const name = recommender.value.trim()
    if (!name) throw new Error('请填写推荐人')
    if (name.length > 60) throw new Error('推荐人最长 60 字符')
    const date = signedDate.value
    if (date) {
      const year = Number(date.slice(0, 4))
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || year < 1900 || year > 2100)
        throw new Error('推荐信日期必须在 1900 至 2100 年之间')
    }
    if (!document.value) throw new Error('请上传推荐信电子文档')
    emit('save', {
      category: 'recommendation',
      fact_key: 'letters',
      title: null,
      value: {
        recommender: name,
        rank: optionalText(rank.value, '职称', 32),
        organization: optionalText(organization.value, '单位', 120),
        signed_date: date || null,
        document: { document_id: document.value.document_id },
      },
    })
  } catch (cause) {
    problem.value = cause instanceof Error ? cause.message : '请检查填写内容'
  }
}

async function cancel() {
  if (props.blocked || props.submitting || uploading.value) return
  const pending = pendingDocumentId.value
  if (pending) await removeUnreferenced(pending)
  released = true
  emit('cancel')
}

function commit() {
  saved = true
}

onUnmounted(() => {
  uploadController?.abort()
  const pending = pendingDocumentId.value
  if (!saved && !released && pending) void removeUnreferenced(pending)
})
</script>

<template>
  <form novalidate @submit.prevent="submit">
    <fieldset class="recommendation-editor" :disabled="blocked || submitting">
      <div class="fact-field">
        <label for="recommendation-recommender">推荐人</label>
        <ElInput
          id="recommendation-recommender"
          v-model="recommender"
          maxlength="60"
          placeholder="例如：张教授"
        />
      </div>
      <div class="fact-field">
        <label for="recommendation-rank">职称（选填）</label>
        <ElInput id="recommendation-rank" v-model="rank" maxlength="32" />
      </div>
      <div class="fact-field">
        <label for="recommendation-organization">单位（选填）</label>
        <ElInput id="recommendation-organization" v-model="organization" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="recommendation-date">推荐信日期（选填）</label>
        <input
          id="recommendation-date"
          v-model="signedDate"
          type="date"
          class="native-input"
          min="1900-01-01"
          max="2100-12-31"
        />
      </div>

      <div class="fact-field document-field">
        <label for="recommendation-file">电子文档</label>
        <input
          id="recommendation-file"
          type="file"
          class="native-input"
          :accept="recommendationDocumentAccept"
          :disabled="uploading"
          @change="selectFile"
        />
        <p class="muted">支持 PDF、DOCX、PNG、JPEG 与 WebP，最大 20 MB。</p>
        <p v-if="uploading" role="status">正在上传电子文档…</p>
        <p v-else-if="document" class="document-current" data-testid="recommendation-document">
          {{ document.filename }}（{{ formatDocumentSize(document.byte_size) }}）
          <a :href="factDocumentUrl(document.document_id)" target="_blank" rel="noopener">查看</a>
          <a :href="factDocumentUrl(document.document_id, true)" target="_blank" rel="noopener"
            >下载</a
          >
        </p>
      </div>

      <p v-if="problem" id="recommendation-problem" class="error-text" role="alert">
        {{ problem }}
      </p>
      <div class="module-actions">
        <ElButton
          native-type="submit"
          type="primary"
          data-testid="recommendation-save"
          :loading="submitting"
          :disabled="uploading"
          >保存</ElButton
        >
        <ElButton data-testid="recommendation-cancel" :disabled="uploading" @click="cancel"
          >取消</ElButton
        >
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
.recommendation-editor {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--space-4) var(--space-5);
  min-inline-size: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.fact-field {
  display: grid;
  align-content: start;
  gap: 6px;
  min-inline-size: 0;
}

.fact-field > label {
  color: var(--page2-ink);
  font-size: var(--text-small);
  font-weight: 500;
}

.document-field,
.error-text,
.module-actions {
  grid-column: 1 / -1;
}

.native-input {
  width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: inherit;
  font-size: var(--text-label);
}

.native-input:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.document-current {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
}

.module-actions {
  margin-top: var(--space-1);
}
</style>
