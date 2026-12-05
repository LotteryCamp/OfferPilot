<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElAlert, ElButton, ElEmpty, ElTag } from 'element-plus'
import MissingFactActions from '../facts/MissingFactActions.vue'
import type { Snapshot } from './contracts'
import { displayDate, groupRequirementsBySavedAt, statusLabel } from './presentation'
import { missingNames, selfCheckLabel, selfCheckTone } from './selfCheck'

const props = defineProps<{
  snapshot: Snapshot
  availableSnapshots: ReadonlySet<string>
  rankingConfirmedAt?: string | null
  rankingVersion?: number
  singleReview?: boolean
}>()
const emit = defineEmits<{
  'open-evidence': [sourceId: string, snapshotId: string, pageLocator?: string]
}>()
const batches = computed(() => groupRequirementsBySavedAt(props.snapshot.requirements))
const selectedKey = ref<string | null>(null)
const selectedBatch = computed(
  () => batches.value.find((batch) => batch.key === selectedKey.value) ?? batches.value[0],
)
const batchKey = computed({
  get: () => selectedBatch.value?.key ?? '',
  set: (key: string) => {
    selectedKey.value = key === batches.value[0]?.key ? null : key
  },
})
const requirements = computed(() =>
  props.singleReview
    ? [...props.snapshot.requirements].sort(
        (a, b) =>
          Number(a.self_check?.conclusion === 'matched') -
          Number(b.self_check?.conclusion === 'matched'),
      )
    : (selectedBatch.value?.requirements ?? []),
)
const page = ref(1)
const totalPages = computed(() => Math.max(1, requirements.value.length))
const visibleRules = computed(() => requirements.value.slice(page.value - 1, page.value))
const isHistory = computed(
  () => selectedBatch.value !== undefined && selectedBatch.value !== batches.value[0],
)
const predatesRanking = computed(() => {
  const savedAt = selectedBatch.value?.savedAt
  return Boolean(
    savedAt &&
    props.rankingConfirmedAt &&
    Date.parse(savedAt) < Date.parse(props.rankingConfirmedAt),
  )
})
watch(
  () => props.snapshot.id,
  () => {
    selectedKey.value = null
  },
)
watch(batches, (items) => {
  if (selectedKey.value && !items.some((batch) => batch.key === selectedKey.value))
    selectedKey.value = null
})
watch(selectedBatch, () => {
  page.value = 1
})
</script>

