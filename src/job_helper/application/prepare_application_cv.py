from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from job_helper.application.ports import (
    CvAdaptationRequest,
    CvAdapter,
    CvPublisher,
    CvSource,
    CvVerificationRequest,
    SemanticMemory,
)
from job_helper.domain.application_cv import adapt_master_cv, is_valid_cv_offer_id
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
        fragments_to_verify = tuple(
            fragment
            for fragment in adapted.fragments
            if fragment.proposed.strip() != fragment.source.strip()
        )
        if fragments_to_verify:
            adapter.verify_cv(
                CvVerificationRequest(selected.language, fragments_to_verify)
            )
        published = publisher.publish_cv(linkedin_id, adapted.cv)
        return PreparedCv(
            linkedin_id, published.html, published.pdf_path, published.cleanup_pending
        )

    return prepare_application_cv
