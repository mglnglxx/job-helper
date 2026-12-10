from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from job_helper.application.ports import (
    CvAdaptationRequest,
    CvAdapter,
    CvAdapterError,
    CvPublisher,
    CvSource,
    CvVerificationRequest,
    SemanticMemory,
)
from job_helper.domain.application_cv import (
    CV_ADAPTATION_LANGUAGE,
    AdaptedCv,
    CvVerificationFragment,
    adapt_master_cv,
    is_valid_cv_offer_id,
)
from job_helper.domain.errors import fail


@dataclass(frozen=True, slots=True)
class PrepareApplicationCv:
    linkedin_id: str


@dataclass(frozen=True, slots=True, repr=False)
class PreparedCv:
    linkedin_id: str
    html: str
    pdf_path: Path
    cleanup_pending: bool = False


def _restore_rejected_skills(
    cv: AdaptedCv,
    fragments: tuple[CvVerificationFragment, ...],
    rejected_ids: frozenset[int],
) -> AdaptedCv:
    if not rejected_ids:
        return cv
    skills = list(cv.skills)
    for fragment_id in rejected_ids:
        fragment = fragments[fragment_id]
        index = fragment.skill_index
        if index is None:
            raise CvAdapterError("invalid_response")
        skills[index] = replace(skills[index], text=fragment.source)
    return replace(cv, skills=tuple(skills))


def make_prepare_application_cv(
    *,
    memory: SemanticMemory,
    cv_source: CvSource,
    adapter: CvAdapter,
    publisher: CvPublisher,
) -> Callable[[PrepareApplicationCv], PreparedCv]:
    def prepare_application_cv(command: PrepareApplicationCv) -> PreparedCv:
        linkedin_id = command.linkedin_id
        if not is_valid_cv_offer_id(linkedin_id):
            fail("application_cv.linkedin_id", "invalid_offer_id")
        offer = memory.find_offer(linkedin_id)
        if offer is None:
            fail("application_cv.linkedin_id", "offer_not_in_memory")
        master = cv_source.read_cv()
        selected = adapter.adapt_cv(
            CvAdaptationRequest(
                title=offer.title,
                company=offer.company,
                description=offer.description,
                headline=master.headline,
                summary=master.summary,
                achievements=tuple(
                    position.achievements for position in master.experience
                ),
                skills=master.skills,
            )
        )
        adapted = adapt_master_cv(master, selected)
        cv = adapted.cv
        fragments_to_verify = tuple(
            fragment
            for fragment in adapted.fragments
            if fragment.proposed.strip() != fragment.source.strip()
        )
        if fragments_to_verify:
            rejected_ids = adapter.verify_cv(
                CvVerificationRequest(CV_ADAPTATION_LANGUAGE, fragments_to_verify)
            )
            cv = _restore_rejected_skills(cv, fragments_to_verify, rejected_ids)
        published = publisher.publish_cv(linkedin_id, cv)
        return PreparedCv(
            linkedin_id, published.html, published.pdf_path, published.cleanup_pending
        )

    return prepare_application_cv
