import ctypes
import errno
import fcntl
import os
import re
import shutil
import stat
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from job_helper.application.ports import PublishedCv
from job_helper.domain.application_cv import AdaptedCv, is_valid_cv_offer_id
from job_helper.domain.errors import fail

_HTML_NAME = "cv.html"
_PDF_NAME = "cv.pdf"
_CV_FILES = {_HTML_NAME, _PDF_NAME}
_PAIR_NAME = "pair"
_PROFILE_NAME = "chrome-profile"
_LEGACY_STAGE_NAME = re.compile(r"\.cv-[a-z0-9_]{8}")
_RENAME_SWAP = 0x00000002


class CvPublicationError(Exception):
    def __init__(self, *, cleanup_pending: bool = False) -> None:
        super().__init__("No se pudieron publicar el HTML y el PDF del CV.")
        self.reason = "publication_failed"
        self.cleanup_pending = cleanup_pending


def _directory_exists(path: Path, *, private: bool = False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        raise CvPublicationError()
    if private and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise CvPublicationError()
    return True


def _make_directory(path: Path, *, parents: bool = False) -> None:
    path.mkdir(mode=0o700, parents=parents, exist_ok=True)
    if not _directory_exists(path):
        raise CvPublicationError()


def _validate_legacy_stage(path: Path) -> None:
    if not _directory_exists(path, private=True):
        raise CvPublicationError()
    names = _CV_FILES | {"previous.html"}
    for entry in path.iterdir():
        if entry.name not in names or not entry.is_file(follow_symlinks=False):
            raise CvPublicationError()


def _cv_directory_exists(path: Path, *, allow_legacy_stage: bool = True) -> bool:
    if not _directory_exists(path):
        return False
    for entry in path.iterdir():
        if allow_legacy_stage and _LEGACY_STAGE_NAME.fullmatch(entry.name):
            _validate_legacy_stage(entry)
        elif entry.name not in _CV_FILES or not entry.is_file(follow_symlinks=False):
            raise CvPublicationError()
    return True


def _remove_pending_stage(stage: Path) -> None:
    if not _directory_exists(stage, private=True):
        return
    for entry in stage.iterdir():
        if entry.name == _PAIR_NAME and _cv_directory_exists(entry):
            continue
        if entry.name == _PROFILE_NAME and _directory_exists(entry, private=True):
            continue
        raise CvPublicationError()
    shutil.rmtree(stage)


def _swap_directories(source: Path, destination: Path) -> None:
    if sys.platform != "darwin":
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(source), os.fsencode(destination), _RENAME_SWAP):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


class ApplicationCvFiles:
    def __init__(
        self,
        *,
        root: Path,
        render_html: Callable[[AdaptedCv], str],
        print_pdf: Callable[[Path, Path, Path], None],
    ) -> None:
        self._root = root
        self._render_html = render_html
        self._print_pdf = print_pdf

    def publish_cv(self, linkedin_id: str, cv: AdaptedCv) -> PublishedCv:
        if not is_valid_cv_offer_id(linkedin_id):
            fail("application_cv.linkedin_id", "invalid_offer_id")
        published = None
        cleanup_pending = False
        try:
            _make_directory(self._root.parent, parents=True)
            _make_directory(self._root)
            directory_fd = os.open(
                self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            )
            try:
                # El bloqueo sigue vigente aunque cambie el directorio de una oferta.
                fcntl.flock(directory_fd, fcntl.LOCK_EX)
                published = self._publish_cv(linkedin_id, cv)
            except CvPublicationError as error:
                cleanup_pending = error.cleanup_pending
            finally:
                os.close(directory_fd)
        except Exception:  # noqa: BLE001 - los fallos pueden contener rutas o texto del CV
            cleanup_pending |= published is not None
        if published is not None:
            return (
                replace(published, cleanup_pending=True)
                if cleanup_pending
                else published
            )
        raise CvPublicationError(cleanup_pending=cleanup_pending) from None

    def _publish_cv(self, linkedin_id: str, cv: AdaptedCv) -> PublishedCv:
        destination = self._root / linkedin_id
        _cv_directory_exists(destination)
        stage = self._root / f".cv-{linkedin_id}"
        try:
            _remove_pending_stage(stage)
        except Exception:  # noqa: BLE001 - el aviso de limpieza solo expone un motivo fijo
            raise CvPublicationError(cleanup_pending=True) from None

        stage.mkdir(mode=0o700)
        pair = stage / _PAIR_NAME
        profile = stage / _PROFILE_NAME
        staged_html = pair / _HTML_NAME
        staged_pdf = pair / _PDF_NAME
        cleanup_pending = False
        try:
            pair.mkdir(mode=0o700)
            profile.mkdir(mode=0o700)
            html = self._render_html(cv)
            with os.fdopen(
                os.open(staged_html, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                "w",
                encoding="utf-8",
            ) as output:
                output.write(html)
            self._print_pdf(staged_html, staged_pdf, profile)
            if not (
                _cv_directory_exists(pair, allow_legacy_stage=False)
                and staged_html.is_file(follow_symlinks=False)
                and staged_pdf.is_file(follow_symlinks=False)
                and staged_pdf.stat().st_size
            ):
                raise CvPublicationError()
            staged_html.chmod(0o600)
            staged_pdf.chmod(0o600)

            if _cv_directory_exists(destination):
                _swap_directories(pair, destination)
            else:
                os.rename(pair, destination)
        except Exception:  # noqa: BLE001 - la publicación solo expone motivos fijos
            published = False
        else:
            published = True
        finally:
            try:
                shutil.rmtree(stage)
            except Exception:  # noqa: BLE001 - el aviso no revierte un par ya publicado
                cleanup_pending = True

        if not published:
            raise CvPublicationError(cleanup_pending=cleanup_pending) from None
        return PublishedCv(html, destination / _PDF_NAME, cleanup_pending)
