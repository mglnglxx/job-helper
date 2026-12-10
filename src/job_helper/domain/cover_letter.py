import re
import unicodedata
from dataclasses import dataclass

from job_helper.domain.application_cv import (
    CV_LANGUAGES,
    CvLanguage,
    MasterCv,
    digit_quantities,
)
from job_helper.domain.errors import fail

_WORD = re.compile(r"[^\W_]+(?:[’'-][^\W_]+)*")
_EMAIL = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w.-]+\.[a-z]{2,}", re.IGNORECASE)
_URL = re.compile(
    r"(?:\b[a-z][a-z\d+.-]*://|\bwww\.)[^\s<>()]+"
    r"|(?<![\w@])(?:[a-z\d-]+\.)+"
    r"(?:[a-z]{2,63}(?::[0-9]+)?/[^\s<>()]*"
    r"|(?:com|org|net|edu|gov|mil|es|uk|io|dev|ai|co|info|me|app|eu|example)"
    r"(?=$|\s|[,.;!?<>)]))",
    re.IGNORECASE,
)
_LIST = re.compile(
    r"^\s*(?:[-+*•▪◦]\s+|\d+[.)]\s+)|</?(?:ul|ol|li)\b", re.MULTILINE | re.IGNORECASE
)
_CONTRAST = re.compile(
    r"\b(?:no\b[^.!?\n]*\bsino|(?:not|didn['’]t)\b[^.!?\n]*\bbut)\b"
    r"|\b(?:no[.!?]\s+[^.!?\n]*\bsí|not[.!?]\s+[^.!?\n]*\byes)[.!?]",
    re.IGNORECASE,
)
_FORBIDDEN_EXPRESSIONS = re.compile(
    r"\b(?:apasionad[oa]s?|entusiasmad[oa]s?|motivad[oa]s?|din[áa]mic[oa]s?|"
    r"[úu]nic[oa]s?|passionate|excited|thrilled|dynamic|unique|perfect\s+fit|"
    r"les\s+escribo\s+para|quedo\s+a\s+su\s+disposici[óo]n|"
    r"(?:i\s+am|i['’]m)\s+writing\s+to|"
    r"thank\s+you\s+for\s+your\s+consideration)\b",
    re.IGNORECASE,
)
_SPANISH_INFORMAL_ADDRESS = re.compile(r"\b(?:tú|tus?|contigo|ti)\b", re.IGNORECASE)
_ENGLISH_FIRST_PERSON = re.compile(
    r"(?:^|[.!?]\s+)\s*I(?:['’][a-z]+)?\s+[a-z]", re.MULTILINE
)
_SPANISH_FUNCTION_WORDS = frozenset(
    [
        "al",
        "como",
        "con",
        "de",
        "del",
        "desde",
        "donde",
        "durante",
        "el",
        "en",
        "esta",
        "este",
        "la",
        "las",
        "los",
        "más",
        "nuestra",
        "nuestro",
        "para",
        "por",
        "que",
        "sea",
        "sobre",
        "sus",
        "también",
        "un",
        "una",
        "uno",
        "y",
    ]
)
_ENGLISH_FUNCTION_WORDS = frozenset(
    [
        "about",
        "after",
        "and",
        "are",
        "for",
        "from",
        "have",
        "in",
        "into",
        "my",
        "of",
        "our",
        "that",
        "the",
        "their",
        "these",
        "this",
        "to",
        "was",
        "we",
        "were",
        "what",
        "which",
        "will",
        "with",
        "would",
        "your",
    ]
)
_SPANISH_OFFER_WORDS = _SPANISH_FUNCTION_WORDS | frozenset(
    [
        "coordiné",
        "creé",
        "desarrollé",
        "diseñé",
        "lancé",
        "preparé",
        "reduje",
        "trabajé",
    ]
)
_SPANISH_BODY_WORDS = _SPANISH_FUNCTION_WORDS | frozenset(
    [
        "aunque",
        "cómo",
        "cuando",
        "cuánto",
        "ella",
        "ellos",
        "entre",
        "es",
        "está",
        "esto",
        "hacia",
        "hasta",
        "le",
        "les",
        "lo",
        "nos",
        "porque",
        "quien",
        "sin",
        "sino",
        "son",
        "su",
        "usted",
        "ustedes",
    ]
)
_ENGLISH_BODY_WORDS = _ENGLISH_FUNCTION_WORDS | frozenset(
    [
        "as",
        "at",
        "because",
        "been",
        "before",
        "between",
        "both",
        "but",
        "can",
        "could",
        "does",
        "each",
        "had",
        "has",
        "is",
        "shall",
        "should",
        "them",
        "then",
        "through",
        "under",
        "us",
        "when",
        "while",
        "without",
        "you",
    ]
)
_QUOTED_TITLE = re.compile(
    r'«[^»]*»|“[^”]*”|"[^"]*"' r"|‘.*?’(?!\w)|(?<!\w)'.*?'(?!\w)", re.DOTALL
)
_BODY_SENTENCE = re.compile(r"[.!?;]+[\"'”’»)*_`]*(?=\s|$)|\n+")
_BODY_CLAUSE_START = r"(?:^|[,:])\s*[\"'“‘«(*_`]*"
_ENGLISH_ACTION = (
    r"[a-z]{3,}ed|began|bring|brought|build|built|care|contribute|create|design|"
    r"develop|do|found|gave|get|give|had|have|help|hope|keep|kept|lead|led|like|look|"
    r"made|make|plan|ran|run|seek|sent|set|share|show|take|took|use|want|went|won|"
    r"work|write|wrote"
)
_ENGLISH_BODY_CLAUSE = re.compile(
    rf"{_BODY_CLAUSE_START}(?:I|[Ww]e)(?:"
    r"(?:\s+(?:am|are)|['’](?:m|re))\s+"
    r"(?:[a-z]{2,}ing|(?:able|ready)\s+to|interested\s+in|(?:a|an)\s+[a-z]+)"
    r"|(?:['’](?:d|ll|ve))?\s+(?:(?:also|already|currently|recently)\s+)?"
    rf"(?:(?:can|could|will|would|should|did|didn['’]t)\s+)?(?:{_ENGLISH_ACTION})"
    r")\b"
)
_SPANISH_ACTION_STEM = r"adapt|aport|colabor|coordin|desarroll|diseñ|integr|lider|mejor|prepar|revis|trabaj|us"
# An accented ending alone can belong to a name. Look for a following complement.
_SPANISH_PAST_TENSE = (
    r"[a-záéíóúüñ]{2,}[éí]"
    r"(?=\s+(?-i:(?:el|la|los|las|un|una)\s+[a-záéíóúüñ]+|[a-záéíóúüñ]{4,})\b)"
)
_SPANISH_BODY_CLAUSE = re.compile(
    rf"{_BODY_CLAUSE_START}(?:(?:yo|me|nos|le|les|lo|la|los|las|ya|también|no)\s+)*"
    r"(?:"
    r"[a-záéíóúüñ]+(?:[aei]ré|[gq]ué|[bcjñz]é|[ei]é|nté|[aun]brí|[cr]ibí|ndí|rtí|stí|uní|duje)"
    rf"|{_SPANISH_PAST_TENSE}|(?:{_SPANISH_ACTION_STEM})(?:é|amos)|yo\s+(?:{_SPANISH_ACTION_STEM})o"
    r"|abrí|asumí|construí|dije|doy|fui|hago|hice|leí|mantuve|pongo|podría|puedo|pude|puse|"
    r"quiero|quisiera|quise|sé|soy\s+(?-i:[a-záéíóúüñ]+)|tengo|traje|tuve|uní|vengo|vine|voy\s+a"
    r"|(?:me|nos)\s+(?:interesa|gustaría)"
    r"|h(?:e|emos)\s+[a-záéíóúüñ]+(?:ado|ido|cho|to)"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True, repr=False)
