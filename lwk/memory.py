"""项目记忆：一卡一文件。工作区的卡片放 .lwk/memory/，套件自带的通用卡片放套件仓库 memory/cards/。

三类卡：常驻协议（protocol，每次对齐都读，有条数上限）、坑卡（pitfall，带适用阶段与触发词）、
决策（decision，写明定了什么、依据什么、取代了哪张）。

卡片是带一段 front matter 的 Markdown。front matter 每行 `键: 值`，列表用逗号分隔，不用 YAML 的
嵌套：只用标准库就能读写，人也能直接改。正文按类型有小节骨架。

记忆会越积越多，所以除了读写，还要能整理：写之前查重，记下每次召回命中，review 列出该处理的卡，
问题修进工具后卡片退役并注明由谁接管。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import assets_root, norm_posix
from .files import write_text_keep_style

KINDS = {"protocol": "常驻协议", "pitfall": "坑卡", "decision": "决策"}
PREFIX = {"protocol": "PRO", "pitfall": "PIT", "decision": "DEC"}
STATUSES = {"active": "生效", "superseded": "已取代", "retired": "已退役"}
PROTOCOL_CAP = 12  # 常驻协议每次对齐都要读完，条数必须有上限
PITFALL_CAP = 15  # 生效坑卡的软上限：超过只提醒，不阻断；坑卡只收跨任务复发的共性坑

# 整理的阈值
STALE_DAYS = 60  # 坑卡生效了这么多天，且最近这么多天没被召回命中，就该复核
HARDEN_DAYS = 3  # 同一个坑在这么多个不同的日子被召回命中，就该做成硬检查
DUPLICATE_TITLE = 0.6  # 标题相似度（相邻两字的重合度）达到它，视为疑似重复
DUPLICATE_KEYWORDS = 0.5  # 触发词重合度达到它、且共用两个以上，视为疑似重复
SHORT_TITLE = 7  # 归一化后不足这个长度的标题只认完全相同：短标题差一两个字就会撞车，比如“协议 10”与“协议 11”
USAGE_FILE = "_usage.jsonl"  # 召回命中记录，同一天同一张卡只记一次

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
    "taken_over_by",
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
    taken_over_by: str = ""  # 退役时由谁接管了这个坑，比如某条 doctor 检查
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

    def matches_role(self, role: Optional[str]) -> bool:
        """卡片没写 roles 就对全部角色适用；写了则含 * 或含该角色才适用。"""
        roles = [r.lower() for r in split_list(self.extra.get("roles", ""))]
        return not role or not roles or "*" in roles or role.strip().lower() in roles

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
            "taken_over_by": self.taken_over_by,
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
    card.taken_over_by = raw.get("taken_over_by", "")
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
    for key in ("supersedes", "superseded_by", "taken_over_by", "source", "created", "updated"):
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
    return write_text_keep_style(card.path, render_card(card))


# ───────────────────────── 读写一组卡 ─────────────────────────


def memory_dir(ws: Path) -> Path:
    return Path(ws) / ".lwk" / "memory"


def global_dir() -> Path:
    return assets_root() / "memory" / "cards"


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


# ───────────────────────── 查重 ─────────────────────────


def _normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def title_similarity(a: str, b: str) -> float:
    """标题相似度：相邻两个字的重合度（Dice 系数）。对中文友好，不需要分词。

    短标题只认完全相同；一个标题完全包含另一个时算相同，但较短的那个也要够长，
    否则单个字母恰好出现在另一个标题里（比如 x 落在 POSIX 里）就会被判成重复。
    """
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if min(len(na), len(nb)) < SHORT_TITLE:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    ba = {na[i : i + 2] for i in range(len(na) - 1)}
    bb = {nb[i : i + 2] for i in range(len(nb) - 1)}
    return 2 * len(ba & bb) / (len(ba) + len(bb))


def similarity(a: Card, b: Card) -> Dict[str, Any]:
    """两张卡的相似度：标题相似度、触发词重合度、共用的触发词个数。"""
    ka = {k.strip().lower() for k in a.keywords if k.strip()}
    kb = {k.strip().lower() for k in b.keywords if k.strip()}
    shared = len(ka & kb)
    union = len(ka | kb)
    return {
        "title_score": round(title_similarity(a.title, b.title), 2),
        "keyword_score": round(shared / union, 2) if union else 0.0,
        "shared_keywords": shared,
    }


def is_duplicate(sim: Dict[str, Any]) -> bool:
    return sim["title_score"] >= DUPLICATE_TITLE or (
        sim["shared_keywords"] >= 2 and sim["keyword_score"] >= DUPLICATE_KEYWORDS
    )


def find_duplicates(
    cards: Sequence[Card], kind: str, title: str, keywords: Sequence[str] = (), *, exclude: Sequence[str] = ()
) -> List[Dict[str, Any]]:
    """一张还没写的卡与哪些生效中的同类型卡疑似重复。已退役、已取代的卡是历史，不参与比较。"""
    probe = Card(id="", kind=kind, title=title, keywords=list(keywords))
    found: List[Dict[str, Any]] = []
    for c in cards:
        if c.status != "active" or c.kind != kind or c.id in exclude:
            continue
        sim = similarity(probe, c)
        if is_duplicate(sim):
            found.append(dict(sim, id=c.id, title=c.title, origin=c.origin))
    return found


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
    force: bool = False,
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
    suspects = find_duplicates(cards, kind, title, keywords, exclude=(supersedes,))
    if suspects and not force:
        # 写之前先查重：重复的卡会让同一个问题出现好几种说法，召回时一起冒出来。
        why = "；".join(
            f"{s['id']}「{s['title']}」（标题相似 {s['title_score']:.2f}）"
            if s["title_score"] >= DUPLICATE_TITLE
            else f"{s['id']}「{s['title']}」（共用触发词 {s['shared_keywords']} 个）"
            for s in suspects
        )
        raise CardError(
            f"疑似与已有的卡重复：{why}。"
            "要补充那张卡就用 lwk memory edit；要取代它就用 --supersedes；确认是新卡加 --force"
        )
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
    taken_over_by: str = "",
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
    if taken_over_by and (status or card.status) != "retired":
        raise CardError("只有退役的卡才能写接管说明：配合 lwk memory retire 使用")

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
    if taken_over_by and taken_over_by.strip() != card.taken_over_by:
        # 问题修进了工具，卡片退役，但“为什么有这条检查”要留在这张卡里。
        card.taken_over_by = taken_over_by.strip()
        card.body = (card.body.rstrip("\n") + f"\n\n## 接管\n\n由 {card.taken_over_by} 接管（{date.today().isoformat()}）。").strip("\n")
        changed.append("接管说明")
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
    pit_n = sum(1 for c in own if c.kind == "pitfall" and c.status == "active")
    if pit_n > PITFALL_CAP:
        problems.append(
            Problem(
                "warn",
                "-",
                f"生效坑卡 {pit_n} 条，超过建议上限 {PITFALL_CAP}：运行 lwk memory review 合并、退役或转硬检查"
                "（单次代码细节 Bug 勿直接升格为长期坑卡）",
            )
        )
    return problems


# ───────────────────────── 召回 ─────────────────────────


def _whole_in(text: str, word: str) -> bool:
    """word 是否作为整词出现在 text 里（两侧不再是字母、数字或下划线）。"""
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", text) is not None


def _inside_ok(part: str, whole: str) -> bool:
    """part 是 whole 的一部分时算不算命中。纯 ASCII 的短词（不足 3 个字符）不算，长的要按整词对上。"""
    if part.isascii():
        return len(part) >= 3 and _whole_in(whole, part)
    return len(part) >= 2


def keyword_matches(term: str, keyword: str) -> bool:
    """查询词与触发词是否算命中。

    互相包含算命中，比如“子模”对得上“子模块”，中文没有词边界，靠包含才查得到。但纯 ASCII 的词
    要收严：不足 3 个字符的（如 id、go）只在完全相等时算，否则 id 会命中 width，go 会命中 good；
    够长的也要作为整词出现在对方里才算。
    """
    k = keyword.strip().lower()
    if not k or not term:
        return False
    if term == k:
        return True
    if term in k:
        return _inside_ok(term, k)
    if k in term:
        return _inside_ok(k, term)
    return False


def recall(
    ws: Path,
    *,
    stage: Optional[str] = None,
    query: Sequence[str] = (),
    origin: Optional[str] = None,
    limit: int = 20,
    record: bool = True,
    include_protocols: bool = True,
    role: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """召回：先按阶段与角色筛，再按触发词、标题、正文匹配。没有给词时列出阶段内全部生效的卡。

    返回的每一项带 reasons，说明这张卡为什么被召回：Lead 要能判断该不该把它注入派发卡。
    不带关键词时，筛进来的卡都有理由：常驻协议、适用阶段，其余是「未给关键词：按阶段与角色筛选后生效」。

    带关键词时，生效中的常驻协议（protocol）必被带上并排在最前：它们是每次对齐都要读的规矩，
    不因为没命中关键词被过滤，也不因为条数上限被挤掉。只因“必读”带上的协议不算关键词命中。
    include_protocols 为假时不带。limit 只管命中关键词的卡。

    带关键词的召回会把命中记进 .lwk/memory/_usage.jsonl，供 review 判断哪些卡长期没用上、
    哪些用得多该做成硬检查。不带关键词的罗列不算命中。record 为假时不记。
    """
    cards, _ = load_cards(ws, strict=False, origin=origin)  # 读不出的卡跳过，由 doctor 报出
    terms = [q.strip().lower() for q in query if q.strip()]
    order = {"protocol": 0, "pitfall": 1, "decision": 2}

    def rank(card: Card) -> Tuple[int, bool, str]:
        return (order.get(card.kind, 9), card.origin != "project", card.id)

    protocols: List[Tuple[int, Card, List[str]]] = []
    hits: List[Tuple[int, Card, List[str]]] = []
    for c in cards:
        if c.status != "active" or not c.matches_stage(stage) or not c.matches_role(role):
            continue
        reasons: List[str] = []
        score = 0
        if stage and c.stages:
            reasons.append(f"适用阶段 {stage}")
        if not terms and c.kind == "protocol":
            reasons.append("常驻协议")
        for t in terms:
            if any(keyword_matches(t, k) for k in c.keywords):
                score += 3
                reasons.append(f"触发词：{t}")
            elif t in c.title.lower():
                score += 2
                reasons.append(f"标题：{t}")
            elif t in c.body.lower():
                score += 1
                reasons.append(f"正文：{t}")
        mandatory = bool(terms) and c.kind == "protocol" and include_protocols
        if terms and score == 0 and not mandatory:
            continue
        if mandatory:
            reasons.append("常驻协议（必读）")
        if not terms and not reasons:
            # 不带关键词时列的是筛选后的全部生效卡，没命中过什么，也要说清它为什么在。
            reasons.append("未给关键词：按阶段与角色筛选后生效")
        (protocols if mandatory else hits).append((score, c, reasons))

    protocols.sort(key=lambda h: (-h[0], *rank(h[1])))
    hits.sort(key=lambda h: (-h[0], *rank(h[1])))
    must_rows = [dict(c.to_dict(), score=score, reasons=reasons) for score, c, reasons in protocols]
    hit_rows = [dict(c.to_dict(), score=score, reasons=reasons) for score, c, reasons in hits[:limit]]
    if terms and record:
        record_hits(ws, [r for r in (*must_rows, *hit_rows) if r["score"] > 0], stage, terms)
    return must_rows + hit_rows


# ───────────────────────── 命中记录与整理 ─────────────────────────


def dispatch_memory(cards):
    """常驻协议不截断，经验卡保留标题及首句索引。"""
    for card in cards:
        yield f"### {card['id']} {card['title']}"
        body = card["body"]
        if card["kind"] == "protocol":
            yield body
        else:
            summary = next((s.strip() for s in body.splitlines() if s.strip() and not s.startswith("#")), "")
            yield summary[:70] + ("…" if len(summary) > 70 else "")


def usage_path(ws: Path) -> Path:
    return memory_dir(ws) / USAGE_FILE


def load_usage(ws: Path) -> Dict[str, Dict[str, Any]]:
    """各张卡的召回命中：{编号: {"days": 命中过多少天, "first": 首次, "last": 最近}}。

    按天去重，不按行累加：命中记录会被并发追加或 git 合并出同一天的重复行，按行数算会虚增天数，
    把只用过一天的坑卡凑成“该转硬检查”。
    """
    days: Dict[str, Set[str]] = {}
    path = usage_path(ws)
    if not path.is_file():
        return {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue  # 命中记录是辅助信息，坏一行不该挡住召回与整理
        if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or not isinstance(rec.get("date"), str):
            continue
        if rec["id"] and rec["date"]:
            days.setdefault(rec["id"], set()).add(rec["date"])
    return {card_id: {"days": len(seen), "first": min(seen), "last": max(seen)} for card_id, seen in days.items()}


def record_hits(ws: Path, rows: Sequence[Dict[str, Any]], stage: Optional[str], query: Sequence[str]) -> int:
    """记下一次带关键词的召回落在了哪些卡上，返回新记了几条。同一天同一张卡只记一次。

    按天记而不按次记：天数才说明“多少个不同的日子用上了它”，文件也不会因为反复召回而疯长。
    """
    if not rows:
        return 0
    today = date.today().isoformat()
    recorded = set()
    path = usage_path(ws)
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("date") != today or not isinstance(rec.get("id"), str):
                continue
            recorded.add(rec["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for row in rows:
            if row["id"] in recorded:
                continue
            recorded.add(row["id"])
            n += 1
            f.write(
                json.dumps({"date": today, "id": row["id"], "stage": stage or "", "query": list(query)}, ensure_ascii=False)
                + "\n"
            )
    return n


def review(ws: Path, *, today: Optional[date] = None) -> Dict[str, Any]:
    """整理清单：把该处理的卡列出来，供阶段停靠时逐项处理。只是报告，不改任何卡。

    - stale：坑卡生效了 STALE_DAYS 天以上，且最近这么多天没有被召回命中。仍适用就补触发词，不适用就退役。
    - harden：坑卡在 HARDEN_DAYS 个以上的日子被命中。做成 doctor 或收件检查，上线后退役并注明由谁接管。
    - duplicates：疑似重复的卡对。合并，或用 --supersedes 取代。
    - unscoped：没填阶段的坑卡。每个阶段都会被召回；确实跨阶段就不用动。
    常驻协议每次对齐都要读，决策靠取代关系和事项结束来收敛，都不拿“命中”衡量。
    """
    today = today or date.today()

    def days_since(day: str) -> Optional[int]:
        try:
            return (today - date.fromisoformat(day)).days
        except ValueError:
            return None

    cards, broken = load_cards(ws, strict=False)
    usage = load_usage(ws)
    own_all = [c for c in cards if c.origin == "project"]
    active = [c for c in cards if c.status == "active"]

    stale: List[Dict[str, Any]] = []
    harden: List[Dict[str, Any]] = []
    unscoped: List[Dict[str, Any]] = []
    for c in own_all:
        if c.status != "active" or c.kind != "pitfall":
            continue
        use = usage.get(c.id)
        age = days_since(c.updated or c.created)
        idle = days_since(use["last"]) if use else None
        if age is not None and age >= STALE_DAYS and (idle is None or idle >= STALE_DAYS):
            stale.append(dict(c.to_dict(), age_days=age, last_hit=use["last"] if use else "", hit_days=use["days"] if use else 0))
        if use and use["days"] >= HARDEN_DAYS:
            harden.append(dict(c.to_dict(), hit_days=use["days"], last_hit=use["last"]))
        if not c.stages:
            unscoped.append(c.to_dict())

    duplicates: List[Dict[str, Any]] = []
    for i, a in enumerate(active):
        for b in active[i + 1 :]:
            if a.kind != b.kind:
                continue
            sim = similarity(a, b)
            if is_duplicate(sim):
                duplicates.append(dict(sim, a=a.id, a_title=a.title, b=b.id, b_title=b.title))

    global_cards = [c for c in active if c.origin == "global"]
    return {
        "today": today.isoformat(),
        "counts": {
            "active": sum(1 for c in own_all if c.status == "active"),
            "protocol": sum(1 for c in own_all if c.status == "active" and c.kind == "protocol"),
            "pitfall": sum(1 for c in own_all if c.status == "active" and c.kind == "pitfall"),
            "decision": sum(1 for c in own_all if c.status == "active" and c.kind == "decision"),
            "superseded": sum(1 for c in own_all if c.status == "superseded"),
            "retired": sum(1 for c in own_all if c.status == "retired"),
            "global": len(global_cards),
        },
        "stale": stale,
        "harden": harden,
        "duplicates": duplicates,
        "unscoped": unscoped,
        "global_unused": [c.id for c in global_cards if c.id not in usage],
        "problems": [f"{p.card_id} {p.message}" for p in validate(own_all)] + broken,
    }
