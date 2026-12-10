import os
import stat
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile

from job_helper.domain.application_cv import is_valid_cv_offer_id
from job_helper.domain.cover_letter import redact_cover_letter_source
from job_helper.domain.errors import fail
from job_helper.infrastructure.storage.application_cv_files import (
    COVER_LETTER_NAME,
    CV_HTML_NAME,
    CvPublicationError,
    application_directory_exists,
    application_file_exists,
    application_path_is_directory,
    locked_application_root,
    recover_cover_letter,
)

_MESSAGES = {
    "adapted_cv_unreadable": "No se pudo leer el CV adaptado de esta oferta.",
    "publication_failed": "No se pudo publicar la carta de presentación.",
}
_OMIT_TAGS = frozenset(
    {
        "head",
        "h1",
        "script",
        "style",
        "iframe",
        "object",
        "svg",
        "math",
        "template",
        "noscript",
        "form",
    }
)
_BLOCK_TAGS = frozenset(
    {"br", "div", "header", "section", "h2", "h3", "h4", "p", "ol", "ul", "li", "tr"}
)
_VOID_TAGS = frozenset(
    [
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
    ]
)


class CoverLetterFileError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(_MESSAGES[reason])
        self.reason = reason


class _CvText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._omitted: list[str] = []
        self._has_markup = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._has_markup = True
        if tag in _VOID_TAGS:
            if tag in _BLOCK_TAGS and not self._omitted:
                self._parts.append("\n")
            return
        attributes = dict(attrs)
        if (
            self._omitted
            or tag in _OMIT_TAGS
            or "contact" in (attributes.get("class") or "").split()
            or (
                tag == "a"
                and (attributes.get("href") or "")
                .casefold()
                .startswith(("mailto:", "tel:"))
            )
        ):
            self._omitted.append(tag)
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._omitted:
            if self._omitted[-1] == tag:
                self._omitted.pop()
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._omitted:
            self._parts.append(data)

    def text(self) -> str:
        if not self._has_markup:
            return ""
        lines = map(
            str.strip, redact_cover_letter_source("".join(self._parts)).splitlines()
        )
        return "\n".join(filter(None, lines))


def _read_cv_text(path: Path) -> str | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, encoding="utf-8") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError
        parser = _CvText()
        parser.feed(source.read())
        parser.close()
    text = parser.text()
    if not text:
        raise ValueError
    return text


class CoverLetterFiles:
    def __init__(self, *, root: Path) -> None:
        self._root = root

    def read_published_cv(self, linkedin_id: str) -> str | None:
        destination = self._offer_directory(linkedin_id)
        try:
            with locked_application_root(self._root, create=False) as exists:
                if not exists:
                    return None
                recover_cover_letter(destination)
                if not application_path_is_directory(destination):
                    return None
                return _read_cv_text(destination / CV_HTML_NAME)
        except (CvPublicationError, OSError, ValueError):
            pass
        raise CoverLetterFileError("adapted_cv_unreadable") from None

    def has_cover_letter(self, linkedin_id: str) -> bool:
        destination = self._offer_directory(linkedin_id)
        try:
            with locked_application_root(self._root, create=False) as exists:
                if not exists:
                    return False
                recover_cover_letter(destination)
                if not application_path_is_directory(destination):
                    return False
                return application_file_exists(destination / COVER_LETTER_NAME)
        except (CvPublicationError, OSError, ValueError):
            pass
        raise CoverLetterFileError("publication_failed") from None

    def publish_cover_letter(
        self, linkedin_id: str, markdown: str, *, replace_existing: bool
    ) -> Path:
        destination = self._offer_directory(linkedin_id)
        path = destination / COVER_LETTER_NAME
        try:
            with locked_application_root(self._root, create=True):
                recover_cover_letter(destination)
                exists = application_directory_exists(destination)
                if exists and application_file_exists(path) and not replace_existing:
                    fail("cover_letter.draft", "replacement_required")
                self._publish_letter(path, markdown, create_directory=not exists)
                return path
        except (CvPublicationError, OSError, ValueError):
            pass
        raise CoverLetterFileError("publication_failed") from None

    def _offer_directory(self, linkedin_id: str) -> Path:
        if not is_valid_cv_offer_id(linkedin_id):
            fail("cover_letter.linkedin_id", "invalid_offer_id")
        return self._root / linkedin_id

    def _publish_letter(
        self, path: Path, markdown: str, *, create_directory: bool
    ) -> None:
        staged = None
        created_directory = False
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix=".cover-letter-",
                dir=self._root,
                delete=False,
            ) as output:
                staged = Path(output.name)
                output.write(markdown)
            if create_directory:
                path.parent.mkdir(mode=0o700)
                created_directory = True
            os.replace(staged, path)
            staged = None
        except (OSError, ValueError):
            if created_directory:
                path.parent.rmdir()
            raise
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
