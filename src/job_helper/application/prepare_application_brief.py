from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from job_helper.application.ports import (
    ApplicationBriefStore,
    BriefGenerator,
    BriefRequest,
    Clock,
    ProfileSource,
    SemanticMemory,
    TrackedApplicationStore,
)
from job_helper.domain.application_brief import ApplicationBrief
from job_helper.domain.errors import fail


@dataclass(frozen=True, slots=True)
class PrepareApplicationBrief:
    linkedin_id: str


@dataclass(frozen=True, slots=True)
class PreparedBrief:
    linkedin_id: str
    title: str
    company: str
    url: str
    role: tuple[str, ...]
    pitch: tuple[str, ...]
    interviews: tuple[str, ...]
    preparation: tuple[str, ...]
    generated_at: datetime
    generated: bool


def make_prepare_application_brief(
    *,
    applications: TrackedApplicationStore,
    briefs: ApplicationBriefStore,
    memory: SemanticMemory,
    profile_source: ProfileSource,
    generator: BriefGenerator,
    clock: Clock,
) -> Callable[[PrepareApplicationBrief], PreparedBrief]:
    def prepare_application_brief(command: PrepareApplicationBrief) -> PreparedBrief:
        application = applications.find(command.linkedin_id)
        if application is None:
            fail("application.linkedin_id", "not_tracked")

        def prepared(brief: ApplicationBrief, generated: bool) -> PreparedBrief:
            content = brief.content
            return PreparedBrief(
                application.linkedin_id,
                application.title,
                application.company,
                application.url,
                content.role,
                content.pitch,
                content.interviews,
                content.preparation,
                brief.generated_at,
                generated,
            )

        existing = briefs.find(command.linkedin_id)
        if existing is not None:
            return prepared(existing, False)
        remembered = memory.find_offer(command.linkedin_id)
        if remembered is None:
            fail("application_brief.linkedin_id", "offer_not_in_memory")
        profile = profile_source.read_profile()
        content = generator.generate(
            BriefRequest(
                remembered.title,
                remembered.company,
                remembered.description,
                profile,
            )
        )
        brief = ApplicationBrief(command.linkedin_id, content, clock())
        briefs.save(brief)
        return prepared(brief, True)

    return prepare_application_brief