class CoverLetterDraft:
    language: CvLanguage
    greeting: str
    paragraphs: tuple[str, ...]


def cover_letter_greetings(company: str) -> dict[CvLanguage, str]:
    return {"es": f"Hola, equipo de {company}", "en": f"Dear {company} team"}


def redact_cover_letter_source(text: str) -> str:
    return _URL.sub("", _EMAIL.sub("", text))


def master_cv_letter_context(master: MasterCv) -> str:
    lines = [master.headline, *master.summary]
    for role in master.experience:
        lines.extend(
            (
                f"{role.title} · {role.company} · {role.location} · {role.years}",
                role.context,
                *role.achievements,
            )
        )
    for category in master.skills:
        lines.extend((category.name, *category.points))
    lines.extend(master.education_and_languages)
    if master.contact:
        lines = [line.replace(master.contact, "") for line in lines]
    return redact_cover_letter_source("\n".join(filter(None, lines)))


def detect_offer_language(text: str) -> CvLanguage | None:
    normalized = unicodedata.normalize("NFC", text)
    words = frozenset(_WORD.findall(normalized.casefold()))
    spanish = len(words & _SPANISH_OFFER_WORDS)
    english = len(words & _ENGLISH_FUNCTION_WORDS) + len(
        _ENGLISH_FIRST_PERSON.findall(normalized)
    )
    return _language_from_scores(spanish, english)


