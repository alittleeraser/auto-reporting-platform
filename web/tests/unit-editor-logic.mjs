/* 纯逻辑回归测试：不依赖浏览器/接口，直接运行 `node web/tests/unit-editor-logic.mjs`。 */
import assert from 'node:assert/strict'

import { buildPreviewKey, isPreviewFresh, isPreviewStale, normalizePreviewParameters, pickResultRegionId, stableSerialize } from '../src/composables/previewState.ts'
import { calendarEndForMode, calendarEndMode, isYearMonth } from '../src/composables/contextCalendar.ts'
import { LEDGER_BOOK, buildBalExpression, buildPlExpression, livePreviewExpressions, previewNeedsRawFallback, rawValueOrEmpty } from '../src/composables/guidedPickerLogic.ts'
import { cellExpressions, expressionRefs, expressionUsesVariable, mapCellExpressions, rewriteVariableReferences } from '../src/components/template-editor/expressionOps.ts'
import { colName, columnIndex, offsetCopiedFormula, remapFormulaRefs, shiftFormulaForInsert } from '../src/components/template-editor/gridReferences.ts'

let passed = 0
function test(name, fn) { fn(); passed += 1; console.log(`ok ${passed} - ${name}`) }

test('预览 key：参数排序稳定、0 保留、期间/参数/spec 变化都会失效', () => {
  assert.deepEqual(normalizePreviewParameters({ b: 0, a: null, c: undefined }), { a: '', b: '0', c: '' })
  assert.equal(stableSerialize({ b: 1, a: [{ z: 1, y: 2 }] }), stableSerialize({ a: [{ y: 2, z: 1 }], b: 1 }))
  const base = buildPreviewKey({ period: '2026-11', parameters: { invoice_no: 'A', zero: 0 }, specFingerprint: '{"rows":1}', extra: { revision: 3 } })
  assert.equal(base, buildPreviewKey({ period: '2026-11', parameters: { zero: 0, invoice_no: 'A' }, specFingerprint: '{"rows":1}', extra: { revision: 3 } }))
  assert.notEqual(base, buildPreviewKey({ period: '2026-12', parameters: { invoice_no: 'A', zero: 0 }, specFingerprint: '{"rows":1}', extra: { revision: 3 } }))
  assert.notEqual(base, buildPreviewKey({ period: '2026-11', parameters: { invoice_no: 'B', zero: 0 }, specFingerprint: '{"rows":1}', extra: { revision: 3 } }))
  assert.notEqual(base, buildPreviewKey({ period: '2026-11', parameters: { invoice_no: 'A', zero: '' }, specFingerprint: '{"rows":1}', extra: { revision: 3 } }))
  assert.notEqual(base, buildPreviewKey({ period: '2026-11', parameters: { invoice_no: 'A', zero: 0 }, specFingerprint: '{"rows":2}', extra: { revision: 3 } }))
  assert.notEqual(base, buildPreviewKey({ period: '2026-11', parameters: { invoice_no: 'A', zero: 0 }, specFingerprint: '{"rows":1}', extra: { revision: 4 } }))
  assert.equal(isPreviewFresh(base, base), true)
  assert.equal(isPreviewFresh(null, base), false)
  assert.equal(isPreviewStale(true, base, base), false)
  assert.equal(isPreviewStale(true, base, buildPreviewKey({ period: '2026-12', parameters: { invoice_no: 'A', zero: 0 }, specFingerprint: '{"rows":1}', extra: { revision: 3 } })), true)
  assert.equal(isPreviewStale(false, null, base), false)
})

test('预览结果重复区选择：优先期望区，否则回退第一区', () => {
  const regions = { rows: {}, summary: {} }
  assert.equal(pickResultRegionId(regions, 'summary'), 'summary')
  assert.equal(pickResultRegionId(regions, 'missing'), 'rows')
  assert.equal(pickResultRegionId(regions, null), 'rows')
  assert.equal(pickResultRegionId(null, 'summary'), '')
})

