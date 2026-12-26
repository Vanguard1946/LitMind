"""Check the physical recycle bin in isolated libraries, including interrupted moves."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend import recycle
from backend.integrity import verify_backup
from backend.library import ROOT, Conflict, Library
from backend.models import Metadata
from backend.operations import Destroy, Selection
from tests.legacy_backup import make_backup as legacy_backup
from tests.test_management import selected
from tests.test_reliability import prepared
from tests.test_translations import translation
from tests.test_workflow import client


def files(root):
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def pick(lib, pid):
    return Selection(**selected(lib, pid))


def test_both_languages_backup_restore_and_permanent_delete(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    lib.ingest(path=translation(lib.inbox / "翻译"), target=pid, translation=True)
    sources = files(lib.pdfs)
    assert len(sources) == 6
    item = pick(lib, pid)
    with pytest.raises(Conflict):
        lib.purge(Destroy(**item.model_dump(), confirm_id=pid))
    lib.recycle(item)
    trash = lib.trash / pid
    assert files(trash) == sources and not list(lib.pdfs.iterdir())
    name = legacy_backup(lib)
    archive = lib.base / "05_备份" / name
    manifest = verify_backup(archive)
    assert {f"08_回收站/{pid}/{rel.as_posix()}" for rel in sources} == set(
        manifest["files"]
    ) - {"03_数据库/library.db"}
    with client(tmp_path) as c:
        preview = c.post("/api/backups/verify", params={"name": name}).json()
        assert preview["trash"] == 1 and preview["blocked"]
        assert preview["checked"] == len(sources)
        assert files(trash) == sources
    # A different, unregistered file in either location must survive a purge.
    same = lib.pdfs / "paper.pdf"
    same.write_bytes(b"replacement")
    extra = trash / "manual.txt"
    extra.write_bytes(b"unmanaged")
    lib.purge(Destroy(id=pid, version=item.version + 1, confirm_id=pid))
    assert files(trash) == {Path("manual.txt"): b"unmanaged"}
    assert same.read_bytes() == b"replacement" and not lib.trash_list()
    assert verify_backup(archive) == manifest


def test_conflicts_never_overwrite_or_partially_recycle(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    item = pick(lib, pid)
    old = files(lib.pdfs)
    collision = lib.trash / pid / lib.md(pid).relative_to(lib.pdfs)
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b"different")
    with pytest.raises(Conflict, match="同名"):
        lib.recycle(item)
    assert files(lib.pdfs) == old and collision.read_bytes() == b"different"
    collision.unlink()
    lib.recycle(item)
    replace = lib.pdfs / "paper.pdf"
    replace.write_bytes(b"manually added")
    restore = Selection(id=pid, version=item.version + 1)
    with pytest.raises(Conflict, match="同名"):
        lib.recycle(restore, restore=True)
    assert replace.read_bytes() == b"manually added" and files(lib.trash / pid) == old
    replace.unlink()
    lib.recycle(restore, restore=True)
    assert files(lib.pdfs) == old
    lib.md(pid).write_bytes(b"modified")
    with pytest.raises(Conflict, match="附件缺失或内容已变化"):
        lib.recycle(pick(lib, pid))
    assert not lib.trash_list()


@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("phase", ["first_file", "committed"])
def test_interrupted_move_reopens_consistently(tmp_path, restore, phase):
    lib, pid, _ = prepared(tmp_path)
    originals = files(lib.pdfs)
    if restore:
        lib.recycle(pick(lib, pid))
    script = """
import os
from backend import recycle
from backend.library import Library
from backend.operations import Selection
lib=Library()
restore=os.environ['DIRECTION']=='restore'
move=recycle.move_file
def interrupt(*args):
    move(*args)
    os._exit(75)
if os.environ['PHASE']=='first_file':
    recycle.move_file=interrupt
else:
    recycle.finish_move=lambda lib: os._exit(75)
lib.recycle(Selection(id='L000001',version=3 if restore else 2),restore)
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        timeout=20,
        check=False,
        env=dict(
            os.environ,
            LITMIND_HOME=str(tmp_path),
            PHASE=phase,
            DIRECTION="restore" if restore else "trash",
        ),
    )
    assert proc.returncode == 75
    marker = lib.db.parent / recycle.JOURNAL
    assert marker.exists()
    reopened = Library(tmp_path)
    assert not marker.exists()
    in_trash = restore != (phase == "committed")
    assert bool(reopened.trash_list()) == in_trash
    assert files(reopened.trash / pid) == (originals if in_trash else {})
    assert files(reopened.pdfs) == ({} if in_trash else originals)
    assert verify_backup(reopened.base / "05_备份" / reopened.backup())["complete"]


def test_old_trash_only_migrates_verified_files(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    active = lib.ingest(meta=Metadata(title="保留"))["paper"]["id"]
    before = files(lib.pdfs)
    with lib.session(True) as c:
        c.execute("alter table papers drop column in_bin")
        c.execute("update papers set trashed_at='old' where id=1")
        c.execute("pragma user_version=6")
    upgraded = Library(tmp_path)
    assert not list(upgraded.pdfs.iterdir())
    assert files(upgraded.trash / pid) == before
    assert upgraded.get(active)["meta"]["title"] == "保留"
    assert not upgraded.trash_list()[0]["blocked"]
    upgraded.recycle(Selection(id=pid, version=2), restore=True)
    assert files(upgraded.pdfs) == before


def test_legacy_missing_files_do_not_permit_purge_from_active_storage(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    lib.md(pid).unlink()
    pdf = lib.pdf(pid)
    with lib.session(True) as c:
        c.execute("update papers set trashed_at='old' where id=1")
    upgraded = Library(tmp_path)
    assert upgraded.trash_list()[0]["blocked"]
    with pytest.raises(Conflict):
        upgraded.purge(Destroy(id=pid, version=2, confirm_id=pid))
    assert pdf.exists()
    upgraded.recycle(Selection(id=pid, version=2), restore=True)
    assert upgraded.get(pid)["has_pdf"] and not upgraded.get(pid)["has_md"]
