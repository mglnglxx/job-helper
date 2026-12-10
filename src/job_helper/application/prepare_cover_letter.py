from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from job_helper.application.ports import (
    CoverLetterGenerator,
    CoverLetterRequest,
    CoverLetterStore,
    CvSource,
    ProfileSource,
    PublishedCvSource,
    SemanticMemory,
)
from job_helper.domain.application_cv import is_valid_cv_offer_id
from job_helper.domain.cover_letter import (
    detect_offer_language,
    master_cv_letter_context,
    redact_cover_letter_source,
    render_cover_letter,
    validate_cover_letter,
)
from job_helper.domain.errors import fail


@dataclass(frozen=True, slots=True)
class PrepareCoverLetter:
    linkedin_id: str
    replace_existing: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class PreparedCoverLetter:
    linkedin_id: str
    markdown: str
    path: Path


class CoverLetterProfileError(Exception):
    reason = "profile_unreadable"

    def __init__(self) -> None:
        super().__init__("No se pudo leer el perfil para preparar la carta.")


def _read_profile(profile_source: ProfileSource) -> str:
    try:
        return redact_cover_letter_source(profile_source.read_profile())
    except Exception:  # noqa: BLE001, S110 - el origen puede incluir rutas o datos del perfil
        pass
    raise CoverLetterProfileError() from None


def make_prepare_cover_letter(
    *,
    memory: SemanticMemory,
    cv_source: CvSource,
    profile_source: ProfileSource,
    published_cv: PublishedCvSource,
    generator: CoverLetterGenerator,
    letters: CoverLetterStore,
) -> Callable[[PrepareCoverLetter], PreparedCoverLetter]:
    def prepare_cover_letter(command: PrepareCoverLetter) -> PreparedCoverLetter:
        linkedin_id = command.linkedin_id
        if not is_valid_cv_offer_id(linkedin_id):
            fail("cover_letter.linkedin_id", "invalid_offer_id")
        offer = memory.find_offer(linkedin_id)
        if offer is None:
            fail("cover_letter.linkedin_id", "offer_not_in_memory")
        if letters.has_cover_letter(linkedin_id) and not command.replace_existing:
            fail("cover_letter.draft", "replacement_required")

        master = cv_source.read_cv()
        adapted = published_cv.read_published_cv(linkedin_id)
        cv = (
            master_cv_letter_context(master)
            if adapted is None
            else redact_cover_letter_source(adapted)
        )
        profile = _read_profile(profile_source)
        offer_text = f"{offer.title}\n{offer.description}"
        request = CoverLetterRequest(
            offer.title,
            offer.company,
            offer.description,
            profile,
            cv,
            language=detect_offer_language(offer_text) or "en",
        )
        for _ in range(2):
            draft = generator.generate_cover_letter(request)
            corrections = validate_cover_letter(
                draft,
                company=offer.company,
                offer=offer_text,
                cv=cv,
                profile=profile,
                signature=master.name,
            )
            if not corrections:
                break
            request = replace(request, corrections=corrections)
        else:
            fail("cover_letter.draft", "invalid_cover_letter")

        markdown = render_cover_letter(draft, master.name)
        path = letters.publish_cover_letter(
            linkedin_id, markdown, replace_existing=command.replace_existing
        )
        return PreparedCoverLetter(linkedin_id, markdown, path)

    return prepare_cover_letter