test('日历结束月份 UI 模式与真实 YYYY-MM 值分离', () => {
  assert.equal(isYearMonth('2026-11'), true)
  assert.equal(isYearMonth('2026-13'), false)
  assert.equal(isYearMonth('throughPeriod'), false)
  assert.equal(calendarEndMode('throughPeriod'), 'throughPeriod')
  assert.equal(calendarEndMode('2026-11'), 'fixed')
  assert.equal(calendarEndMode(''), 'throughPeriod')
  assert.equal(calendarEndForMode('throughPeriod', '2026-11', '2026-11'), 'throughPeriod')
  assert.equal(calendarEndForMode('fixed', '2026-02', '2026-11'), '2026-02')
  assert.equal(calendarEndForMode('fixed', 'throughPeriod', '2026-11'), '2026-11')
  assert.equal(calendarEndForMode('fixed', '', 'bad'), '')
})

test('0 值不会被向导当成空值', () => {
  assert.equal(rawValueOrEmpty(0), 0)
  assert.equal(rawValueOrEmpty('0'), '0')
  assert.equal(rawValueOrEmpty(null), '')
  assert.equal(rawValueOrEmpty(undefined), '')
  assert.equal(rawValueOrEmpty(false), false)
})

test('BAL 固定 M；PL 使用新规范（无账套参数、可选 currency）', () => {
  assert.equal(LEDGER_BOOK, 'M')
  assert.equal(buildBalExpression('1122', 'END_NET'), 'BAL("M", "1122", "END_NET")')
  assert.equal(buildBalExpression('1122', 'END_NET', '俄罗斯卢布'), 'BAL("M", "1122", "END_NET", currency="俄罗斯卢布")')
  assert.equal(buildBalExpression('1122', 'YTD_DEBIT', { start: '2026-01', end: '2026-11', exact: true, currency: '美元', aux: { '部门': '01', '客商': 'C001' } }), 'BAL("M", "1122", "YTD_DEBIT", start="2026-01", end="2026-11", exact=True, currency="美元", aux={"部门": "01", "客商": "C001"})')
  assert.equal(buildBalExpression('1122', 'END_NET', { month: 3 }), 'BAL("M", "1122", "END_NET", month=3)')
  assert.equal(buildPlExpression('主营业务收入', '本期'), 'PL("主营业务收入", "本期")')
  assert.equal(buildPlExpression('主营业务收入', '本年累计', '美元'), 'PL("主营业务收入", "本年累计", currency="美元")')
  assert.ok(!buildPlExpression('主营业务收入', '本期').includes('"M"'))
})

test('写前预览优先完整公式，局部依赖才允许标注回退', () => {
  assert.deepEqual(livePreviewExpressions('raw', 'final').map((item) => [item.expression, item.scope]), [['final', 'final'], ['raw', 'raw']])
  assert.deepEqual(livePreviewExpressions('same', 'same').map((item) => item.scope), ['final'])
  assert.equal(previewNeedsRawFallback('{{local_a}} + 1'), true)
  assert.equal(previewNeedsRawFallback('{{pub_a}} + 1'), false)
  assert.equal(previewNeedsRawFallback('A1 * 2'), true)
  assert.equal(previewNeedsRawFallback('$B$2 + 1'), true)
  assert.equal(previewNeedsRawFallback('BAL("M", "1002", "END_NET") + {{data_x}}'), false)
  assert.equal(previewNeedsRawFallback('IF(x = "Q1", 1, 0)'), false)
  assert.equal(previewNeedsRawFallback('IF(1 > 0, ROUND(123.4, 2), 0)'), false)
})

