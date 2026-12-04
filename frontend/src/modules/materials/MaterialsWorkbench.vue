<script setup lang="ts">
import { onMounted, ref } from 'vue'
import type { Matter } from '../matters/types'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { createMaterial, listMaterials } from './api'
import type { Material } from './contracts'
import { describeMaterialFailure } from './errors'
import { readSources } from '../sources/api'
import MaterialDetail from './MaterialDetail.vue'

const props = defineProps<{ matterId: string; matter: Readonly<Matter> }>()
const emit = defineEmits<{ changed: [] }>()

const materials = ref<Material[]>([])
const loading = ref(true)
const error = ref('')
const selectedMaterialId = ref('')

const createOpen = ref(false)
const materialType = ref('')
const requirementId = ref('')
const requirements = ref<Array<{ id: string; label: string; obligation_nature: string }>>([])
const requirementsLoading = ref(false)
const requirementsError = ref('')
const createSubmitting = ref(false)
const feedback = ref<{ kind: 'success' | 'error'; message: string } | null>(null)

let requirementsSeq = 0

const versionStatusLabels = { draft: '草稿', final: '已定稿', frozen: '已冻结' } as const
const obligationLabels: Record<string, string> = {
  required: '必交',
  advised: '建议',
  optional: '可选',
  to_verify: '待核',
}

async function loadRequirements() {
  requirementsLoading.value = true
  requirementsError.value = ''
  const seq = ++requirementsSeq
  try {
    const sources = await readSources(props.matterId, new AbortController().signal)
    if (seq !== requirementsSeq) return
    const seen = new Map<string, { id: string; label: string; obligation_nature: string }>()
    for (const source of sources) {
      for (const snapshot of source.snapshots) {
        if (!snapshot.is_current) continue
        for (const rule of snapshot.requirements) {
          if (rule.extract_status === 'rejected') continue
          if (!seen.has(rule.id)) {
            seen.set(rule.id, {
              id: rule.id,
              label: rule.label,
              obligation_nature: rule.obligation_nature,
            })
          }
        }
      }
    }
    requirements.value = Array.from(seen.values())
  } catch (cause) {
    if (seq !== requirementsSeq) return
    requirements.value = []
    requirementsError.value = describeMaterialFailure(cause)
  } finally {
    if (seq === requirementsSeq) requirementsLoading.value = false
  }
}

function toggleCreate() {
  createOpen.value = !createOpen.value
  if (createOpen.value) void loadRequirements()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    materials.value = await listMaterials(props.matterId, new AbortController().signal)
  } catch (cause) {
    error.value = describeMaterialFailure(cause)
  } finally {
    loading.value = false
  }
}

function clearFeedback() {
  feedback.value = null
}

async function submitCreate() {
  const type = materialType.value.trim()
  if (!type) {
    feedback.value = { kind: 'error', message: '请填写材料类型。' }
    return
  }
  createSubmitting.value = true
  feedback.value = null
  try {
    const created = await createMaterial(
      props.matterId,
      { material_type: type, requirement_id: requirementId.value || undefined },
      new AbortController().signal,
    )
    materialType.value = ''
    requirementId.value = ''
    createOpen.value = false
    await load()
    selectedMaterialId.value = created.material_id
    emit('changed')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    createSubmitting.value = false
  }
}

function backToList() {
  selectedMaterialId.value = ''
  void load()
}

function onMaterialChanged() {
  void load()
  emit('changed')
}

onMounted(load)
</script>

<template>
  <div class="materials-workbench">
    <template v-if="selectedMaterialId">
      <MaterialDetail
        :matter-id="matterId"
        :material-id="selectedMaterialId"
        @back="backToList"
        @changed="onMaterialChanged"
      />
    </template>

    <template v-else>
      <div class="workbench-heading">
        <div>
          <h2>材料写作台</h2>
          <p class="muted">撰写并导出本事项的申请材料，如个人陈述、推荐信等。</p>
        </div>
        <el-button type="primary" @click="toggleCreate">新建材料</el-button>
      </div>

      <p v-if="feedback" class="workbench-feedback" :class="feedback.kind" role="status">
        {{ feedback.message }}
      </p>

      <section v-if="createOpen" class="card create-panel" aria-label="新建材料">
        <h3>新建材料</h3>
        <el-input
          v-model="materialType"
          placeholder="材料类型，如：个人陈述"
          maxlength="48"
          @input="clearFeedback"
        />
        <el-select
          v-if="requirements.length"
          v-model="requirementId"
          placeholder="关联要求（可选）"
          clearable
          :loading="requirementsLoading"
          :disabled="createSubmitting"
        >
          <el-option
            v-for="rule in requirements"
            :key="rule.id"
            :label="`${rule.label} · ${obligationLabels[rule.obligation_nature] ?? rule.obligation_nature}`"
            :value="rule.id"
          />
        </el-select>
        <p v-else-if="requirementsError" class="create-error" role="status">
          无法读取本事项的要求。
          <el-button link type="primary" @click="loadRequirements">重试</el-button>
        </p>
        <div class="create-actions">
          <el-button type="primary" :loading="createSubmitting" @click="submitCreate"
            >创建</el-button
          >
          <el-button @click="createOpen = false">取消</el-button>
        </div>
      </section>

      <StatePanel v-if="loading" kind="loading" title="正在读取材料" />
      <StatePanel
        v-else-if="error"
        kind="error"
        title="无法读取材料"
        :description="error"
        retry
        @retry="load"
      />
      <StatePanel
        v-else-if="!materials.length"
        kind="empty"
        title="暂无材料"
        description="还没有为此事项创建材料。点击「新建材料」开始撰写。"
      />
      <ul v-else class="material-list" aria-label="材料列表">
        <li v-for="material in materials" :key="material.material_id" class="material-card">
          <button
            type="button"
            class="material-card-main"
            @click="selectedMaterialId = material.material_id"
          >
            <div>
              <strong>{{ material.material_type }}</strong>
              <p v-if="material.requirement" class="muted">{{ material.requirement.label }}</p>
            </div>
            <div class="material-meta">
              <span v-if="material.current_version" class="meta-chip">
                v{{ material.current_version.version_no }} ·
                {{ versionStatusLabels[material.current_version.status] }}
              </span>
              <span v-else class="meta-chip">尚未起草</span>
              <span v-if="material.latest_final_version" class="meta-chip">
                已定稿 v{{ material.latest_final_version.version_no }}
              </span>
            </div>
          </button>
        </li>
      </ul>
    </template>
  </div>
</template>

<style scoped>
.materials-workbench {
  display: grid;
  gap: var(--space-4);
}

.workbench-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
}

.workbench-heading h2 {
  margin: 0;
}

.workbench-heading p {
  margin: var(--space-1) 0 0;
}

.workbench-feedback {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-control);
  font-size: var(--text-label);
}

.workbench-feedback.success {
  background: var(--success-bg);
  color: var(--success-ink);
}

.workbench-feedback.error {
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.create-panel {
  display: grid;
  gap: var(--space-3);
}

.create-actions {
  display: flex;
  gap: var(--space-2);
}

.material-list {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.material-card {
  min-width: 0;
}

.material-card-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  width: 100%;
  padding: var(--space-4);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
  color: var(--page2-ink);
  cursor: pointer;
  font: inherit;
  text-align: start;
}

.material-card-main:hover {
  border-color: var(--page2-brand);
}

.material-card-main p {
  margin: var(--space-1) 0 0;
}

.material-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.meta-chip {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-size: var(--text-small);
}
</style>
