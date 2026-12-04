import pytest

from job_helper.domain.languages import resolve_language

MINIMUM_LANGUAGES = [
    ("español", "castellano", "spanish"),
    ("inglés", "english"),
    ("alemán", "german"),
    ("francés", "french"),
    ("italiano", "italian"),
    ("portugués", "portuguese"),
    ("neerlandés", "holandés", "dutch"),
    ("polaco",),
    ("sueco", "swedish"),
    ("danés", "danish"),
    ("noruego", "norwegian"),
    ("finés", "finlandés", "finnish"),
    ("catalán", "catalan"),
    ("euskera", "basque"),
    ("gallego", "galician"),
    ("ruso", "russian"),
    ("chino", "mandarín", "chinese", "mandarin"),
    ("japonés", "japanese"),
    ("árabe", "arabic"),
    ("turco", "turkish"),
    ("griego", "greek"),
    ("checo", "czech"),
    ("rumano", "romanian"),
    ("húngaro", "hungarian"),
]


def test_resolves_spanish_and_english_names():
    keys = {resolve_language(name) for name in ("Alemán", "aleman", "German", "ALEMÁN")}

    assert len(keys) == 1
    assert keys != {None}
    assert resolve_language("Inglés") not in keys


@pytest.mark.parametrize("names", MINIMUM_LANGUAGES, ids=lambda names: names[0])
def test_dictionary_covers_minimum_languages(names):
    keys = {resolve_language(name) for name in names}

    assert len(keys) == 1
    assert None not in keys


def test_minimum_languages_are_distinct():
    keys = [resolve_language(names[0]) for names in MINIMUM_LANGUAGES]

    assert len(set(keys)) == len(MINIMUM_LANGUAGES)


@pytest.mark.parametrize("name", ["Klingon", "", "polish", "vasco", "Germany"])
def test_unknown_name_is_not_resolved(name):
    assert resolve_language(name) is None
