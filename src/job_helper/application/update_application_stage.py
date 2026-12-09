from collections.abc import Callable
from dataclasses import dataclass, field

from job_helper.application.ports import (
    Clock,
    StageClassifier,
    TrackedApplicationStore,
)
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    apply_reading,
)
from job_helper.domain.errors import fail


@dataclass(frozen=True, slots=True)
class UpdateApplicationStage:
    linkedin_id: str
    message: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class UpdatedApplication:
    linkedin_id: str
    stage: ApplicationStage
    next_step: NextStep
    changed: bool


def make_update_application_stage(
    *,
    applications: TrackedApplicationStore,
    classifier: StageClassifier,
    clock: Clock,
) -> Callable[[UpdateApplicationStage], UpdatedApplication]:
    def update_application_stage(
        command: UpdateApplicationStage,
    ) -> UpdatedApplication:
        current = applications.find(command.linkedin_id)
        if current is None:
            fail("application.linkedin_id", "not_tracked")
        reading = classifier.classify(command.message)
        updated = apply_reading(current, reading, clock())
        changed = updated is not current
        if changed:
            applications.save(updated)
        return UpdatedApplication(
            command.linkedin_id, updated.stage, updated.next_step, changed
        )

    return update_application_stage
