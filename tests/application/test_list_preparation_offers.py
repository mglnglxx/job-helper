from datetime import UTC, datetime
from unittest.mock import Mock

from job_helper.application.list_preparation_offers import (
    ListPreparationOffers,
    make_list_preparation_offers,
)
from job_helper.application.ports import OfferChoice
from job_helper.domain.application_tracking import start_tracking


def tracked(linkedin_id, title, company):
    return start_tracking(
        linkedin_id=linkedin_id,
        title=title,
        company=company,
        url=f"https://example.test/{linkedin_id}",
        now=datetime(2026, 12, 9, tzinfo=UTC),
    )


def list_choices(*, remembered=(), tracked_applications=()):
    memory = Mock()
    memory.list_offers.return_value = remembered
    applications = Mock()
    applications.list_all.return_value = tracked_applications

    return make_list_preparation_offers(memory=memory, applications=applications)(
        ListPreparationOffers()
    )


def test_lists_remembered_and_tracked_offers_once():
    choices = list_choices(
        remembered=(
            OfferChoice("6", "Analista", "Beta"),
            OfferChoice("4", "Desarrollador", "Acme"),
            OfferChoice("3", "Analista", "Acme"),
            OfferChoice("2", "Título anterior", "Empresa anterior"),
        ),
        tracked_applications=(
            tracked("5", "Analista", "Acme"),
            tracked("2", "Analista", "Acme"),
        ),
    )

    assert choices == (
        OfferChoice("2", "Analista", "Acme"),
        OfferChoice("3", "Analista", "Acme"),
        OfferChoice("5", "Analista", "Acme"),
        OfferChoice("6", "Analista", "Beta"),
        OfferChoice("4", "Desarrollador", "Acme"),
    )


def test_preparation_choices_are_empty_without_remembered_or_tracked_offers():
    assert list_choices() == ()
