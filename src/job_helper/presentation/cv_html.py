from html import escape
from pathlib import Path
from typing import Protocol


class CvPosition(Protocol):
    @property
    def title(self) -> str: ...
    @property
    def company(self) -> str: ...
    @property
    def location(self) -> str: ...
    @property
    def years(self) -> str: ...
    @property
    def context(self) -> str: ...
    @property
    def achievements(self) -> tuple[str, ...]: ...


class CvSkillPoint(Protocol):
    @property
    def category(self) -> str: ...
    @property
    def text(self) -> str: ...


class CvDocument(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def headline(self) -> str: ...
    @property
    def contact(self) -> str: ...
    @property
    def summary(self) -> tuple[str, ...]: ...
    @property
    def experience(self) -> tuple[CvPosition, ...]: ...
    @property
    def skills(self) -> tuple[CvSkillPoint, ...]: ...
    @property
    def education_and_languages(self) -> tuple[str, ...]: ...


_DOCUMENT_START = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>CV</title>
<style>
  @page { size: A4; margin: 16mm 18mm; }
  body { margin: 0; color: #202426; background: #fff;
         font: 1rem/1.45 system-ui, sans-serif; }
  main { max-width: 46rem; margin: auto; padding: 2rem clamp(1rem, 5vw, 2.5rem);
         overflow-wrap: anywhere; }
  h1, h2, h3, p { margin: 0; }
  h1 { font-size: 2.25em; line-height: 1.15; }
  .headline { margin-top: .35em; font-size: 1.25em; }
  .contact { margin-top: .4em; }
  section { margin-top: 1.5em; }
  h2 { color: #155e63; font-size: 1.2em; }
  h3 { font-size: 1.05em; }
  h2, h3, .position-details { break-after: avoid; }
  article { margin-top: .75em; }
  .context { margin-top: .35em; white-space: pre-line; }
  ul { margin: .35em 0 0; padding-inline-start: 1.25em; }
  li { margin-bottom: .15em; break-inside: avoid; }
  @media print {
    body { font-size: 10.5pt; }
    main { max-width: none; padding: 0; }
  }
</style>
</head>
<body>
<main>
"""


def _points_html(points: tuple[str, ...]) -> str:
    return "<ul>" + "".join(f"<li>{escape(point)}</li>" for point in points) + "</ul>"


def _position_html(position: CvPosition) -> str:
    details = f"{position.company} ({position.location}) · {position.years}"
    return (
        f"<article><h3>{escape(position.title)}</h3>"
        f'<p class="position-details">{escape(details)}</p>'
        f'<p class="context">{escape(position.context)}</p>'
        f"{_points_html(position.achievements)}</article>"
    )


def render_cv_html(cv: CvDocument) -> str:
    experience = "".join(_position_html(position) for position in cv.experience)
    skills_by_category: dict[str, list[str]] = {}
    for point in cv.skills:
        skills_by_category.setdefault(point.category, []).append(point.text)
    skills = "".join(
        f"<li><strong>{escape(category)}</strong> · {escape(', '.join(points))}</li>"
        for category, points in skills_by_category.items()
    )
    return (
        f"{_DOCUMENT_START}"
        f"<header><h1>{escape(cv.name)}</h1>"
        f'<p class="headline">{escape(cv.headline)}</p>'
        f'<p class="contact">{escape(cv.contact)}</p></header>'
        f'<section><h2 lang="en">Professional Summary</h2>'
        f"{_points_html(cv.summary)}</section>"
        f'<section><h2 lang="en">Professional Experience</h2>{experience}</section>'
        f'<section><h2 lang="en">Skills</h2><ul>{skills}</ul></section>'
        f'<section><h2 lang="en">Education &amp; Languages</h2>'
        f"{_points_html(cv.education_and_languages)}</section>"
        "</main></body></html>"
    )


CV_CLEANUP_PENDING_TEXT = (
    "cleanup_pending: Quedan archivos temporales del CV pendientes de eliminar. "
    "Se volverá a intentar al generar el CV para esta oferta."
)


class ApplicationCvPreview:
    def __init__(
        self, html: str, pdf_path: Path, *, cleanup_pending: bool = False
    ) -> None:
        self._html = html
        self._pdf_path = pdf_path
        self._cleanup_pending = cleanup_pending

    def _repr_html_(self) -> str:
        warning = (
            f'<p role="status">{escape(CV_CLEANUP_PENDING_TEXT)}</p>'
            if self._cleanup_pending
            else ""
        )
        return (
            f"<p>PDF guardado en <code>{escape(str(self._pdf_path))}</code></p>"
            f"{warning}"
            '<iframe title="Vista previa del CV" sandbox '
            'style="width:100%;height:34rem;border:0" '
            f'srcdoc="{escape(self._html)}"></iframe>'
        )
