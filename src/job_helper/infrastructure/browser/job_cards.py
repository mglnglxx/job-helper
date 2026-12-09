import re
from html.parser import HTMLParser

from job_helper.domain.deduplication import deduplicate_offers
from job_helper.domain.job_offer import JobOffer, Modality

JOB_CARD_KEY_PREFIX = "job-card-component-ref-"
JOB_LINK_MARK = "/jobs/view/"
JOB_URL_PREFIX = "https://www.linkedin.com/jobs/view/"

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
_VISIBLE_TEXTS = 3
_VERIFIED_SUFFIX = " (Verified job)"
_CARD_KEY = re.compile(rf"^{re.escape(JOB_CARD_KEY_PREFIX)}(\d+)$")

_MODALITY_SUFFIX = re.compile(
    r"\s*\((remote|hybrid|on-site|en remoto|híbrido|presencial)\)\s*$",
    re.IGNORECASE,
)
_MODALITIES = {
    "remote": Modality.REMOTE,
    "en remoto": Modality.REMOTE,
    "hybrid": Modality.HYBRID,
    "híbrido": Modality.HYBRID,
    "on-site": Modality.ON_SITE,
    "presencial": Modality.ON_SITE,
}


class _CardCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # Cada nivel abierto: (etiqueta, si oculta su subárbol).
        self._stack: list[tuple[str, bool]] = []
        self._hidden_levels = 0
        self._card_depth: int | None = None
        self._texts: list[str] | None = None
        self._key: str | None = None
        self._href: str | None = None
        self.cards: list[tuple[str | None, str | None, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_TAGS:
            return
        attributes = dict(attrs)
        hides = (
            tag in _SKIPPED_TAGS
            or "hidden" in attributes
            or (attributes.get("aria-hidden") or "").strip().lower() == "true"
        )
        self._stack.append((tag, hides))
        if hides:
            self._hidden_levels += 1
        if (
            self._card_depth is None
            and tag == "div"
            and (attributes.get("componentkey") or "").startswith(JOB_CARD_KEY_PREFIX)
        ):
            self._card_depth = len(self._stack)
            self._texts = []
            self._key = attributes["componentkey"]
            self._href = None
        if (
            tag == "a"
            and self._texts is not None
            and self._href is None
            and JOB_LINK_MARK in (attributes.get("href") or "")
        ):
            self._href = attributes["href"]

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS or not any(open_tag == tag for open_tag, _ in self._stack):
            return
        while self._stack:
            open_tag, hides = self._stack.pop()
            if hides:
                self._hidden_levels -= 1
            self._close_card_if_open()
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._texts is None or self._hidden_levels:
            return
        text = " ".join(data.split())
        if not text or (self._texts and self._texts[-1] == text):
            return
        if len(self._texts) < _VISIBLE_TEXTS:
            self._texts.append(text)

    def close(self) -> None:
        super().close()
        while self._stack:
            _, hides = self._stack.pop()
            if hides:
                self._hidden_levels -= 1
            self._close_card_if_open()

    def _close_card_if_open(self) -> None:
        if self._card_depth is not None and len(self._stack) < self._card_depth:
            if self._texts is not None:
                self.cards.append((self._key, self._href, self._texts))
            self._card_depth = None
            self._texts = None
            self._key = None


def parse_job_cards(html: str) -> tuple[JobOffer, ...]:
    collector = _CardCollector()
    collector.feed(html)
    collector.close()
    offers = [
        offer
        for key, href, texts in collector.cards
        if (offer := _to_offer(key, href, texts)) is not None
    ]
    return deduplicate_offers(offers, frozenset())


def _to_offer(key: str | None, href: str | None, texts: list[str]) -> JobOffer | None:
    key_match = _CARD_KEY.match(key or "")
    if key_match is None:
        return None
    linkedin_id = key_match.group(1)
    if href is not None:
        link_id = re.split(r"[/?#]", href.split(JOB_LINK_MARK, 1)[1], maxsplit=1)[0]
        if link_id != linkedin_id:
            return None
    title = texts[0] if texts else ""
    company = texts[1] if len(texts) > 1 else ""
    location = texts[2] if len(texts) > 2 else ""
    match = _MODALITY_SUFFIX.search(company)
    if match is not None:
        title, company, location = "", title, company
    else:
        match = _MODALITY_SUFFIX.search(location)
    modality = Modality.UNKNOWN
    if match is not None:
        modality = _MODALITIES[match.group(1).lower()]
        location = location[: match.start()].strip()
    return JobOffer(
        linkedin_id=linkedin_id,
        title=title.removesuffix(_VERIFIED_SUFFIX),
        company=company,
        modality=modality,
        description="",
        url=f"{JOB_URL_PREFIX}{linkedin_id}",
        location=location or None,
    )
