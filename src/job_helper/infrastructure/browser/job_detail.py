from __future__ import annotations

import re
from collections.abc import Callable
from html.parser import HTMLParser

from job_helper.application.ports import OfferDetail
from job_helper.domain.text_matching import contains_term

DESCRIPTION_BOX_TESTID = "expandable-text-box"
COMPANY_KEY_PREFIX = "JobDetails_AboutTheCompany_"
HIRING_TEAM_HEADINGS = ("Meet the hiring team", "Conoce al equipo de contratación")
VERIFIED_LABELS = ("Verified", "verificada")
STAFFING_LABELS = ("Staffing and Recruiting", "agencia de selección", "consultora")
REPOST_LABELS = ("Reposted", "republicada")
_EMPLOYEES = re.compile(
    r"(\d[\d.,]*)\s*(?:(\+)|-\s*(\d[\d.,]*))?\s*(?:employees|empleados)\b",
    re.IGNORECASE,
)
_FOUNDED = re.compile(r"\b(?:founded|fundada en)\s+(\d{4})\b", re.IGNORECASE)

_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_SKIPPED_TAGS = frozenset({"script", "style"})
_INLINE_TAGS = frozenset(
    {"a", "b", "strong", "i", "em", "u", "small", "mark", "sup", "sub", "code", "span"}
)


class _Node:
    def __init__(
        self,
        tag: str,
        hidden: bool,
        parent: _Node | None,
        attributes: dict[str, str | None] | None = None,
    ) -> None:
        self.attributes = attributes or {}
        self.tag = tag
        self.hidden = hidden
        self.parent = parent
        self.children: list[_Node | str] = []

    def visible_text(self) -> str:
        if self.hidden:
            return ""
        parts = (
            child if isinstance(child, str) else child.visible_text()
            for child in self.children
        )
        return " ".join(" ".join(part for part in parts if part).split())


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("", False, None)
        self._current = self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_TAGS:
            return
        attributes = dict(attrs)
        hides = (
            tag in _SKIPPED_TAGS
            or "hidden" in attributes
            or (attributes.get("aria-hidden") or "").strip().lower() == "true"
        )
        node = _Node(tag, hides, self._current, attributes)
        self._current.children.append(node)
        self._current = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS:
            return
        node: _Node | None = self._current
        while node is not None and node is not self.root and node.tag != tag:
            node = node.parent
        if node is not None and node is not self.root:
            self._current = node.parent or self.root

    def handle_data(self, data: str) -> None:
        self._current.children.append(data)


def parse_job_detail(html: str) -> OfferDetail:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    description_box = _find_first(
        builder.root,
        lambda n: n.attributes.get("data-testid") == DESCRIPTION_BOX_TESTID,
    )
    description_blocks: list[str] = []
    if description_box is not None:
        buffer: list[str] = []
        _collect_blocks(description_box, description_blocks, buffer)
        _flush(description_blocks, buffer)
    hiring_contact = _first_fragment_after_heading(builder.root, HIRING_TEAM_HEADINGS)
    company_box = _find_first(
        builder.root,
        lambda n: (n.attributes.get("componentkey") or "").startswith(
            COMPANY_KEY_PREFIX
        ),
    )
    company_text = _node_blocks(company_box) if company_box is not None else []
    outside_text = _outside_text(builder.root, description_box)
    return OfferDetail(
        description="\n".join(description_blocks),
        employee_range=_employee_range(company_text),
        founded_year=_founded_year(company_text),
        verified_page=_has_label(company_text, VERIFIED_LABELS),
        staffing_agency_or_consultancy=_has_label(company_text, STAFFING_LABELS),
        repost=_has_label(outside_text, REPOST_LABELS),
        hiring_contact=hiring_contact,
    )


def _find_first(node: _Node, matches: Callable[[_Node], bool]) -> _Node | None:
    for child in node.children:
        if isinstance(child, str):
            continue
        if matches(child):
            return child
        found = _find_first(child, matches)
        if found is not None:
            return found
    return None


def _node_blocks(node: _Node) -> list[str]:
    blocks: list[str] = []
    buffer: list[str] = []
    _collect_blocks(node, blocks, buffer)
    _flush(blocks, buffer)
    return blocks


def _outside_text(root: _Node, description_box: _Node | None) -> list[str]:
    skipped: list[_Node] = []
    if description_box is not None:
        skipped.append(description_box)
    heading = _find_heading(root, {name.casefold() for name in HIRING_TEAM_HEADINGS})
    if heading is not None and heading.parent is not None:
        skipped.append(heading.parent)
    blocks: list[str] = []
    buffer: list[str] = []
    _collect_outside(root, skipped, blocks, buffer)
    _flush(blocks, buffer)
    return blocks


def _collect_outside(
    node: _Node, skipped: list[_Node], blocks: list[str], buffer: list[str]
) -> None:
    for child in node.children:
        if isinstance(child, str):
            buffer.append(child)
        elif not child.hidden and not any(child is section for section in skipped):
            block_level = child.tag not in _INLINE_TAGS
            if block_level:
                _flush(blocks, buffer)
            _collect_outside(child, skipped, blocks, buffer)
            if block_level:
                _flush(blocks, buffer)


def _employee_range(blocks: list[str]) -> tuple[int, int] | None:
    for block in blocks:
        match = _EMPLOYEES.search(block)
        if match is None:
            continue
        low = _thousands(match.group(1))
        if low is None:
            continue
        if match.group(3) is None:
            return (low, low)
        high = _thousands(match.group(3))
        if high is not None:
            return (low, high)
    return None


def _thousands(text: str) -> int | None:
    digits = re.sub(r"[.,]", "", text)
    return int(digits) if digits.isdigit() else None


def _founded_year(blocks: list[str]) -> int | None:
    for block in blocks:
        match = _FOUNDED.search(block)
        if match is not None:
            return int(match.group(1))
    return None


def _has_label(blocks: list[str], labels: tuple[str, ...]) -> bool:
    return any(contains_term(block, label) for block in blocks for label in labels)


def _first_fragment_after_heading(root: _Node, headings: tuple[str, ...]) -> str | None:
    heading = _find_heading(root, {heading.casefold() for heading in headings})
    if heading is None or heading.parent is None:
        return None
    section = heading.parent
    for child in section.children[section.children.index(heading) + 1 :]:
        fragment = _first_fragment(child)
        if fragment is not None:
            return fragment
    return None


def _first_fragment(child: _Node | str) -> str | None:
    if isinstance(child, str):
        return " ".join(child.split()) or None
    if child.hidden:
        return None
    for grandchild in child.children:
        fragment = _first_fragment(grandchild)
        if fragment is not None:
            return fragment
    return None


def _find_heading(node: _Node, names: set[str]) -> _Node | None:
    # El más externo cuyo texto entero es el encabezado: su padre es la sección.
    for child in node.children:
        if isinstance(child, str) or child.hidden:
            continue
        if child.visible_text().casefold() in names:
            return child
        found = _find_heading(child, names)
        if found is not None:
            return found
    return None


def _collect_blocks(child: _Node | str, blocks: list[str], buffer: list[str]) -> None:
    if isinstance(child, str):
        buffer.append(child)
        return
    if child.hidden:
        return
    block_level = child.tag not in _INLINE_TAGS
    if block_level:
        _flush(blocks, buffer)
    for grandchild in child.children:
        _collect_blocks(grandchild, blocks, buffer)
    if block_level:
        _flush(blocks, buffer)


def _flush(blocks: list[str], buffer: list[str]) -> None:
    text = " ".join(" ".join(buffer).split())
    buffer.clear()
    if text:
        blocks.append(text)
