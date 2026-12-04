from __future__ import annotations

from html.parser import HTMLParser

from job_helper.application.ports import OfferDetail

# Encabezados por ajustar cuando llegue la navegación real.
DESCRIPTION_HEADINGS = ("About the job", "Acerca del empleo")
HIRING_TEAM_HEADINGS = ("Meet the hiring team", "Conoce al equipo de contratación")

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
    def __init__(self, tag: str, hidden: bool, parent: _Node | None) -> None:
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
        node = _Node(tag, hides, self._current)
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
    description_blocks = _blocks_after_heading(builder.root, DESCRIPTION_HEADINGS)
    hiring_contact = _first_fragment_after_heading(builder.root, HIRING_TEAM_HEADINGS)
    return OfferDetail(
        description="\n".join(description_blocks),
        hiring_contact=hiring_contact,
    )


def _blocks_after_heading(root: _Node, headings: tuple[str, ...]) -> list[str]:
    names = {heading.casefold() for heading in headings}
    heading = _find_heading(root, names)
    if heading is None or heading.parent is None:
        return []
    section = heading.parent
    after = section.children[section.children.index(heading) + 1 :]
    blocks: list[str] = []
    buffer: list[str] = []
    for child in after:
        _collect_blocks(child, blocks, buffer)
    _flush(blocks, buffer)
    return blocks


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
