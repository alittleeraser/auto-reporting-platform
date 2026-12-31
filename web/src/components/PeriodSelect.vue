<script setup lang="ts">
import { computed, ref } from 'vue'
import { periodText } from '../format'

const props = withDefaults(defineProps<{
  modelValue: string
  periods: string[]
  disabled?: boolean
  width?: string
  placeholder?: string
}>(), { disabled: false, width: '140px', placeholder: '选择期间' })
const emit = defineEmits<{ 'update:modelValue': [value: string]; change: [value: string] }>()

const RECENT_LIMIT = 12
const showAll = ref(false)
const keyword = ref('')
const sortedPeriods = computed(() => Array.from(new Set((props.periods || []).filter(Boolean))).sort((a, b) => String(b).localeCompare(String(a))))
// 常驻下拉只展示最近 12 期；当前选中项即使在更早期间也会保留在列表中。
const recentPeriods = computed(() => {
  const items = sortedPeriods.value.slice(0, RECENT_LIMIT)
  if (props.modelValue && !items.includes(props.modelValue)) items.push(props.modelValue)
  return items
})
const filteredPeriods = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return sortedPeriods.value
  return sortedPeriods.value.filter((p) => `${p} ${periodText(p)}`.toLowerCase().includes(q))
})
function onChange(value: string) {
  emit('update:modelValue', value)
  emit('change', value)
}
function openAll() {
  if (props.disabled) return
  keyword.value = ''
  showAll.value = true
}
function choose(value: string) {
  onChange(value)
  showAll.value = false
}
</script>

<template>
  <span class="period-picker">
    <el-select :model-value="modelValue" :style="{ width }" size="small" :disabled="disabled" filterable :placeholder="placeholder" @update:model-value="onChange">
      <el-option v-for="p in recentPeriods" :key="p" :label="periodText(p)" :value="p" />
    </el-select>
    <button v-if="sortedPeriods.length > RECENT_LIMIT" type="button" class="period-all-open" :disabled="disabled" title="查看全部期间，可按年月筛选" @click="openAll">全部 {{ sortedPeriods.length }} 期</button>
    <el-dialog v-model="showAll" title="全部报告期间" width="540px" append-to-body>
      <div class="period-all-head">
        <span>共 {{ sortedPeriods.length }} 个可选期间，按时间从新到旧排列。</span>
        <el-input v-model="keyword" clearable size="small" placeholder="输入年份或月份筛选，例如 2026-12" style="width: 240px" />
      </div>
      <div v-if="filteredPeriods.length" class="period-all-grid">
        <button v-for="p in filteredPeriods" :key="p" type="button" class="period-all-item" :class="{ active: p === modelValue }" @click="choose(p)">
          <strong>{{ periodText(p) }}</strong><code>{{ p }}</code>
        </button>
      </div>
      <div v-else class="period-all-empty">没有匹配的期间。</div>
      <template #footer><el-button @click="showAll = false">关闭</el-button></template>
    </el-dialog>
  </span>
</template>

<style scoped>
.period-picker { display: inline-flex; align-items: center; gap: 6px; }
.period-all-open { height: 28px; padding: 0 8px; color: #2465bb; font-size: 11px; font-weight: 550; white-space: nowrap; background: #f1f7ff; border: 1px solid #c7dcf4; border-radius: 6px; cursor: pointer; }
.period-all-open:hover:not(:disabled) { background: #e4f1ff; border-color: #8bb8ef; }
.period-all-open:disabled { opacity: .55; cursor: default; }
.period-all-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; color: #667e97; font-size: 12px; }
.period-all-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; max-height: 360px; margin-top: 14px; padding: 2px; overflow-y: auto; }
.period-all-item { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 9px 10px; color: #36587d; background: #f8fbff; border: 1px solid #dbe8f4; border-radius: 7px; cursor: pointer; text-align: left; }
.period-all-item:hover { border-color: #84b5ed; background: #eff7ff; }
.period-all-item.active { color: #165fc9; background: #e9f4ff; border-color: #71adec; box-shadow: 0 0 0 2px rgba(44, 123, 240, .08); }
.period-all-item strong { font-size: 12px; }
.period-all-item code { color: #7e97b2; font-size: 10px; }
.period-all-empty { padding: 34px 10px; color: #8298b0; font-size: 12px; text-align: center; }
</style>
