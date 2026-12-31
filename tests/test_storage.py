"""Saved data must survive a damaged or missing file."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402
import fireball  # noqa: E402
import storage  # noqa: E402


@pytest.fixture
def path(tmp_path):
    return tmp_path / "data" / "races.json"


def test_nothing_saved_yet(path):
    assert storage.load_json(path) == {}


@pytest.mark.parametrize("damage", [b'{"1": {"code"', b"", b"\xff\xfe\x00", b"[]"])
def test_damaged_file_is_restored_with_the_latest_save(path, damage):
    storage.save_json(path, {"n": 1})
    storage.save_json(path, {"n": 2})
    path.write_bytes(damage)
    assert storage.load_json(path) == {"n": 2}
    assert path.with_name("races.json.corrupt").read_bytes() == damage
    assert storage.load_json(path) == {"n": 2}


def test_missing_file_is_restored(path):
    storage.save_json(path, {"n": 1})
    path.unlink()
    assert storage.load_json(path) == {"n": 1}


def test_damaged_backup_does_not_matter(path):
    storage.save_json(path, {"n": 1})
    path.with_name("races.json.bak").write_text("junk")
    assert storage.load_json(path) == {"n": 1}


def test_both_damaged_keeps_the_evidence(path):
    storage.save_json(path, {"n": 1})
    path.write_text("junk")
    path.with_name("races.json.bak").write_text("junk2")
    assert storage.load_json(path) == {}
    storage.save_json(path, {"n": 9})
    assert path.with_name("races.json.corrupt").read_text() == "junk"
    assert path.with_name("races.json.bak.corrupt").read_text() == "junk2"


def test_temporary_read_error_does_not_wipe_races(path, monkeypatch):
    monkeypatch.setattr(bot, "DATA_PATH", path)
    storage.save_json(path, {"1": {"code": "A"}})

    def fail(*a, **kw):
        raise PermissionError("disk trouble")

    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", fail)
        with pytest.raises(PermissionError):
            bot.save_race(2, {"code": "B"})
    assert storage.load_json(path) == {"1": {"code": "A"}}


def test_duck_races_use_the_backup(path, monkeypatch):
    monkeypatch.setattr(bot, "DATA_PATH", path)
    bot.save_race(1, {"code": "A"})
    path.write_text("junk")
    bot.save_race(2, {"code": "B"})
    assert bot.get_race(1) == {"code": "A"}
    assert bot.get_race(2) == {"code": "B"}


def test_fireball_uses_the_backup(path):
    store = fireball.Store(path)
    store.data["boards"]["b1"] = {"x": 1}
    store.save()
    path.write_text("junk")
    assert fireball.Store(path).data["boards"] == {"b1": {"x": 1}}
