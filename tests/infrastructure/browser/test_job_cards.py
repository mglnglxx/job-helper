from pathlib import Path

from job_helper.domain.job_offer import JobOffer, Modality
from job_helper.infrastructure.browser.job_cards import (
    JOB_CARD_KEY_PREFIX,
    parse_job_cards,
)

FIXTURE = Path(__file__).parent / "fixtures" / "job_cards_results.html"


def offers_by_id() -> dict[str, JobOffer]:
    offers = parse_job_cards(FIXTURE.read_text(encoding="utf-8"))
    return {offer.linkedin_id: offer for offer in offers}


def card(inner: str, key: str = "job-card-component-ref-1") -> str:
    return f'<div><div role="button" componentkey="{key}">{inner}</div></div>'


def test_cards_keep_document_order_without_repeats_or_missing_ids():
    offers = parse_job_cards(FIXTURE.read_text(encoding="utf-8"))

    assert [offer.linkedin_id for offer in offers] == [
        "1001",
        "1002",
        "1003",
        "1004",
        "1005",
        "1006",
        "1007",
        "1008",
    ]


def test_first_card_reads_visible_texts_and_hides_the_rest():
    offer = offers_by_id()["1001"]

    assert offer == JobOffer(
        linkedin_id="1001",
        title="Python Developer",
        company="Acme Ficticia",
        modality=Modality.HYBRID,
        description="",
        url="https://www.linkedin.com/jobs/view/1001",
        location="Madrid, España",
    )


def test_id_stops_at_query_fragment_or_slash_and_url_is_canonical():
    offers = offers_by_id()

    assert offers["1002"].url == "https://www.linkedin.com/jobs/view/1002"
    assert offers["1003"].url == "https://www.linkedin.com/jobs/view/1003"
    assert offers["1004"].url == "https://www.linkedin.com/jobs/view/1004"


def test_modality_suffix_in_english_and_spanish():
    offers = offers_by_id()

    assert (offers["1002"].modality, offers["1002"].location) == (
        Modality.REMOTE,
        "Barcelona, España",
    )
    assert (offers["1003"].modality, offers["1003"].location) == (
        Modality.REMOTE,
        "Valencia",
    )
    assert (offers["1004"].modality, offers["1004"].location) == (
        Modality.ON_SITE,
        "Sevilla",
    )
    assert (offers["1005"].modality, offers["1005"].location) == (
        Modality.ON_SITE,
        "Bilbao",
    )
    assert (offers["1006"].modality, offers["1006"].location) == (
        Modality.HYBRID,
        "Vigo",
    )


def test_unknown_parenthesis_stays_in_location():
    offer = offers_by_id()["1007"]

    assert offer.modality is Modality.UNKNOWN
    assert offer.location == "Málaga (Temporal)"


def test_card_without_third_text_has_no_location():
    offer = offers_by_id()["1008"]

    assert offer.title == "Solo título"
    assert offer.company == ""
    assert offer.location is None
    assert offer.modality is Modality.UNKNOWN


def test_void_elements_do_not_shift_visible_text():
    offer = offers_by_id()["1002"]

    assert (offer.title, offer.company) == ("Data Engineer", "Beta Inventada S.L.")


def test_script_text_is_not_visible():
    offer = offers_by_id()["1003"]

    assert (offer.title, offer.company) == ("Desarrolladora Backend", "Gamma Ficticia")


def test_aria_hidden_and_hidden_subtrees_are_skipped_with_unclosed_tags():
    html = card(
        '<a href="/jobs/view/7">'
        '<p aria-hidden="true">oculto <b>también</b></p>'
        "<p hidden>otro oculto</p>"
        "<span>Título</span><div>Empresa<div>Lugar"
    )

    (offer,) = parse_job_cards(html)

    assert (offer.title, offer.company, offer.location) == (
        "Título",
        "Empresa",
        "Lugar",
    )


def test_content_after_hidden_void_siblings_is_visible():
    html = card(
        '<a href="/jobs/view/8">Uno</a>'
        '<span hidden><img src="x.png"><br></span>'
        "<span>Dos</span><span>Tres (Remote)</span>"
    )

    (offer,) = parse_job_cards(html)

    assert (offer.title, offer.company, offer.location) == ("Uno", "Dos", "Tres")
    assert offer.modality is Modality.REMOTE


def test_modality_suffix_ignores_case():
    (offer,) = parse_job_cards(
        card('<a href="/jobs/view/9">T</a><i>E</i><i>Ciudad (REMOTE)</i>')
    )

    assert offer.modality is Modality.REMOTE
    assert offer.location == "Ciudad"


def test_cards_without_css_classes_are_read():
    (offer,) = parse_job_cards(
        card('<a href="/jobs/view/10">Rol</a><p>Firma</p><p>Lugo</p>')
    )

    assert (offer.title, offer.company, offer.location) == ("Rol", "Firma", "Lugo")


def test_only_div_button_with_the_card_key_is_a_card():
    offers = offers_by_id()

    assert "1011" not in offers
    assert "1012" not in offers
    assert "1009" not in offers
    assert "1010" not in offers


def test_card_id_comes_from_a_nested_link():
    (offer,) = parse_job_cards(
        card('<div><div><a href="/jobs/view/55/">Rol</a></div></div><p>Firma</p>')
    )

    assert (offer.linkedin_id, offer.title, offer.company) == ("55", "Rol", "Firma")


def test_card_without_job_link_is_discarded():
    html = card('<a href="/in/persona">Rol</a><p>Firma</p>')

    assert parse_job_cards(html) == ()


def test_list_items_are_not_cards():
    html = '<ul><li><a href="/jobs/view/3">Rol</a><p>Firma</p></li></ul>'

    assert parse_job_cards(html) == ()


def test_card_key_prefix_is_exported():
    assert JOB_CARD_KEY_PREFIX == "job-card-component-ref-"


def test_page_without_cards_gives_no_offers():
    html = "<html><body><ul></ul><p>No hay resultados</p></body></html>"

    assert parse_job_cards(html) == ()
    assert parse_job_cards("") == ()


def test_cards_are_read_by_job_card_component_key():
    offers = offers_by_id()

    assert list(offers) == [
        "1001",
        "1002",
        "1003",
        "1004",
        "1005",
        "1006",
        "1007",
        "1008",
    ]
    assert offers["1002"].title == "Data Engineer"
    assert offers["1002"].company == "Beta Inventada S.L."


def test_css_classes_and_auto_component_keys_do_not_matter():
    noisy = (
        '<div class="job-card" role="button" '
        'componentkey="job-card-component-ref-20">'
        '<div class="x" componentkey="auto-component-aaaa-bbbb">'
        '<a class="y" href="/jobs/view/20">Rol</a></div>'
        '<p class="z">Firma</p><p class="w">Lugo (Remote)</p></div>'
    )
    clean = card(
        '<a href="/jobs/view/20">Rol</a><p>Firma</p><p>Lugo (Remote)</p>',
        key="job-card-component-ref-20",
    )

    assert parse_job_cards(noisy) == parse_job_cards(clean)
    assert (
        parse_job_cards(
            '<div class="job-card" role="button" componentkey="auto-component-1">'
            '<a href="/jobs/view/21">Rol</a><p>Firma</p></div>'
        )
        == ()
    )


def test_card_without_job_href_is_discarded():
    assert "1009" not in offers_by_id()
    assert "1010" not in offers_by_id()
