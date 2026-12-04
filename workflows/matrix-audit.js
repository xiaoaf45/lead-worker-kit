export const meta = {
  name: 'lwk-matrix-audit',
  description: '通用全分母矩阵分片穿透核查（适用于代码模块清单、API契约表或需求规格条款全覆盖审计）',
  whenToUse: '需要对数十至上百个条目（函数/接口/需求ID）逐项核对下游实现、状态机或测试用例覆盖，确保 0 漏检、不静默少跑时使用。',
  phases: [
    { title: '分母切分', detail: '纯代码将待核全量 ID 按固定批大小切分，锁死总分母' },
    { title: '并发核查', detail: '通过命名并发池限流，逐批核对必填维度与证据定位' },
    { title: '差集对账', detail: '纯代码比对输入总分母与实核集合，输出漏检项与未通过项汇总' },
  ],
}

const ITEMS = (args?.items ?? []).map((x) => String(x).trim()).filter(Boolean)
const TARGET_DOCS = (args?.targetFiles ?? []).map((p) => String(p).replace(/\\/g, '/'))
const REQUIRED_ASPECTS = args?.requiredAspects ?? ['正常路径', '异常/边界处理', '验证断言/测试用例']
const BATCH_SIZE = Math.max(1, args?.batchSize ?? 10)
const POOL_NAME = args?.pool ?? 'lwk-audit-pool'
const MODEL = args?.model ?? 'flash' // 高扇出核查用低成本档位即可
const AGENT_TYPE = args?.typeName ?? 'research'

if (!ITEMS.length) {
  return { error: 'args.items 不能为空，必须提供明确的全分母条目列表' }
}

phase('分母切分')
const batches = []
for (let i = 0; i < ITEMS.length; i += BATCH_SIZE) {
  batches.push({
    batchId: `B${String(Math.floor(i / BATCH_SIZE) + 1).padStart(2, '0')}`,
    slice: ITEMS.slice(i, i + BATCH_SIZE),
  })
}
log(`总分母 ${ITEMS.length} 项，切分为 ${batches.length} 批（每批 <= ${BATCH_SIZE} 项）`)

const AUDIT_SCHEMA = {
  type: 'object',
  properties: {
    batchId: { type: 'string' },
    checkedItems: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          itemId: { type: 'string' },
          passed: { type: 'boolean' },
          missingAspects: { type: 'array', items: { type: 'string' } },
          evidenceLocator: { type: 'string' },
        },
        required: ['itemId', 'passed', 'missingAspects', 'evidenceLocator'],
      },
    },
  },
  required: ['batchId', 'checkedItems'],
}

phase('并发核查')
const batchResults = await parallel(
  batches.map((b) => () =>
    agent(
      `请只读核查目标文件 [${TARGET_DOCS.join(', ')}]，对批次 ${b.batchId} 中的每一项逐条穿透核对：\n` +
        `待核条目：${b.slice.join(', ')}\n` +
        `每项必须同时具备以下要素才可判 passed=true：[${REQUIRED_ASPECTS.join('、')}]。\n` +
        `严禁漏掉本批任何一项；缺任一要素则 passed=false 并填入 missingAspects。`,
      { label: `核查:${b.batchId}`, agentType: AGENT_TYPE, model: MODEL, pool: POOL_NAME, schema: AUDIT_SCHEMA, phase: '并发核查' }
    )
  )
)

phase('差集对账')
const checkedMap = new Map()
for (const br of batchResults.filter(Boolean)) {
  for (const item of br.checkedItems ?? []) {
    checkedMap.set(String(item.itemId).trim(), item)
  }
}

const unaccountedItems = ITEMS.filter((id) => !checkedMap.has(id))
const failedItems = [...checkedMap.values()].filter((x) => !x.passed)
const passedCount = [...checkedMap.values()].filter((x) => x.passed).length

log(`总分母 ${ITEMS.length}｜通过 ${passedCount}｜未通过 ${failedItems.length}｜漏检差集 ${unaccountedItems.length}`)

return {
  denominator: ITEMS.length,
  passedCount,
  failedCount: failedItems.length,
  unaccountedItems,
  allGreen: unaccountedItems.length === 0 && failedItems.length === 0,
  failedItems,
}
