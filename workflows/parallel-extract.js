export const meta = {
  name: 'lwk-parallel-extract',
  description: '通用多源并行提取 → 代码级POSIX归一/去重/时效硬拦 → 按源均衡抽样反驳初筛',
  whenToUse: '需要对 >=3 份原始文档、代码模块或调研报告并行抽取结构化事实与缺口，并做零Token代码去重与反驳初筛时使用。',
  phases: [
    { title: '并行采集', detail: '每份源材料独立上下文抽取主张、定位、数据年份与缺口' },
    { title: '代码闸门', detail: 'POSIX路径归一、同源去重、时效下限硬拦截、分源均衡配额抽样' },
    { title: '反驳初筛', detail: '独立上下文默认试图反驳抽样条目，保留经受质疑的候选集' },
  ],
}

const normPath = (p) => String(p ?? '').trim().replace(/\\/g, '/').replace(/^\.\//, '')

const FILES = (args?.files ?? []).map(normPath).filter(Boolean)
const MIN_YEAR = args?.minYear ?? null // 例如传 2024 即可开启时效硬拦截，传 null 则不限年份
const PER_FILE_CAP = args?.perFileVerifyCap ?? 5
const MODEL = args?.model ?? 'flash' // 高扇出的采集与初筛用低成本档位即可
const AGENT_TYPE = args?.typeName ?? args?.agentType ?? 'research'
const POOL_NAME = args?.pool ?? 'lwk-extract-pool'

if (!FILES.length) {
  return { error: 'args.files 不能为空数组', kept: [], dropped: [], expiredBlocked: [], gaps: [] }
}

const EXTRACT_SCHEMA = {
  type: 'object',
  properties: {
    file: { type: 'string' },
    claims: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          text: { type: 'string' },
          locator: { type: 'string' },
          kind: { type: 'string', enum: ['fact', 'inference', 'assumption'] },
          hasNumericOrPrice: { type: 'boolean' },
          dataPeriodYear: { type: ['integer', 'null'] },
        },
        required: ['id', 'text', 'locator', 'kind', 'hasNumericOrPrice', 'dataPeriodYear'],
      },
    },
    gaps: { type: 'array', items: { type: 'string' } },
  },
  required: ['file', 'claims', 'gaps'],
}

const VERDICT_SCHEMA = {
  type: 'object',
  properties: {
    refuted: { type: 'boolean' },
    reason: { type: 'string' },
    evidence: { type: 'string' },
  },
  required: ['refuted', 'reason'],
}

phase('并行采集')
const rawSlices = await parallel(
  FILES.map((f) => () =>
    agent(
      `只读文件 ${f}。按结构化要求抽取可溯源主张：填写原件路径 "${f}"、精确章节或行号 locator、` +
        `性质分类（fact / inference / assumption）、是否含数值或价格 hasNumericOrPrice、` +
        `以及数据真实统计/报告/报价所属年份 dataPeriodYear（非转载日期，原文未注明填 null）。` +
        `原文缺失、口径矛盾或未说明之处一律写入 gaps，严禁臆测补齐。`,
      { label: `采集:${f}`, agentType: AGENT_TYPE, model: MODEL, pool: POOL_NAME, schema: EXTRACT_SCHEMA, phase: '并行采集' }
    )
  )
)

phase('代码闸门')
const validSlices = rawSlices.filter(Boolean)
const returnedFileSet = new Set(validSlices.map((r) => normPath(r.file)))
const missingFiles = FILES.filter((f) => !returnedFileSet.has(f))
if (missingFiles.length) {
  log(`警告：未返回结果的分片 (${missingFiles.length})：${missingFiles.join(', ')}`)
}

const seenKey = new Set()
const bucketsByFile = new Map(FILES.map((f) => [f, []]))
const expiredBlocked = []
const gaps = []

for (const slice of validSlices) {
  const fNorm = normPath(slice.file)
  for (const g of slice.gaps ?? []) {
    gaps.push({ file: fNorm, gap: g })
  }
  for (const c of slice.claims ?? []) {
    const dedupKey = c.text.replace(/\s+/g, '').slice(0, 96)
    if (seenKey.has(dedupKey)) continue
    seenKey.add(dedupKey)

    if (MIN_YEAR !== null && c.hasNumericOrPrice) {
      if (c.dataPeriodYear === null || c.dataPeriodYear < MIN_YEAR) {
        expiredBlocked.push({ ...c, file: fNorm, blockReason: `数据所属期 (${c.dataPeriodYear}) 早于下限 ${MIN_YEAR} 或未注明` })
        continue
      }
    }
    if (!bucketsByFile.has(fNorm)) bucketsByFile.set(fNorm, [])
    bucketsByFile.get(fNorm).push({ ...c, file: fNorm })
  }
}

// 按源文件分桶均衡配额抽样（消除展平后 slice(0, N) 首文件垄断缺陷）
const toVerify = []
let totalEligible = 0
for (const [, list] of bucketsByFile.entries()) {
  totalEligible += list.length
  toVerify.push(...list.slice(0, PER_FILE_CAP))
}
const uncheckedCount = totalEligible - toVerify.length
log(`有效主张 ${totalEligible} 条，时效硬拦截 ${expiredBlocked.length} 条，进入反驳抽检 ${toVerify.length} 条，未抽检余量 ${uncheckedCount} 条`)

if (!toVerify.length) {
  return { kept: [], dropped: [], expiredBlocked, gaps, missingFiles, uncheckedCount }
}

phase('反驳初筛')
const verdicts = await parallel(
  toVerify.map((c) => () =>
    agent(
      `你在独立上下文中执行对抗式核查，默认试图反驳以下主张：\n` +
        `主张：${c.text}\n原件定位：${c.file} @ ${c.locator}（标注类型：${c.kind}）\n` +
        `核对原文：若指定位置无支撑、忽略限定条件、或把假设写成了既成事实，判 refuted=true；不确定亦判 refuted=true 并说明原因。`,
      { label: `反驳:${c.id}`, agentType: 'adversarial-fact-checker', model: MODEL, pool: POOL_NAME, schema: VERDICT_SCHEMA, phase: '反驳初筛' }
    ).then((v) => ({ claim: c, verdict: v }))
  )
)

const validVerdicts = verdicts.filter((x) => x && x.verdict)
return {
  kept: validVerdicts.filter((x) => !x.verdict.refuted).map((x) => ({ ...x.claim, verifyNote: x.verdict.reason })),
  dropped: validVerdicts.filter((x) => x.verdict.refuted).map((x) => ({ ...x.claim, refuteReason: x.verdict.reason })),
  expiredBlocked,
  gaps,
  missingFiles,
  uncheckedCount,
}
