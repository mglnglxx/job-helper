import pytest

from job_helper.infrastructure.storage.profile_file import (
    ProfileFile,
    ProfileFileError,
)

MARKER = "MARCA-PRIVADA-7Q"


def test_read_profile_returns_utf8_text(tmp_path):
    path = tmp_path / "profile.md"
    path.write_text("Ingeniera de datos, Málaga ñ", encoding="utf-8")

    assert ProfileFile(path).read_profile() == "Ingeniera de datos, Málaga ñ"


def test_missing_profile_is_not_found(tmp_path):
    path = tmp_path / "otro" / "profile.md"

    with pytest.raises(ProfileFileError) as raised:
        ProfileFile(path).read_profile()

    assert raised.value.reason == "not_found"
    assert raised.value.path == path
    assert isinstance(raised.value.__cause__, FileNotFoundError)


def test_unreadable_profile_is_unreadable(tmp_path):
    path = tmp_path / "profile.md"
    path.mkdir()

    with pytest.raises(ProfileFileError) as raised:
        ProfileFile(path).read_profile()

    assert raised.value.reason == "unreadable"
    assert isinstance(raised.value.__cause__, OSError)


def test_undecodable_profile_is_unreadable_without_its_text(tmp_path):
    path = tmp_path / "profile.md"
    path.write_bytes(MARKER.encode() + b"\xff\xfe\xfa")

    with pytest.raises(ProfileFileError) as raised:
        ProfileFile(path).read_profile()

    assert raised.value.reason == "unreadable"
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert MARKER not in str(raised.value)
    assert str(path) in str(raised.value)
