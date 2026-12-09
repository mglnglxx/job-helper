from pathlib import Path


class ProfileFileError(Exception):
    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(f"No se puede leer el perfil en {path}: {reason}")
        self.path = path
        self.reason = reason


class ProfileFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def read_profile(self) -> str:
        try:
            return self._path.read_text(encoding="utf-8")
        except FileNotFoundError as error:
            raise ProfileFileError(self._path, "not_found") from error
        except OSError as error:
            raise ProfileFileError(self._path, "unreadable") from error
        except UnicodeDecodeError:
            # A decoding error keeps the original bytes of the profile.
            invalid_profile = ProfileFileError(self._path, "unreadable")
        raise invalid_profile from None