def _assess_body_language(body: str) -> tuple[bool, CvLanguage | None]:
    normalized = unicodedata.normalize("NFC", body)
    unquoted_body = "\n\n".join(
        _QUOTED_TITLE.sub(" ", paragraph) for paragraph in normalized.split("\n\n")
    )
    sentences = _BODY_SENTENCE.split(unquoted_body)
    scores = []
    for clause, function_words in (
        (_SPANISH_BODY_CLAUSE, _SPANISH_BODY_WORDS),
        (_ENGLISH_BODY_CLAUSE, _ENGLISH_BODY_WORDS),
    ):
        # Standalone names and titles contribute no language evidence.
        prose = [sentence for sentence in sentences if clause.search(sentence)]
        words = {
            word.casefold() for word in _WORD.findall(" ".join(prose)) if word.islower()
        }
        scores.append(len(prose) + len(words & function_words))

    spanish, english = scores
    return bool(spanish or english), _language_from_scores(spanish, english)


def _language_from_scores(spanish: int, english: int) -> CvLanguage | None:
    if spanish >= 3 and spanish - english >= 2:
        return "es"
    if english >= 3 and english - spanish >= 2:
        return "en"
    return None


def validate_cover_letter(
    draft: CoverLetterDraft,
    *,
    company: str,
    offer: str,
    cv: str,
    profile: str,
    signature: str,
) -> tuple[str, ...]:
    language = draft.language
    paragraphs = draft.paragraphs
    if (
        language not in CV_LANGUAGES
        or draft.greeting != cover_letter_greetings(company)[language]
        or len(draft.greeting.splitlines()) != 1
        or "—" in draft.greeting
        or not isinstance(paragraphs, tuple)
        or len(paragraphs) not in (3, 4)
        or any(
            not isinstance(paragraph, str)
            or not paragraph.strip()
            or any(not line.strip() for line in paragraph.strip().splitlines())
            for paragraph in paragraphs
        )
        or not signature.strip()
        or len(signature.splitlines()) != 1
        or "—" in signature
    ):
        fail("cover_letter.draft", "invalid_cover_letter")

    body = "\n".join("\n\n".join(paragraphs).splitlines())
    letter = render_cover_letter(draft, signature)
    body_without_list_markers = _LIST.sub("", body)
    letter_without_list_markers = (
        f"{draft.greeting}\n{body_without_list_markers}\n{signature}"
    )
    offer_language = detect_offer_language(offer)
    has_prose, body_language = _assess_body_language(body_without_list_markers)
    languages_match = (
        body_language in (None, language)
        if offer_language is None
        else body_language == offer_language == language
    )
    if (
        len(_WORD.findall(letter)) > 250
        or _EMAIL.search(letter)
        or _URL.search(letter)
        or not has_prose
        or not languages_match
        or not (
            digit_quantities(letter_without_list_markers).keys()
            <= digit_quantities(f"{cv}\n{profile}").keys()
        )
    ):
        fail("cover_letter.draft", "invalid_cover_letter")
    return _style_corrections(body, language)


def _style_corrections(body: str, language: CvLanguage) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFC", body)
    informal = (
        _SPANISH_INFORMAL_ADDRESS.finditer(normalized) if language == "es" else ()
    )
    expressions = (
        " ".join(match.group().split())
        for match in (*_FORBIDDEN_EXPRESSIONS.finditer(normalized), *informal)
    )
    structural_issues = (
        reason
        for reason, found in (
            ("— (em dash)", "—" in body),
            ("mirrored contrast", _CONTRAST.search(normalized)),
            ("list formatting", _LIST.search(normalized)),
        )
        if found
    )
    return tuple(dict.fromkeys((*expressions, *structural_issues)))


def render_cover_letter(draft: CoverLetterDraft, signature: str) -> str:
    return (
        "\n\n".join(
            (
                draft.greeting,
                *(paragraph.strip() for paragraph in draft.paragraphs),
                signature,
            )
        )
        + "\n"
    )
