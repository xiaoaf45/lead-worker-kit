"""Antigravity `run_workflow` 版通用多源并行取证与均衡反驳流水线（与 parallel-extract.js 协议同构）。

调用示例（ScriptPath 换成你检出里的实际路径）：
run_workflow(
    ScriptPath="<本套件检出>/workflows/parallel-extract.py",
    Description="多源并行取证与时效硬闸过滤",
    Args={"files": ["docs/a.md", "docs/b.md"], "minYear": 2024, "perFileVerifyCap": 5,
          "model": "flash", "typeName": "research"}
)
"""

def norm_path(p):
    s = str(p or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s

files = [norm_path(f) for f in (args or {}).get("files", []) if str(f).strip()]
min_year = (args or {}).get("minYear", None)
per_file_cap = int((args or {}).get("perFileVerifyCap", 5))
model = (args or {}).get("model", "flash")  # 高扇出的采集与初筛用低成本档位即可
type_name = (args or {}).get("typeName", "research")

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "file": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "text": {"type": "string"},
                    "locator": {"type": "string"},
                    "kind": {"type": "string", "enum": ["fact", "inference", "assumption"]},
                    "hasNumericOrPrice": {"type": "boolean"},
                    "dataPeriodYear": {"type": ["integer", "null"]},
                },
                "required": ["id", "text", "locator", "kind", "hasNumericOrPrice", "dataPeriodYear"],
            },
        },
        "gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["file", "claims", "gaps"],
}

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "refuted": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["refuted", "reason"],
}

phase("并行采集")
raw_slices = await parallel(
    files,
    lambda f: agent(
        f"只读 {f}，按结构化 Schema 抽取主张、精确行号/章节定位、分类（fact/inference/assumption）及数据真实所属年份（未知填 null）；缺口填入 gaps，禁止臆造。",
        schema=EXTRACT_SCHEMA,
        role=f"采集:{f}",
        model=model,
        type_name=type_name,
    ),
)

phase("代码闸门")
returned_files = {norm_path(r["file"]) for r in raw_slices if r}
missing_files = [f for f in files if f not in returned_files]
seen = set()
buckets = {f: [] for f in files}
expired_blocked = []
gaps = []

for r in raw_slices:
    if not r:
        continue
    fn = norm_path(r["file"])
    for g in r.get("gaps", []):
        gaps.append({"file": fn, "gap": g})
    for c in r.get("claims", []):
        key = "".join(c["text"].split())[:96]
        if key in seen:
            continue
        seen.add(key)
        yr = c.get("dataPeriodYear")
        if min_year is not None and c.get("hasNumericOrPrice") and (yr is None or yr < min_year):
            expired_blocked.append({**c, "file": fn})
            continue
        buckets.setdefault(fn, []).append({**c, "file": fn})

to_verify = []
total_eligible = 0
for fn, lst in buckets.items():
    total_eligible += len(lst)
    to_verify.extend(lst[:per_file_cap])

unchecked = total_eligible - len(to_verify)
log(f"有效主张 {total_eligible} 条，时效拦截 {len(expired_blocked)} 条，送审 {len(to_verify)} 条，未检 {unchecked} 条")

phase("反驳初筛")
judged = await parallel(
    to_verify,
    lambda c: agent(
        f"在独立上下文默认试图反驳以下主张：\n主张：{c['text']}\n来源：{c['file']} @ {c['locator']} ({c['kind']})\n若原文无依据或混淆假设与事实，判 refuted=true。",
        schema=VERDICT_SCHEMA,
        role=f"反驳:{c['id']}",
        model=model,
        type_name=type_name,
    ),
)

kept, dropped = [], []
for c, v in zip(to_verify, judged):
    if v and not v["refuted"]:
        kept.append({**c, "verifyNote": v["reason"]})
    else:
        dropped.append({**c, "refuteReason": v["reason"] if v else "no verdict"})

print({
    "keptCount": len(kept),
    "droppedCount": len(dropped),
    "expiredBlockedCount": len(expired_blocked),
    "gapsCount": len(gaps),
    "missingFiles": missing_files,
    "uncheckedCount": unchecked,
    "kept": kept,
    "dropped": dropped,
    "expiredBlocked": expired_blocked,
    "gaps": gaps,
})
