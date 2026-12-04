import dataclasses

import pytest

from job_helper.domain.job_offer import JobOffer, Modality

OPTIONAL_FIELDS = [
    "location",
    "salary",
    "seniority",
    "contract_type",
    "sector",
    "hiring_contact",
]


def test_offer_optional_fields_and_immutability():
    offer = JobOffer(
        linkedin_id="4012345678",
        title="Backend Developer",
        company="Acme",
        modality=Modality.REMOTE,
        description="Python y PostgreSQL.",
        url="https://www.linkedin.com/jobs/view/4012345678/",
    )

    for field in OPTIONAL_FIELDS:
        assert getattr(offer, field) is None, field

    with pytest.raises(dataclasses.FrozenInstanceError):
        offer.title = "Otro título"
    with pytest.raises(dataclasses.FrozenInstanceError):
        offer.salary = None
    assert offer.title == "Backend Developer"


def test_hiring_contact_is_not_in_repr():
    offer = JobOffer(
        linkedin_id="4012345678",
        title="Backend Developer",
        company="Acme",
        modality=Modality.REMOTE,
        description="Python y PostgreSQL.",
        url="https://www.linkedin.com/jobs/view/4012345678/",
        hiring_contact="Marta Ejemplo Vega",
    )

    assert offer.hiring_contact == "Marta Ejemplo Vega"
    assert "Marta" not in repr(offer)