test('动态文字数值段进入统一表达式遍历，普通文字与静态格不参与', () => {
  const cell = { kind: 'textTemplate', parts: [
    { type: 'text', text: 'A1 只是普通文字 {{local_text}}' },
    { type: 'value', expression: 'A1 + {{local_a}}', format: 'number2' },
    { type: 'text', text: '说明' },
    { type: 'value', expression: '{{pub_b}} * 2', format: 'percent' },
  ] }
  assert.deepEqual(cellExpressions(cell), ['A1 + {{local_a}}', '{{pub_b}} * 2'])
  assert.deepEqual(expressionRefs(cellExpressions(cell).join(' + ')), ['local_a', 'pub_b'])
  assert.equal(mapCellExpressions(cell, (expression) => shiftFormulaForInsert(expression, 'row', 0, 1)), true)
  assert.equal(cell.parts[0].text, 'A1 只是普通文字 {{local_text}}')
  assert.equal(cell.parts[1].expression, 'A2 + {{local_a}}')
  assert.equal(cell.parts[3].expression, '{{pub_b}} * 2')
  assert.equal(mapCellExpressions(cell, (expression) => expression.includes('A2') ? null : expression + '!') , false)
  assert.equal(cell.parts[1].expression, 'A2 + {{local_a}}', '映射失败时不得留下半改写状态')
  assert.equal(cell.parts[3].expression, '{{pub_b}} * 2!')
})

test('变量引用检查/改写覆盖动态文字数值段，且不误伤相似编码', () => {
  const cell = { kind: 'textTemplate', parts: [{ type: 'value', expression: '{{local_a}} + local_a + local_ab' }, { type: 'text', text: 'local_a 普通文字' }] }
  assert.equal(expressionUsesVariable(cell.parts[0].expression, 'local_a'), true)
  assert.equal(expressionUsesVariable('local_ab + local_a2', 'local_a'), false)
  assert.equal(expressionUsesVariable('{{ local_a }}', 'local_a'), true)
  assert.equal(mapCellExpressions(cell, (expression) => rewriteVariableReferences(expression, 'local_a', 'pub_a')), true)
  assert.equal(cell.parts[0].expression, '{{pub_a}} + pub_a + local_ab')
  assert.equal(cell.parts[1].text, 'local_a 普通文字')
})

test('插入/删除行列与复制粘贴平移动态文字里的 A1 引用', () => {
  const cell = { kind: 'textTemplate', parts: [{ type: 'text', text: '本期' }, { type: 'value', expression: 'A1 + $B$2 + {{local_x}} + "A1 文本"' }] }
  assert.equal(mapCellExpressions(cell, (expression) => shiftFormulaForInsert(expression, 'row', 0, 1)), true)
  assert.equal(cell.parts[1].expression, 'A2 + B3 + {{local_x}} + "A1 文本"')
  const removed = { kind: 'textTemplate', parts: [{ type: 'value', expression: 'A1 + A3' }] }
  assert.equal(remapFormulaRefs('A1 + A3', 'row', 1, 1, -1), 'A1 + A2')
  assert.equal(remapFormulaRefs('A1 + A2', 'row', 1, 1, -1), null)
  assert.equal(mapCellExpressions(removed, (expression) => remapFormulaRefs(expression, 'row', 1, 1, -1)), true)
  assert.equal(removed.parts[0].expression, 'A1 + A2')
  const pasted = { kind: 'textTemplate', parts: [{ type: 'value', expression: 'A1 + {{local_x}}' }] }
  assert.equal(mapCellExpressions(pasted, (expression) => offsetCopiedFormula(expression, 1, 1)), true)
  assert.equal(pasted.parts[0].expression, 'B2 + {{local_x}}')
})

test('列名/列号支持超过 26 列，粘贴平移保持原行为', () => {
  assert.equal(colName(0), 'A')
  assert.equal(colName(25), 'Z')
  assert.equal(colName(26), 'AA')
  assert.equal(colName(31), 'AF')
  assert.equal(columnIndex('AA'), 26)
  assert.equal(offsetCopiedFormula('A1 + $B$2', 1, 0), 'A2 + B3')
  assert.equal(offsetCopiedFormula('"A1" + A2', 1, 0), '"A1" + A3')
})

console.log(`\n${passed} 个纯逻辑测试全部通过。`)
