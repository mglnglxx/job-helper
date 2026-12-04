from job_helper.domain.profile_terms import (
    LEARNING_HEADING,
    MASTERED_HEADING,
    extract_stack_terms,
)

PROFILE = f"""# Perfil

## Stack

{MASTERED_HEADING}

Python, FastAPI, pytest y Git.

{LEARNING_HEADING}

Go y Kafka.

## Otra cosa

Texto, con comas y más.
"""


def test_extract_stack_terms_splits_mastered_and_learning():
    terms = extract_stack_terms(PROFILE)
    assert terms.mastered == ("Python", "FastAPI", "pytest", "Git")
    assert terms.learning == ("Go", "Kafka")


def test_extract_stack_terms_without_sections_gives_none():
    terms = extract_stack_terms("# Perfil\n\nSolo texto libre.\n")
    assert terms.mastered == ()
    assert terms.learning == ()


def test_extract_stack_terms_with_only_one_section():
    terms = extract_stack_terms(f"{MASTERED_HEADING}\n\nPython y Git.\n")
    assert terms.mastered == ("Python", "Git")
    assert terms.learning == ()


def test_extract_stack_terms_section_ends_at_next_heading():
    terms = extract_stack_terms(f"{LEARNING_HEADING}\nGo\n## Otro\nRust\n")
    assert terms.learning == ("Go",)


def test_extract_stack_terms_joins_wrapped_lines():
    terms = extract_stack_terms(f"{MASTERED_HEADING}\nPython,\nGit y SQL.\n")
    assert terms.mastered == ("Python", "Git", "SQL")
