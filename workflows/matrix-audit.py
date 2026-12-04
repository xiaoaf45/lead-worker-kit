"""Antigravity `run_workflow` 版全分母矩阵分片穿透核查模板（与 matrix-audit.js 协议同构）。"""

items = [str(x).strip() for x in (args or {}).get("items", []) if str(x).strip()]
target_files = [str(p).replace("\\", "/") for p in (args or {}).get("targetFiles", [])]
required_aspects = (args or {}).get("requiredAspects", ["正常路径", "异常/边界处理", "验证断言/测试用例"])
batch_size = max(1, int((args or {}).get("batchSize", 10)))
model = (args or {}).get("model", "flash")  # 高扇出核查用低成本档位即可
type_name = (args or {}).get("typeName", "research")

phase("分母切分")
batches = [
    {"batchId": f"B{idx + 1:02d}", "slice": items[i : i + batch_size]}
    for idx, i in enumerate(range(0, len(items), batch_size))
]
log(f"总分母 {len(items)} 项，切分为 {len(batches)} 批")

AUDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "batchId": {"type": "string"},
        "checkedItems": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "itemId": {"type": "string"},
                    "passed": {"type": "boolean"},
                    "missingAspects": {"type": "array", "items": {"type": "string"}},
                    "evidenceLocator": {"type": "string"},
                },
                "required": ["itemId", "passed", "missingAspects", "evidenceLocator"],
            },
        },
    },
    "required": ["batchId", "checkedItems"],
}

phase("并发核查")
results = await parallel(
    batches,
    lambda b: agent(
        f"只读核查 {target_files}，逐项检查批次 {b['batchId']} 条目 {b['slice']} 是否完整覆盖 {required_aspects}；严禁漏项。",
        schema=AUDIT_SCHEMA,
        role=f"核查:{b['batchId']}",
        model=model,
        type_name=type_name,
    ),
)

phase("差集对账")
checked = {}
for br in results:
    if not br:
        continue
    for it in br.get("checkedItems", []):
        checked[str(it["itemId"]).strip()] = it

unaccounted = [i for i in items if i not in checked]
failed = [v for v in checked.values() if not v["passed"]]
passed_count = sum(1 for v in checked.values() if v["passed"])

print({
    "denominator": len(items),
    "passedCount": passed_count,
    "failedCount": len(failed),
    "unaccountedItems": unaccounted,
    "allGreen": len(unaccounted) == 0 and len(failed) == 0,
    "failedItems": failed,
})
