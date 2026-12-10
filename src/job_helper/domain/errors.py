from types import MappingProxyType
from typing import NamedTuple, NoReturn

from job_helper.shared.errors import DomainError, ErrorKind


class _Reason(NamedTuple):
    kind: ErrorKind
    template: str


# Las plantillas solo reciben la etiqueta: el mensaje no lleva valores de los
# criterios de la persona ni texto de ofertas.
_REASONS = MappingProxyType(
    {
        "sum": _Reason(ErrorKind.VALIDATION, "Los pesos de {label} no suman 100."),
        "unknown": _Reason(
            ErrorKind.VALIDATION, "{label} tiene un valor que el dominio no reconoce."
        ),
        "locked": _Reason(
            ErrorKind.CONFLICT,
            "Hay un bloqueo por freno de emergencia en {label}: la ejecución no "
            "empieza hasta que la persona borre el fichero de bloqueo.",
        ),
        "captcha": _Reason(
            ErrorKind.CONFLICT,
            "La señal captcha paró la ejecución en {label}; queda bloqueada.",
        ),
        "unusual_activity": _Reason(
            ErrorKind.CONFLICT,
            "La señal unusual_activity paró la ejecución en {label}; queda bloqueada.",
        ),
        "session_closed": _Reason(
            ErrorKind.CONFLICT,
            "La señal session_closed paró la ejecución en {label}; queda bloqueada.",
        ),
        "not_tracked": _Reason(
            ErrorKind.NOT_FOUND, "{label} no está en el seguimiento de solicitudes."
        ),
        "backwards": _Reason(
            ErrorKind.CONFLICT, "{label} no puede volver a una etapa anterior."
        ),
        "offer_not_in_memory": _Reason(
            ErrorKind.NOT_FOUND,
            "{label} no está en la memoria de ofertas.",
        ),
        "invalid_offer_id": _Reason(
            ErrorKind.VALIDATION, "El ID de LinkedIn debe contener solo dígitos ASCII."
        ),
        "invalid_response": _Reason(
            ErrorKind.VALIDATION, "Ollama devolvió una adaptación de CV inválida."
        ),
        "invalid_cover_letter": _Reason(
            ErrorKind.VALIDATION, "Ollama devolvió una carta de presentación inválida."
        ),
        "replacement_required": _Reason(
            ErrorKind.CONFLICT, "Confirma el reemplazo de la carta de esta oferta."
        ),
    }
)

_LABELS = frozenset(
    {
        "scoring.rubric",
        "criteria.accepted_languages",
        "run.emergency_stop",
        "application.linkedin_id",
        "application.stage",
        "application_brief.linkedin_id",
        "application_cv.linkedin_id",
        "application_cv.selection",
        "cover_letter.linkedin_id",
        "cover_letter.draft",
    }
)


def domain_error(
    label: str, reason: str, cause: BaseException | None = None
) -> DomainError:
    if label not in _LABELS:
        raise ValueError(f"Etiqueta fuera del catálogo de errores: {label!r}")
    if reason not in _REASONS:
        raise ValueError(f"Razón fuera del catálogo de errores: {reason!r}")
    kind, template = _REASONS[reason]
    entity, _, field = label.partition(".")
    error = DomainError(
        kind=kind,
        code=f"{label}.{reason}",
        message=template.format(label=label),
        entity=entity,
        field=field,
    )
    # Asignar None a __cause__ suprimiría el contexto implícito de la excepción.
    if cause is not None:
        error.__cause__ = cause
    return error


def fail(label: str, reason: str, cause: BaseException | None = None) -> NoReturn:
    raise domain_error(label, reason, cause)
