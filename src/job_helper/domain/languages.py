from types import MappingProxyType

from job_helper.domain.text_matching import contains_term, normalize

# Cada clave es el nombre del idioma en español, en minúsculas y sin tildes.
# Quedan fuera los nombres que también son palabras comunes o de lugar, como
# «polish» o «vasco», porque descartarían ofertas que no piden el idioma.
_LANGUAGES = MappingProxyType(
    {
        "espanol": ("español", "castellano", "spanish"),
        "ingles": ("inglés", "english"),
        "aleman": ("alemán", "german"),
        "frances": ("francés", "french"),
        "italiano": ("italiano", "italian"),
        "portugues": ("portugués", "portuguese"),
        "neerlandes": ("neerlandés", "holandés", "dutch"),
        "polaco": ("polaco",),
        "sueco": ("sueco", "swedish"),
        "danes": ("danés", "danish"),
        "noruego": ("noruego", "norwegian"),
        "fines": ("finés", "finlandés", "finnish"),
        "catalan": ("catalán", "catalan"),
        "euskera": ("euskera", "basque"),
        "gallego": ("gallego", "galician"),
        "ruso": ("ruso", "russian"),
        "chino": ("chino", "mandarín", "chinese", "mandarin"),
        "japones": ("japonés", "japanese"),
        "arabe": ("árabe", "arabic"),
        "turco": ("turco", "turkish"),
        "griego": ("griego", "greek"),
        "checo": ("checo", "czech"),
        "rumano": ("rumano", "romanian"),
        "hungaro": ("húngaro", "hungarian"),
    }
)


_KEYS_BY_NAME = MappingProxyType(
    {normalize(name): key for key, names in _LANGUAGES.items() for name in names}
)


def resolve_language(name: str) -> str | None:
    return _KEYS_BY_NAME.get(normalize(name))


def mentioned_languages(text: str) -> tuple[str, ...]:
    return tuple(
        key
        for key, names in _LANGUAGES.items()
        if any(contains_term(text, name) for name in names)
    )
