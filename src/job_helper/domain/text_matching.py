import re
import unicodedata


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(unaccented.split())


def contains_term(text: str, term: str) -> bool:
    normalized_term = normalize(term)
    if not normalized_term:
        return False
    # [^\W_] es una letra o un dígito: «PHP» no coincide en «PHPUnit», pero
    # «.NET» sí coincide en «en .NET y SQL».
    pattern = rf"(?<![^\W_]){re.escape(normalized_term)}(?![^\W_])"
    return re.search(pattern, normalize(text)) is not None