<template>
  <section class="panel requirements" data-testid="requirements" :data-snapshot-id="snapshot.id">
    <div class="section-heading">
      <h2>资格条件辅助自查</h2>
      <span class="muted">共 {{ requirements.length }} 条</span>
    </div>
    <div v-if="!singleReview && batches.length > 1" class="version-bar">
      <label :for="`requirement-batch-${snapshot.id}`">查看保存记录</label>
      <select
        :id="`requirement-batch-${snapshot.id}`"
        v-model="batchKey"
        data-testid="requirement-batch"
      >
        <option v-for="(batch, index) in batches" :key="batch.key" :value="batch.key">
          {{
            batch.savedAt
              ? index === 0
                ? '最近保存'
                : `历史记录 ${batches.length - index}`
              : '保存时间未提供'
          }}
          · {{ displayDate(batch.savedAt) }} · {{ batch.requirements.length }} 条
        </option>
      </select>
    </div>
    <p
      v-if="!singleReview && selectedBatch?.savedAt"
      class="muted"
      data-testid="requirement-saved-at"
    >
      保存于 {{ displayDate(selectedBatch.savedAt) }} · 本快照累计
      {{ snapshot.requirements.length }} 条记录
    </p>
    <p v-else-if="!singleReview && requirements.length" class="muted">
      当前记录未提供保存时间，请结合来源依据核对。
    </p>
    <ElAlert
      v-if="isHistory"
      type="warning"
      :closable="false"
      title="正在查看历史保存记录，请留意其保存时间。"
    />
    <ElAlert
      v-if="predatesRanking"
      type="warning"
      :closable="false"
      data-testid="requirement-ranking-changed"
    >
      本人排名{{
        rankingVersion ? ` v${rankingVersion}` : ''
      }}的确认时间晚于所选结果的保存时间，请重新自查。
    </ElAlert>
    <ElEmpty v-if="!snapshot.requirements.length" description="已读取，待分析" :image-size="72">
      <p class="muted">此快照尚无关联要求，可先查看原文。</p>
    </ElEmpty>
    <article
      v-for="rule in visibleRules"
      :key="rule.id"
      class="requirement-card"
      data-testid="requirement-card"
      :data-requirement-id="rule.id"
    >
      <div class="section-heading">
        <h3 class="original-clause">{{ rule.label }}</h3>
        <ElTag v-if="rule.self_check" :type="selfCheckTone(rule.self_check.conclusion)">
          {{ selfCheckLabel(rule.self_check.conclusion) }}
        </ElTag>
        <ElTag v-else type="warning">待核对</ElTag>
      </div>
      <div class="tags requirement-tags">
        <ElTag type="info" effect="plain">{{
          statusLabel('obligation', rule.obligation_nature)
        }}</ElTag>
        <ElTag :type="rule.extract_status === 'to_review' ? 'warning' : 'info'" effect="plain">{{
          statusLabel('extraction', rule.extract_status)
        }}</ElTag>
      </div>
      <section
        v-if="rule.self_check"
        class="self-check"
        data-testid="self-check"
        :data-conclusion="rule.self_check.conclusion"
        :aria-label="`${rule.label}的辅助自查结果`"
      >
        <p>{{ rule.self_check.reason }}</p>
        <p v-if="rule.self_check.missing_fields.length" class="muted">
          待补充：{{ missingNames(rule.self_check) }}
        </p>
        <MissingFactActions
          :fields="rule.self_check.missing_fields"
          :label="rule.label"
          :names="rule.self_check.missing_names"
        />
        <p v-if="rule.self_check.computed_deadline_at" class="muted">
          按规则计算的截止时间：{{ displayDate(rule.self_check.computed_deadline_at) }}
        </p>
        <div v-if="rule.self_check.gaps.length" class="self-check-gaps">
          <h4>需要补充或核对的内容</h4>
          <article v-for="(gap, index) in rule.self_check.gaps" :key="index" class="evidence-block">
            <p>{{ gap.description }}</p>
            <p v-if="gap.locator" class="muted">原文位置：{{ gap.locator }}</p>
            <ElButton
              v-if="
                gap.source_id &&
                gap.snapshot_id &&
                availableSnapshots.has(`${gap.source_id}/${gap.snapshot_id}`)
              "
              size="small"
              @click="emit('open-evidence', gap.source_id, gap.snapshot_id)"
              >查看缺口对应快照</ElButton
            >
          </article>
        </div>
      </section>
      <p v-else class="muted">尚无可读取的个人自查结果，请先核对下方来源依据。</p>
      <details class="requirement-evidence">
        <summary>查看要求与原文依据 · {{ rule.evidence.length }} 处</summary>
        <p class="muted">适用范围：{{ rule.scope || '未提供，需核对' }}</p>
        <p v-if="rule.checked_at" class="muted">检查时间：{{ displayDate(rule.checked_at) }}</p>
        <p v-if="!rule.evidence.length" class="error-text">尚未提供出处定位，需补充后核对。</p>
        <div v-for="entry in rule.evidence" :key="entry.id" class="evidence-block">
          <strong>原文位置 · {{ entry.locator }}</strong>
          <blockquote>{{ entry.quote || '未提供引文，请回看原文。' }}</blockquote>
          <ElButton
            v-if="availableSnapshots.has(`${entry.source_id}/${entry.snapshot_id}`)"
            size="small"
            @click="
              emit(
                'open-evidence',
                entry.source_id,
                entry.snapshot_id,
                entry.locator_kind === 'page' ? entry.locator : undefined,
              )
            "
            >{{
              entry.locator_kind === 'page' ? `查看${entry.locator}引文` : '查看该出处快照'
            }}</ElButton
          >
          <p v-else class="muted">本列表未返回该出处快照，请按标识核对。</p>
        </div>
      </details>
    </article>
    <nav v-if="totalPages > 1" class="requirement-pager" aria-label="自查分页">
      <ElButton :disabled="page === 1" @click="page -= 1">上一条</ElButton>
      <span class="muted" aria-live="polite">第 {{ page }} / {{ totalPages }} 条</span>
      <ElButton :disabled="page === totalPages" @click="page += 1">下一条</ElButton>
    </nav>
  </section>
</template>

<style scoped>
.original-clause,
blockquote {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.requirement-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
</style>
