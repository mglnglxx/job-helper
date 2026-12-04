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
    }
)

_LABELS = frozenset({"scoring.rubric", "criteria.accepted_languages"})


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
