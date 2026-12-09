from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from itertools import takewhile

from job_helper.application.ports import OfferDetail
from job_helper.domain.text_matching import contains_term

DESCRIPTION_BOX_TESTID = "expandable-text-box"
COMPANY_KEY_PREFIX = "JobDetails_AboutTheCompany_"
_DETAIL_PAGE_VIEW = "job-detail-page"
_COMPANY_LINK = re.compile(r"^(?:(?:https?:)?//(?:[\w-]+\.)*linkedin\.com)?/company/")
_LOCATION_METADATA = re.compile(
    r"[·•]\s*.*\b(?:ago|applicants?|reposted|hace|solicitantes?|republicada)\b",
    re.IGNORECASE,
)
_DETAIL_BODY_HEADINGS = (
    "About the job",
    "Acerca del empleo",
    "About the company",
    "Acerca de la empresa",
)
HIRING_TEAM_HEADINGS = ("Meet the hiring team", "Conoce al equipo de contratación")
_HEADER_END_HEADINGS = {
    heading.casefold() for heading in (*_DETAIL_BODY_HEADINGS, *HIRING_TEAM_HEADINGS)
}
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

    def visible_text(self, *, include: Callable[[_Node], bool] | None = None) -> str:
        if self.hidden or (include is not None and not include(self)):
            return ""
        parts = (
            child if isinstance(child, str) else child.visible_text(include=include)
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
    title, company = _read_job_header(builder.root)
    return OfferDetail(
        description="\n".join(description_blocks),
        employee_range=_employee_range(company_text),
        founded_year=_founded_year(company_text),
        verified_page=_has_label(company_text, VERIFIED_LABELS),
        staffing_agency_or_consultancy=_has_label(company_text, STAFFING_LABELS),
        repost=_has_label(outside_text, REPOST_LABELS),
        hiring_contact=hiring_contact,
        title=title,
        company=company,
    )


def _read_job_header(root: _Node) -> tuple[str | None, str | None]:
    page = next(
        (
            node
            for node in _header_nodes(root)
            if _is_header_node(node)
            and node.attributes.get("data-view-name") == _DETAIL_PAGE_VIEW
        ),
        None,
    )
    if page is None:
        return None, None

    nodes = _nodes_before_detail_body(page)
    header = next(
        (
            node
            for node in nodes
            if node.tag == "header"
            or node.attributes.get("role") == "banner"
            or node.attributes.get("data-view-name") == "job-detail-header"
        ),
        None,
    )
    if header is not None:
        nodes = _nodes_before_detail_body(header)[1:]

    heading_index, heading = next(
        (
            (index, text)
            for index, node in enumerate(nodes)
            if node.tag == "h1" and (text := _header_text(node))
        ),
        (len(nodes), None),
    )
    company_search_end = len(nodes) if header is not None else heading_index
    company_links = [
        (index, _header_text(node))
        for index, node in enumerate(nodes[:company_search_end])
        if node.tag == "a" and _COMPANY_LINK.match(node.attributes.get("href") or "")
    ]
    if company_links:
        index, company = next(
            (link for link in company_links if link[1]), company_links[0]
        )
        company_link = nodes[index]
        after_company_link = index + sum(
            _is_header_node(node) for node in _header_nodes(company_link)
        )
        title = _first_title_block(
            nodes[after_company_link:], header or page, follows_company=True
        )
        return title, company or None

    if header is not None:
        return _first_title_block(nodes, header), None
    return heading, None


def _nodes_before_detail_body(node: _Node) -> list[_Node]:
    return [
        child
        for child in takewhile(_is_before_detail_body, _header_nodes(node))
        if _is_header_node(child)
    ]


def _header_nodes(node: _Node) -> Iterator[_Node]:
    if not _is_visible_header_node(node):
        return
    yield node
    if node.tag == "button":
        return
    for child in node.children:
        if isinstance(child, _Node):
            yield from _header_nodes(child)


def _is_header_node(node: _Node) -> bool:
    return node.tag != "button" and _is_visible_header_node(node)


def _is_visible_header_node(node: _Node) -> bool:
    return (
        not node.hidden
        and node.tag not in {"aside", "nav", "footer"}
        and node.attributes.get("role") != "complementary"
    )


def _header_text(node: _Node) -> str:
    return node.visible_text(include=_is_header_node)


def _is_before_detail_body(node: _Node) -> bool:
    if node.attributes.get("data-testid") == DESCRIPTION_BOX_TESTID or (
        node.attributes.get("componentkey") or ""
    ).startswith(COMPANY_KEY_PREFIX):
        return False
    if node.tag in {"button", "div", "h2", "h3", "p"}:
        text = node.visible_text(include=_is_visible_header_node)
        return text.casefold() not in _HEADER_END_HEADINGS
    return True


def _first_title_block(
    nodes: list[_Node], header: _Node, *, follows_company: bool = False
) -> str | None:
    for index, node in enumerate(nodes):
        text = _title_block_text(node)
        if not text:
            continue
        if _is_location_text(node, text, header):
            return None
        if (
            follows_company
            and node.tag == "p"
            and not node.attributes
            and not _has_following_location(node, nodes[index + 1 :], header)
        ):
            return None
        return text
    return None


def _title_block_text(node: _Node) -> str:
    if node.tag in _INLINE_TAGS:
        return ""
    if node.tag in {"h1", "p"}:
        return _header_text(node)
    return " ".join(
        part for child in node.children if (part := _header_inline_text(child))
    )


def _has_following_location(
    title: _Node, following: list[_Node], header: _Node
) -> bool:
    for node in following:
        if node.parent is title.parent and (text := _header_text(node)):
            # La LazyColumn también presenta la ubicación en un párrafo sin marcado.
            return node.tag == "p" or _is_location_text(node, text, header)
    return False


def _is_location_text(node: _Node, text: str, header: _Node) -> bool:
    return _LOCATION_METADATA.search(text) is not None or _is_location_block(
        node, header
    )


def _header_inline_text(child: _Node | str) -> str:
    if isinstance(child, str):
        return " ".join(child.split())
    if child.tag in _INLINE_TAGS:
        return _header_text(child)
    return ""


def _is_location_block(node: _Node, header: _Node) -> bool:
    current: _Node | None = node
    while current is not None and current is not header:
        if _marks_location(current):
            return True
        current = current.parent
    return any(
        _marks_location(child)
        for child in node.children
        if isinstance(child, _Node)
        and child.tag in _INLINE_TAGS
        and _is_header_node(child)
    )


def _marks_location(node: _Node) -> bool:
    return (
        node.tag == "address"
        or any(
            "location" in (node.attributes.get(attribute) or "").casefold()
            for attribute in (
                "data-view-name",
                "data-testid",
                "itemprop",
                "componentkey",
            )
        )
        or any(
            contains_term(node.attributes.get("aria-label") or "", label)
            for label in ("location", "ubicación")
        )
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
