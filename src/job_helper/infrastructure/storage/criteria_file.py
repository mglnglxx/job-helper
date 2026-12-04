from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any, Literal, get_type_hints

import yaml

from job_helper.domain.criteria import Criteria, TrustSignal
from job_helper.domain.job_offer import Modality, Seniority
from job_helper.shared.errors import DomainError

CriteriaFileReason = Literal[
    "not_found",
    "unreadable",
    "invalid_yaml",
    "missing",
    "wrong_type",
    "unknown_key",
    "unknown_value",
]

# UNKNOWN describe ofertas cuya modalidad no se conoce; no se puede pedir.
_REQUESTABLE_MODALITIES = frozenset(
    modality.value for modality in Modality if modality is not Modality.UNKNOWN
)
_TRUST_SIGNALS = frozenset(signal.value for signal in TrustSignal)
_SENIORITIES = frozenset(level.value for level in Seniority)


class CriteriaFileError(Exception):
    # El mensaje no lleva valores del fichero: solo la ruta, la clave y el motivo.
    def __init__(
        self,
        *,
        path: Path,
        field: str | None,
        reason: CriteriaFileReason,
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        details = [f"motivo: {reason}"]
        if field is not None:
            details.insert(0, f"campo: {field}")
        if line is not None and column is not None:
            details.append(f"línea {line}, columna {column}")
        super().__init__(
            f"No se pueden cargar los criterios de {path} ({', '.join(details)})."
        )
        self.path = path
        self.field = field
        self.reason = reason


def load_criteria(path: str | Path = "criteria.yaml") -> Criteria:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise CriteriaFileError(path=path, field=None, reason="not_found") from error
    except UnicodeDecodeError as error:
        raise CriteriaFileError(path=path, field=None, reason="invalid_yaml") from error
    except OSError as error:
        raise CriteriaFileError(path=path, field=None, reason="unreadable") from error

    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        # El texto de PyYAML puede citar un trozo del fichero: solo se usa la posición.
        mark = getattr(error, "problem_mark", None)
        raise CriteriaFileError(
            path=path,
            field=None,
            reason="invalid_yaml",
            line=mark.line + 1 if mark is not None else None,
            column=mark.column + 1 if mark is not None else None,
        ) from error

    if not isinstance(document, dict):
        raise CriteriaFileError(path=path, field=None, reason="wrong_type")

    try:
        return _build_section(Criteria, document, path, prefix="")
    except DomainError as error:
        error.add_note(f"Fichero de criterios: {path}")
        raise


def _build_section(
    section: type, mapping: dict[Any, Any], path: Path, prefix: str
) -> Any:
    hints = get_type_hints(section)
    names = [field.name for field in fields(section)]
    for name in names:
        if name not in mapping:
            raise CriteriaFileError(path=path, field=prefix + name, reason="missing")
    for key in mapping:
        if key not in names:
            raise CriteriaFileError(
                path=path, field=f"{prefix}{key}", reason="unknown_key"
            )
    values = {
        name: _convert(hints[name], mapping[name], path, prefix + name)
        for name in names
    }
    return section(**values)


def _convert(hint: Any, value: Any, path: Path, field: str) -> Any:
    if is_dataclass(hint):
        if not isinstance(value, dict):
            raise CriteriaFileError(path=path, field=field, reason="wrong_type")
        return _build_section(hint, value, path, prefix=f"{field}.")
    if hint is int or hint is bool:
        # type() y no isinstance(): bool es subclase de int y no se convierte.
        if type(value) is not hint:
            raise CriteriaFileError(path=path, field=field, reason="wrong_type")
        return value
    if hint == tuple[str, ...]:
        return _texts(value, path, field)
    if hint == tuple[Modality, ...]:
        texts = _texts([value] if isinstance(value, str) else value, path, field)
        _require_known(texts, _REQUESTABLE_MODALITIES, path, field)
        return tuple(Modality(text) for text in texts)
    if hint == tuple[TrustSignal, ...]:
        texts = _texts(value, path, field)
        _require_known(texts, _TRUST_SIGNALS, path, field)
        return tuple(TrustSignal(text) for text in texts)
    if hint is Seniority:
        if not isinstance(value, str):
            raise CriteriaFileError(path=path, field=field, reason="wrong_type")
        _require_known((value,), _SENIORITIES, path, field)
        return Seniority(value)
    raise TypeError(f"Tipo de campo sin lectura desde YAML: {field}")


def _texts(value: Any, path: Path, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CriteriaFileError(path=path, field=field, reason="wrong_type")
    return tuple(value)


def _require_known(
    texts: tuple[str, ...], known: frozenset[str], path: Path, field: str
) -> None:
    if any(text not in known for text in texts):
        raise CriteriaFileError(path=path, field=field, reason="unknown_value")
