<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RefreshRight } from '@element-plus/icons-vue'
import { cellAt, type SelectionRect, type SheetSlot } from './model'
import { colName } from './gridReferences'

const props = defineProps<{
  spec: any
  mode: 'design' | 'preview'
  selection: SelectionRect
  busy: string
  previewResult: any
  inputItems: Record<string, any>
  variableName: (code: string) => string
}>()

const emit = defineEmits<{
  (event: 'cell-mouse-down', slot: SheetSlot, original: MouseEvent): void
  (event: 'cell-enter', slot: SheetSlot): void
  (event: 'cell-dblclick', slot: SheetSlot): void
  (event: 'commit-static', r: number, c: number, value: string): void
}>()

const editingKey = ref<string | null>(null)
const inlineValue = ref('')
const wrapRef = ref<HTMLElement | null>(null)
const stickyTop = ref(0)
let stickyFrame = 0
let stickyObserver: ResizeObserver | null = null

// 页面纵向滚动时，上方工具区会固定并覆盖表格滚动区顶部。
// 将列标吸附位置下移到工具区底边，保证 A/B/C… 列标在任意纵向滚动位置可见。
function updateStickyTop() {
  const wrap = wrapRef.value
  if (!wrap) return
  const tools = wrap.closest('.sheet-panel')?.querySelector('.sheet-sticky-tools') as HTMLElement | null
  if (!tools) { stickyTop.value = 0; return }
  const wrapRect = wrap.getBoundingClientRect()
  const toolsRect = tools.getBoundingClientRect()
  const overlap = Math.max(0, toolsRect.bottom - wrapRect.top)
  stickyTop.value = Math.round(Math.min(overlap, Math.max(0, wrap.clientHeight - 27)) * 100) / 100
}
function scheduleStickyTop() {
  if (stickyFrame) return
  stickyFrame = window.requestAnimationFrame(() => { stickyFrame = 0; updateStickyTop() })
}
onMounted(() => {
  nextTick(updateStickyTop)
  window.addEventListener('scroll', scheduleStickyTop, { passive: true })
  window.addEventListener('resize', scheduleStickyTop)
  if (typeof ResizeObserver !== 'undefined' && wrapRef.value) {
    stickyObserver = new ResizeObserver(scheduleStickyTop)
    stickyObserver.observe(wrapRef.value)
    const tools = wrapRef.value.closest('.sheet-panel')?.querySelector('.sheet-sticky-tools')
    if (tools) stickyObserver.observe(tools)
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('scroll', scheduleStickyTop)
  window.removeEventListener('resize', scheduleStickyTop)
  if (stickyFrame) window.cancelAnimationFrame(stickyFrame)
  stickyObserver?.disconnect(); stickyObserver = null
})

const mergedByTop = computed(() => {
  const map = new Map<string, any>()
  for (const merge of props.spec.merges || []) map.set(`${merge.r1}:${merge.c1}`, merge)
  return map
})
const hiddenCells = computed(() => {
  const set = new Set<string>()
  for (const merge of props.spec.merges || []) {
    for (let r = merge.r1; r <= merge.r2; r += 1) {
      for (let c = merge.c1; c <= merge.c2; c += 1) {
        if (r !== merge.r1 || c !== merge.c1) set.add(`${r}:${c}`)
      }
    }
  }
  return set
})
const visibleRows = computed<SheetSlot[][]>(() => {
  const rows: SheetSlot[][] = []
  for (let r = 0; r < (props.spec.rows || 0); r += 1) {
    const slots: SheetSlot[] = []
    let c = 0
    while (c < (props.spec.cols || 0)) {
      if (hiddenCells.value.has(`${r}:${c}`)) {
        c += 1
        continue
      }
      const merge = mergedByTop.value.get(`${r}:${c}`)
      if (merge) {
        slots.push({ r, c, rowSpan: merge.r2 - merge.r1 + 1, colSpan: merge.c2 - merge.c1 + 1, key: `${r}:${c}` })
        c = merge.c2 + 1
      } else {
        slots.push({ r, c, rowSpan: 1, colSpan: 1, key: `${r}:${c}` })
        c += 1
      }
    }
    rows.push(slots)
  }
  return rows
})
const totalWidth = computed(
  () => (props.spec.colWidths || []).reduce((sum: number, width: number) => sum + Number(width), 0),
)

function textFormatLabel(fmt: string): string {
  return ({ number2: '小数（两位）', percent: '百分比（两位）', integer: '整数', text: '文字 / 条件' } as Record<string, string>)[fmt] || '小数（两位）'
}

function formulaDisplay(cell: any): string {
  const raw = String(cell.formula || '').trim()
  const pure = /^(?:\{\{\s*)?((?:local|pub|data|proc)_[a-z0-9_]+)(?:\s*\}\})?$/.exec(raw)
  if (pure) return `{{${props.variableName(pure[1])}}}`
  return raw || '请输入公式'
}

function isSelected(slot: SheetSlot): boolean {
  return (
    slot.r <= props.selection.r2 &&
    slot.r + slot.rowSpan - 1 >= props.selection.r1 &&
    slot.c <= props.selection.c2 &&
    slot.c + slot.colSpan - 1 >= props.selection.c1
  )
}

function cellStyle(cell: any): Record<string, any> {
  const style = cell.style || {}
  const bound = cell.kind === 'bound'
  const formula = cell.kind === 'formula'
  const input = cell.kind === 'input'
  const textTpl = cell.kind === 'textTemplate'
  const isDesign = props.mode === 'design'
  const lineCss: Record<string, string> = {
    none: 'none', thin: '1px solid', medium: '2px solid', thick: '3px solid', dashed: '1px dashed', dotted: '1px dotted', double: '3px double',
  }
  const borders: Record<string, string> = {}
  const borderColor = style.borderColor || '#7c93ab'
  for (const side of ['Top', 'Right', 'Bottom', 'Left']) {
    const sideStyle = style.borders?.[side.toLowerCase()]
    if (sideStyle) borders[`border${side}`] = sideStyle === 'none' ? 'none' : `${lineCss[sideStyle] || lineCss.thin} ${borderColor}`
  }
  return {
    fontWeight: style.bold ? 700 : undefined,
    fontStyle: style.italic ? 'italic' : undefined,
    textDecoration: style.underline ? 'underline' : undefined,
    textAlign: style.align || (bound || input ? 'right' : 'left'),
    verticalAlign: style.valign || 'middle',
    fontSize: `${style.fontSize || 12.5}px`,
    color: style.color || (bound ? (isDesign ? '#1a62d6' : '#164f9b') : formula ? (isDesign ? '#8e5b0b' : '#7d520d') : input ? '#8a4220' : textTpl ? (isDesign ? '#55409c' : '#2d435f') : '#2d435f'),
    backgroundColor: style.bg || (bound && isDesign ? '#eef6ff' : formula && isDesign ? '#fff8ec' : input ? '#fbe1d3' : textTpl && isDesign ? '#f2efff' : undefined),
    ...borders,
  }
}

async function beginInlineEdit(slot: SheetSlot) {
  if (props.mode !== 'design') return
  const cell = cellAt(props.spec, slot.r, slot.c)
  if (cell.kind !== 'static') return
  editingKey.value = slot.key
  inlineValue.value = cell.value || ''
  await nextTick()
  const input = document.querySelector('.inline-cell-editor') as HTMLInputElement | null
  input?.focus()
  input?.select()
}

function commitInlineEdit() {
  if (!editingKey.value) return
  const [r, c] = editingKey.value.split(':').map(Number)
  const value = inlineValue.value
  editingKey.value = null
  emit('commit-static', r, c, value)
}

function cancelInlineEdit() {
  editingKey.value = null
}

function onCellMouseDown(slot: SheetSlot, event: MouseEvent) {
  // 在切换选区之前先提交正在编辑的固定文本，避免丢失输入。
  if (editingKey.value && editingKey.value !== slot.key) commitInlineEdit()
  emit('cell-mouse-down', slot, event)
}

watch(
  () => props.selection,
  (next) => {
    const nextKey = `${next.r1}:${next.c1}`
    if (editingKey.value && editingKey.value !== nextKey) editingKey.value = null
  },
  { deep: true },
)
watch(() => props.mode, cancelInlineEdit)
watch(() => props.spec, cancelInlineEdit)

defineExpose({ beginInlineEdit })
</script>

<template>
  <div ref="wrapRef" class="sheet-wrap" :class="{ 'is-preview': mode === 'preview' }" :style="{ '--sheet-sticky-top': `${stickyTop}px` }" tabindex="0">
    <div v-if="busy === 'preview' || busy === 'run'" class="sheet-computing">
      <el-icon class="is-loading" :size="22"><RefreshRight /></el-icon>
      <span>{{ busy === 'run' ? '正在生成正式结果…' : '正在解析变量依赖并现场计算…' }}</span>
    </div>
    <table class="sheet-table" :style="{ width: `${totalWidth + 42}px` }">
      <colgroup>
        <col style="width: 42px" />
        <col v-for="(width, index) in spec.colWidths" :key="index" :style="{ width: `${width}px` }" />
      </colgroup>
      <thead>
        <tr>
          <th class="sheet-corner"></th>
          <th v-for="(_, c) in spec.cols" :key="c" class="col-head">{{ colName(c) }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(slots, r) in visibleRows" :key="r">
          <th class="row-head">{{ r + 1 }}</th>
          <td
            v-for="slot in slots"
            :key="slot.key"
            :rowspan="slot.rowSpan"
            :colspan="slot.colSpan"
            :data-cell="slot.key"
            :data-kind="cellAt(spec, slot.r, slot.c).kind"
            class="sheet-cell"
            :class="{
              selected: isSelected(slot),
              'is-bound': cellAt(spec, slot.r, slot.c).kind === 'bound',
              'is-formula': cellAt(spec, slot.r, slot.c).kind === 'formula',
              'is-input': cellAt(spec, slot.r, slot.c).kind === 'input',
              'is-text-template': cellAt(spec, slot.r, slot.c).kind === 'textTemplate',
              'has-custom-bg': !!cellAt(spec, slot.r, slot.c).style?.bg,
              'is-design': mode === 'design',
              'is-preview': mode === 'preview',
              'is-lead': cellAt(spec, slot.r, slot.c).kind === 'bound' || cellAt(spec, slot.r, slot.c).kind === 'formula' || cellAt(spec, slot.r, slot.c).value,
            }"
            :style="cellStyle(cellAt(spec, slot.r, slot.c))"
            :title="cellAt(spec, slot.r, slot.c).kind === 'bound' ? `={{${cellAt(spec, slot.r, slot.c).variable}}}` : cellAt(spec, slot.r, slot.c).kind === 'formula' ? `=${cellAt(spec, slot.r, slot.c).formula}` : undefined"
            @mousedown="onCellMouseDown(slot, $event)"
            @mouseenter="emit('cell-enter', slot)"
            @dblclick="emit('cell-dblclick', slot)"
          >
            <input
              v-if="editingKey === slot.key"
              v-model="inlineValue"
              class="inline-cell-editor"
              aria-label="编辑固定单元格"
              @mousedown.stop
              @blur="commitInlineEdit"
              @keydown.enter.prevent.stop="commitInlineEdit"
              @keydown.esc.prevent.stop="cancelInlineEdit"
              @keydown.tab.prevent.stop="commitInlineEdit"
            />
            <template v-else-if="cellAt(spec, slot.r, slot.c).kind === 'bound'">
              <template v-if="mode === 'design'">
                <span class="cell-binding" :class="{ unset: !cellAt(spec, slot.r, slot.c).variable }"><i>ƒ</i><span>{{ variableName(cellAt(spec, slot.r, slot.c).variable) }}</span></span>
              </template>
              <template v-else>
                <span class="computed-value" :class="{ missing: (previewResult?.values?.[slot.key]?.text || '—') === '—' }">{{ previewResult?.values?.[slot.key]?.text ?? '—' }}</span>
              </template>
            </template>
            <template v-else-if="cellAt(spec, slot.r, slot.c).kind === 'formula'">
              <template v-if="mode === 'design'">
                <span class="cell-formula"><i>=</i><span>{{ formulaDisplay(cellAt(spec, slot.r, slot.c)) }}</span></span>
              </template>
              <template v-else>
                <span class="computed-value formula-value" :class="{ missing: (previewResult?.values?.[slot.key]?.text || '—') === '—' }">{{ previewResult?.values?.[slot.key]?.text ?? '—' }}</span>
              </template>
            </template>
            <template v-else-if="cellAt(spec, slot.r, slot.c).kind === 'input'">
              <template v-if="mode === 'design'">
                <span class="cell-input-value" :class="{ empty: !inputItems[slot.key]?.value }">{{ inputItems[slot.key]?.text || inputItems[slot.key]?.value || '待手填' }}</span>
              </template>
              <template v-else>
                <span class="computed-value input-value" :class="{ missing: (previewResult?.values?.[slot.key]?.text || '—') === '—' }">{{ previewResult?.values?.[slot.key]?.text ?? '—' }}</span>
              </template>
            </template>
            <template v-else-if="cellAt(spec, slot.r, slot.c).kind === 'textTemplate'">
              <template v-if="mode === 'design'">
                <span class="cell-text-template">
                  <template v-for="(part, partIndex) in cellAt(spec, slot.r, slot.c).parts || []" :key="partIndex">
                    <span v-if="part.type === 'text'" class="tt-literal">{{ part.text }}</span>
                    <span v-else class="tt-design-chip"><i>◈</i>{{ textFormatLabel(part.format) }}</span>
                  </template>
                </span>
              </template>
              <template v-else>
                <span class="computed-value text-template-value" :class="{ missing: (previewResult?.values?.[slot.key]?.text || '—') === '—' }">{{ previewResult?.values?.[slot.key]?.text ?? '—' }}</span>
              </template>
            </template>
            <span v-else class="fixed-value">{{ cellAt(spec, slot.r, slot.c).value }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.sheet-wrap { position: relative; max-height: 670px; overflow: auto; background: #fff; outline: none; }
.sheet-wrap.is-preview { max-height: none; overflow-x: auto; }
.sheet-computing { position: absolute; z-index: 8; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: #4272b1; font-size: 11.5px; background: rgba(250, 253, 255, 0.84); backdrop-filter: blur(2px); }
.sheet-table { border-collapse: separate; border-spacing: 0; table-layout: fixed; background: #fff; }
.sheet-table th { background: #f1f5fa; color: #7d91a8; font-family: var(--font-number); font-size: 10px; font-weight: 600; border-right: 1px solid #d9e3ee; border-bottom: 1px solid #d4dfeb; }
.sheet-table .sheet-corner { position: sticky; top: var(--sheet-sticky-top, 0px); left: 0; z-index: 6; width: 42px; height: 27px; background: #e9f0f7; }
.sheet-table .col-head { position: sticky; top: var(--sheet-sticky-top, 0px); z-index: 4; height: 27px; min-width: 0; user-select: none; }
.sheet-table .row-head { position: sticky; left: 0; z-index: 3; width: 42px; height: 35px; font-weight: 500; text-align: center; background: #f1f5fa; user-select: none; }
.sheet-cell { position: relative; height: 35px; padding: 4px 8px; overflow: hidden; color: #2d435f; font-size: 12.5px; line-height: 1.45; white-space: nowrap; user-select: none; border-right: 1px solid #dce5ef; border-bottom: 1px solid #dce5ef; background: #fff; }
.sheet-cell.is-design { cursor: cell; }
.sheet-cell.is-design:hover { box-shadow: inset 0 0 0 1px #93b9f4; }
.sheet-cell.selected { z-index: 1; box-shadow: inset 0 0 0 2px #2b7cf3 !important; }
.sheet-cell.selected::after { position: absolute; right: -1px; bottom: -1px; width: 5px; height: 5px; background: #2b7cf3; border: 1px solid #fff; content: ""; }
.sheet-cell.is-bound.is-design { background-image: linear-gradient(135deg, rgba(61, 137, 244, 0.09) 0 7px, transparent 7px); }
.sheet-cell.is-formula.is-design { background-image: linear-gradient(135deg, rgba(214, 148, 34, 0.12) 0 7px, transparent 7px); }
.sheet-cell.is-input.is-design { background-image: linear-gradient(135deg, rgba(191, 101, 57, 0.10) 0 7px, transparent 7px); }
.sheet-cell.is-text-template.is-design { background-image: linear-gradient(135deg, rgba(94, 75, 163, 0.10) 0 7px, transparent 7px); }
.sheet-cell.has-custom-bg { background-image: none !important; }
.fixed-value { display: block; width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: pre-wrap; }
.cell-binding { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; color: #1b62d6; font-size: 11px; font-weight: 620; vertical-align: middle; }
.cell-binding i { display: inline-flex; align-items: center; justify-content: center; width: 15px; height: 15px; color: #246bd9; font-family: Georgia, serif; font-size: 10px; font-style: normal; background: #dcecff; border-radius: 4px; flex-shrink: 0; }
.cell-binding span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cell-binding.unset { color: #b47a18; }
.cell-binding.unset i { color: #b47a18; background: #fff0d4; }
.cell-formula { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; color: #91600f; font-family: "Cascadia Code", "Consolas", monospace; font-size: 10.5px; font-weight: 600; vertical-align: middle; }
.cell-formula i { display: inline-flex; align-items: center; justify-content: center; width: 15px; height: 15px; color: #98620e; font-family: Georgia, serif; font-size: 11px; font-style: normal; background: #ffe9bf; border-radius: 4px; flex-shrink: 0; }
.cell-formula span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cell-input-value { display: block; width: 100%; overflow: hidden; text-align: right; text-overflow: ellipsis; white-space: nowrap; font-family: var(--font-number); font-variant-numeric: tabular-nums; }
.cell-input-value.empty { color: #b78a74; font-family: inherit; font-size: 10px; font-style: italic; font-weight: 500; }
.cell-text-template { display: inline-block; width: 100%; color: #51427e; font-size: 11px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.tt-literal { white-space: pre-wrap; }
.tt-design-chip { display: inline-flex; align-items: center; gap: 2px; margin: 0 2px; padding: 1px 6px; color: #58449e; font-size: 9px; font-weight: 650; line-height: 1.55; background: #e8dfff; border: 1px solid #d0c1f2; border-radius: 4px; vertical-align: middle; white-space: nowrap; }
.tt-design-chip i { font-style: normal; font-size: 8px; }
.computed-value.text-template-value { font-family: inherit; font-weight: 500; line-height: 1.8; white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere; }
.computed-value.text-template-value.missing { color: #99a7b8; }
.computed-value { display: block; width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--font-number); font-variant-numeric: tabular-nums; }
.computed-value.formula-value { font-weight: 650; }
.computed-value.missing { color: #99a7b8; }
.is-preview .sheet-cell.is-bound { box-shadow: inset 2px 0 0 rgba(65, 139, 242, 0.44); }
.inline-cell-editor { position: absolute; inset: 1px; width: calc(100% - 2px); height: calc(100% - 2px); padding: 2px 6px; color: #223d5f; font: inherit; font-weight: 500; background: #fff; border: 2px solid #2d80f4; border-radius: 2px; outline: none; }
</style>
