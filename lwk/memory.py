"""项目记忆：一卡一文件。工作区的卡片放 .lwk/memory/，套件自带的通用卡片放套件仓库 memory/cards/。

三类卡：常驻协议（protocol，每次对齐都读，有条数上限）、坑卡（pitfall，带适用阶段与触发词）、
决策（decision，写明定了什么、依据什么、取代了哪张）。

卡片是带一段 front matter 的 Markdown。front matter 每行 `键: 值`，列表用逗号分隔，不用 YAML 的
嵌套：只用标准库就能读写，人也能直接改。正文按类型有小节骨架。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import KIT_ROOT, norm_posix
from .files import write_bytes

KINDS = {"protocol": "常驻协议", "pitfall": "坑卡", "decision": "决策"}
PREFIX = {"protocol": "PRO", "pitfall": "PIT", "decision": "DEC"}
STATUSES = {"active": "生效", "superseded": "已取代", "retired": "已退役"}
PROTOCOL_CAP = 12  # 常驻协议每次对齐都要读完，条数必须有上限

SKELETONS = {
    "protocol": "## 要求\n\n（必须怎么做。）\n\n## 理由\n\n（不这么做会怎样。）\n",
    "pitfall": (
        "## 现象\n\n（出了什么事，怎么发现的。）\n\n## 原因\n\n（为什么会这样。）\n\n"
        "## 做法\n\n（下次怎么做，做到哪一步算落实。）\n"
    ),
    "decision": (
        "## 决定\n\n（定了什么。）\n\n## 依据\n\n（为什么定，谁定的。）\n\n"
        "## 影响\n\n（影响哪些后续工作，取代了什么。）\n"
    ),
}
FIELDS = (
    "id",
    "kind",
    "title",
    "status",
    "stage",
    "keywords",
    "supersedes",
    "superseded_by",
    "source",
    "created",
    "updated",
)
ID_PATTERN = re.compile(r"(PRO|PIT|DEC)-\d{3,}")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


class CardError(ValueError):
    """卡片读不出或写得不对。"""


@dataclass
class Card:
    id: str
    kind: str
    title: str
    status: str = "active"
    stages: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    supersedes: str = ""
    superseded_by: str = ""
    source: str = ""
    created: str = ""
    updated: str = ""
    extra: Dict[str, str] = field(default_factory=dict)  # front matter 里本工具不认识的键，原样保留
    body: str = ""
    path: Optional[Path] = None
    origin: str = "project"  # project：工作区的卡；global：套件自带的通用卡，只读

    @property
    def label(self) -> str:
        return KINDS.get(self.kind, self.kind)

    def matches_stage(self, stage: Optional[str]) -> bool:
        return not stage or not self.stages or stage in self.stages

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "title": self.title,
            "status": self.status,
            "stage": self.stages,
            "keywords": self.keywords,
            "supersedes": self.supersedes,
            "superseded_by": self.superseded_by,
            "source": self.source,
            "created": self.created,
            "updated": self.updated,
            "origin": self.origin,
            "path": norm_posix(self.path) if self.path else "",
            "body": self.body,
        }


@dataclass
class Problem:
    level: str  # fail | warn
    card_id: str
    message: str


# ───────────────────────── 读写一张卡 ─────────────────────────


def split_list(value: str) -> List[str]:
    return [v.strip() for v in re.split(r"[,，]", value) if v.strip()]


def parse_card(text: str, rel: str = "卡片") -> Card:
    text = text.lstrip("\ufeff")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise CardError(f"{rel}：缺少 front matter（首行应为 ---）")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise CardError(f"{rel}：front matter 没有结束标记（---）")
    raw: Dict[str, str] = {}
    for i in range(1, end):
        line = lines[i]
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key):
            raise CardError(f"{rel}：front matter 第 {i + 1} 行不是“键: 值”：{line.strip()}")
        if key in raw:
            raise CardError(f"{rel}：front matter 第 {i + 1} 行的键 {key} 重复")
        raw[key] = value.strip()

    card = Card(id=raw.get("id", ""), kind=raw.get("kind", ""), title=raw.get("title", ""))
    card.status = raw.get("status", "active")
    card.stages = split_list(raw.get("stage", ""))
    card.keywords = split_list(raw.get("keywords", ""))
    card.supersedes = raw.get("supersedes", "")
    card.superseded_by = raw.get("superseded_by", "")
    card.source = raw.get("source", "")
    card.created = raw.get("created", "")
    card.updated = raw.get("updated", "")
    card.extra = {k: v for k, v in raw.items() if k not in FIELDS}
    card.body = "\n".join(lines[end + 1 :]).strip("\n")
    return card


def render_card(card: Card) -> str:
    values: Dict[str, str] = {"id": card.id, "kind": card.kind, "title": card.title, "status": card.status}
    for key, items in (("stage", card.stages), ("keywords", card.keywords)):
        if items:
            values[key] = ", ".join(items)
    for key in ("supersedes", "superseded_by", "source", "created", "updated"):
        if getattr(card, key):
            values[key] = getattr(card, key)
    values.update(card.extra)
    head = "\n".join(f"{k}: {v}" for k, v in values.items())
    return f"---\n{head}\n---\n\n{card.body}\n" if card.body else f"---\n{head}\n---\n"


def read_card(path: Path, origin: str = "project") -> Card:
    card = parse_card(Path(path).read_text(encoding="utf-8-sig"), Path(path).name)
    card.path, card.origin = Path(path), origin
    return card


def write_card(card: Card) -> bool:
    """写回卡片。沿用文件原有的换行风格，人用 CRLF 编辑过的卡不会被整篇改行尾。"""
    newline = "\n"
    try:
        if b"\r\n" in card.path.read_bytes():
            newline = "\r\n"
    except OSError:
        pass
    return write_bytes(card.path, render_card(card).replace("\n", newline).encode("utf-8"))


# ───────────────────────── 读写一组卡 ─────────────────────────


def memory_dir(ws: Path) -> Path:
    return Path(ws) / ".lwk" / "memory"


def global_dir() -> Path:
    return KIT_ROOT / "memory" / "cards"


def _load_from(directory: Path, origin: str, strict: bool, problems: List[str]) -> List[Card]:
    cards: List[Card] = []
    if not directory.is_dir():
        return cards
    for path in sorted(directory.glob("*.md")):
        try:
            cards.append(read_card(path, origin))
        except (CardError, OSError, UnicodeDecodeError) as exc:
            if strict:
                raise CardError(str(exc)) from None
            problems.append(str(exc))
    return cards


def load_cards(
    ws: Path, *, strict: bool = True, origin: Optional[str] = None
) -> Tuple[List[Card], List[str]]:
    """读工作区的卡与套件自带的通用卡。strict 为假时不抛错，读不出的文件以问题清单返回。"""
    problems: List[str] = []
    cards: List[Card] = []
    if origin in (None, "project"):
        cards += _load_from(memory_dir(ws), "project", strict, problems)
    if origin in (None, "global"):
        cards += _load_from(global_dir(), "global", strict, problems)
    return cards, problems


def find(cards: Iterable[Card], card_id: str) -> Optional[Card]:
    return next((c for c in cards if c.id == card_id), None)


def next_id(cards: Iterable[Card], kind: str, directory: Path) -> str:
    """下一个编号。除了已读出的卡，也看目录里的文件名：读不出的卡不能被新卡覆盖。"""
    prefix = PREFIX[kind]
    pattern = re.compile(re.escape(prefix) + r"-(\d{3,})")
    numbers = [int(m.group(1)) for m in (pattern.fullmatch(c.id) for c in cards if c.origin == "project") if m]
    if directory.is_dir():
        numbers += [int(m.group(1)) for m in (pattern.fullmatch(p.stem) for p in directory.glob("*.md")) if m]
    return f"{prefix}-{(max(numbers) if numbers else 0) + 1:03d}"


# ───────────────────────── 增、改、退役 ─────────────────────────


def add_card(
    ws: Path,
    *,
    kind: str,
    title: str,
    stages: Sequence[str] = (),
    keywords: Sequence[str] = (),
    source: str = "",
    supersedes: str = "",
    body: Optional[str] = None,
) -> Card:
    if kind not in KINDS:
        raise CardError(f"未知的卡片类型 {kind!r}，可用：{', '.join(KINDS)}")
    if not title.strip():
        raise CardError("标题不能为空")
    cards, _ = load_cards(ws, strict=False)
    today = date.today().isoformat()
    card_id = next_id(cards, kind, memory_dir(ws))
    card = Card(
        id=card_id,
        kind=kind,
        title=title.strip(),
        stages=list(stages),
        keywords=list(keywords),
        source=source,
        supersedes=supersedes,
        created=today,
        updated=today,
        body=SKELETONS[kind] if body is None else body.strip("\n"),
        path=memory_dir(ws) / f"{card_id}.md",
    )
    old = None
    if supersedes:
        old = find(cards, supersedes)
        if old is None:
            raise CardError(f"要取代的卡片 {supersedes} 不存在")
        if old.origin != "project":
            raise CardError(f"{supersedes} 是套件自带的通用卡片，只读，不能在工作区里取代")
        if old.status == "superseded":
            raise CardError(f"{supersedes} 已经被 {old.superseded_by} 取代；要再取代，请写 {old.superseded_by}")
    write_card(card)
    if old is not None:
        old.status, old.superseded_by, old.updated = "superseded", card.id, today
        write_card(old)
    return card


def update_card(
    card: Card,
    *,
    title: Optional[str] = None,
    stages: Optional[str] = None,
    keywords: Optional[str] = None,
    status: Optional[str] = None,
    source: Optional[str] = None,
    body: Optional[str] = None,
    note: str = "",
) -> List[str]:
    """改一张卡，返回改了哪些项。取代关系由 add 的 supersedes 维护，这里不接受 superseded 状态。"""
    if card.origin != "project":
        raise CardError(f"{card.id} 是套件自带的通用卡片，只读")
    if status is not None:
        if status not in ("active", "retired"):
            raise CardError("这里只能改出生效或退役；取代关系用 lwk memory add --supersedes 维护")
        if card.status == "superseded":
            raise CardError(f"{card.id} 已被 {card.superseded_by} 取代，不能直接改状态；要恢复它，新建一张卡")
    if title is not None and not title.strip():
        raise CardError("标题不能为空")

    changed: List[str] = []
    if title is not None and title.strip() != card.title:
        card.title = title.strip()
        changed.append("标题")
    if stages is not None and split_list(stages) != card.stages:
        card.stages = split_list(stages)
        changed.append("阶段")
    if keywords is not None and split_list(keywords) != card.keywords:
        card.keywords = split_list(keywords)
        changed.append("触发词")
    if status is not None and status != card.status:
        card.status = status
        changed.append("状态")
    if source is not None and source.strip() != card.source:
        card.source = source.strip()
        changed.append("来源")
    if body is not None and body.strip("\n") != card.body:
        card.body = body.strip("\n")
        changed.append("正文")
    if note:
        card.body = card.body.rstrip("\n") + f"\n\n> 退役说明（{date.today().isoformat()}）：{note.strip()}\n"
        card.body = card.body.strip("\n")
        changed.append("退役说明")
    if changed:
        card.updated = date.today().isoformat()
        write_card(card)
    return changed


# ───────────────────────── 核对 ─────────────────────────


def validate(cards: Sequence[Card]) -> List[Problem]:
    """核对工作区的卡片。通用卡片属于套件仓库，由套件自己的测试把关，不在这里核对。"""
    problems: List[Problem] = []
    own = [c for c in cards if c.origin == "project"]
    seen: Dict[str, Card] = {}
    for c in own:
        name = c.id or (c.path.name if c.path else "?")

        def bad(message: str, level: str = "fail") -> None:
            problems.append(Problem(level, name, message))

        if not ID_PATTERN.fullmatch(c.id):
            bad(f"编号 {c.id!r} 不合规（应为 PRO-001、PIT-001、DEC-001 这种形式）")
        elif PREFIX.get(c.kind) != c.id.split("-")[0]:
            bad(f"编号前缀与类型不符：{c.id} 不是{c.label}")
        if c.kind not in KINDS:
            bad(f"未知的卡片类型 {c.kind!r}")
        if c.status not in STATUSES:
            bad(f"未知的状态 {c.status!r}，可用：{', '.join(STATUSES)}")
        if not c.title.strip():
            bad("标题为空")
        if c.path and c.path.stem != c.id:
            bad(f"文件名 {c.path.name} 与编号 {c.id} 不一致")
        if c.id in seen:
            bad(f"编号重复：另见 {norm_posix(seen[c.id].path.name)}")
        seen.setdefault(c.id, c)

    for c in own:
        name = c.id or "?"
        if c.supersedes:
            old = find(own, c.supersedes)
            if old is None:
                problems.append(Problem("fail", name, f"要取代的卡片 {c.supersedes} 不存在"))
            elif old.superseded_by != c.id:
                problems.append(
                    Problem("fail", name, f"取代关系没有对上：{old.id} 记的是被 {old.superseded_by or '（空）'} 取代")
                )
        if c.status == "superseded" and not (c.superseded_by and find(own, c.superseded_by)):
            problems.append(Problem("fail", name, "状态是已取代，但没有记下被谁取代"))
        if c.body.strip() == SKELETONS.get(c.kind, "").strip():
            problems.append(Problem("warn", name, "正文还是模板，没有填写"))
        for key in ("created", "updated"):
            value = getattr(c, key)
            if value and not DATE_PATTERN.fullmatch(value):
                problems.append(Problem("warn", name, f"{key} 不是 YYYY-MM-DD：{value}"))

    n = sum(1 for c in own if c.kind == "protocol" and c.status == "active")
    if n > PROTOCOL_CAP:
        problems.append(
            Problem("warn", "-", f"常驻协议 {n} 条，超过上限 {PROTOCOL_CAP}：每次对齐都要读完，合并或降为坑卡")
        )
    return problems


# ───────────────────────── 召回 ─────────────────────────


def recall(
    ws: Path,
    *,
    stage: Optional[str] = None,
    query: Sequence[str] = (),
    origin: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """召回：先按阶段筛，再按触发词、标题、正文匹配。没有给词时列出阶段内全部生效的卡。

    返回的每一项带 reasons，说明这张卡为什么被召回：Lead 要能判断该不该把它注入派发卡。
    """
    cards, _ = load_cards(ws, strict=False, origin=origin)  # 读不出的卡跳过，由 doctor 报出
    terms = [q.strip().lower() for q in query if q.strip()]
    order = {"protocol": 0, "pitfall": 1, "decision": 2}
    hits: List[Tuple[int, Card, List[str]]] = []
    for c in cards:
        if c.status != "active" or not c.matches_stage(stage):
            continue
        reasons: List[str] = []
        score = 0
        if stage and c.stages:
            reasons.append(f"适用阶段 {stage}")
        if not terms and c.kind == "protocol":
            reasons.append("常驻协议")
        for t in terms:
            if any(t in k.lower() or k.lower() in t for k in c.keywords):
                score += 3
                reasons.append(f"触发词：{t}")
            elif t in c.title.lower():
                score += 2
                reasons.append(f"标题：{t}")
            elif t in c.body.lower():
                score += 1
                reasons.append(f"正文：{t}")
        if terms and score == 0:
            continue
        hits.append((score, c, reasons))
    hits.sort(key=lambda h: (-h[0], order.get(h[1].kind, 9), h[1].origin != "project", h[1].id))
    return [dict(c.to_dict(), score=score, reasons=reasons) for score, c, reasons in hits[:limit]]
