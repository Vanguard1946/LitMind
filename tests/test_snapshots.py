"""Regression tests for offline opening and database-only recovery."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from backend import recovery, workspace
from backend.integrity import DATABASE, MANIFEST, verify_backup
from backend.library import ROOT, Conflict, Library
from backend.models import Edit, Metadata, Reflection
from backend.operations import Destroy, Selection
from backend.web import build_app
from tests.legacy_backup import make_backup as legacy
from tests.test_recycle import files, pick
from tests.test_reliability import prepared
from tests.test_translations import translation


def request(lib, path):
    view = recovery.preview(lib, path)
    return recovery.Recover(file=path.name, digest=view["digest"], confirmed=True)


def note(lib, pid, text):
    return lib.reflect(
        Reflection(category="科学问题", status="未解决", text=text, papers=[pid])
    )["id"]


def add(lib, title):
    return lib.ingest(meta=Metadata(title=title))["paper"]["id"]


def test_no_implicit_creation_or_fallback(tmp_path):
    home = tmp_path / "lost"
    with pytest.raises(ValueError):
        Library(home)
    assert not home.exists()
    lib = Library.create(home)
    with pytest.raises(ValueError):
        Library.create(home)
    with pytest.raises(ValueError):
        Library.create(lib.inbox / "nested")
    lib.db.rename(home / "saved")
    with pytest.raises(ValueError):
        add(lib, "not created")
    with pytest.raises(ValueError):
        Library(home)
    assert not lib.db.exists()
    recovery.pointer(home).write_text("bad", encoding="utf8")
    with pytest.raises(ValueError):
        Library(home)


def test_startup_select_persist_and_offline(tmp_path, monkeypatch):
    config = workspace.settings()
    source = Library.create(tmp_path / "source")
    name = source.backup()
    app = build_app()
    with TestClient(app, base_url="http://localhost", headers={"X-LitMind": "1"}) as c:
        assert c.get("/api/library").json()["error"]
        c.headers["X-LitMind-Generation"] = "setup"
        r = c.post(
            "/api/library/verify",
            files={"file": (name, (source.base / "05_备份" / name).read_bytes())},
        )
        assert r.json()["format"] == 2 and not config.exists()
        target = tmp_path / "missing"
        item = {"home": str(target), "confirmed": True}
        assert c.post("/api/library", json=item).status_code == 422
        assert not target.exists() and not config.exists()
        r = c.post("/api/library", json=item | {"create": True})
        assert r.is_success, r.text
        c.headers["X-LitMind-Generation"] = r.headers["X-LitMind-Generation"]
        with pytest.raises(Conflict):
            Library()
        monkeypatch.delenv("LITMIND_HOME")
        old = Library()
        assert old.base == target
        assert c.post(
            "/api/library", json={"home": str(source.base), "confirmed": True}
        ).is_success
        assert c.post("/api/papers", json={"title": "stale"}).status_code == 409
        with pytest.raises(Conflict):
            add(old, "old")
        with pytest.raises(Conflict):
            add(source, "stale")
        assert Library().base == source.base


def test_high_watermark_and_stale_preview(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    path = lib.base / "05_备份" / lib.backup()
    with ZipFile(path) as z:
        assert set(z.namelist()) == {MANIFEST, DATABASE}
    assert verify_backup(path)["scope"] == "database"
    stale = request(lib, path)
    assert add(lib, "later") == "L000002"
    assert note(lib, pid, "later") == 1
    with pytest.raises(Conflict):
        recovery.restore(lib, stale)
    assert not list(path.parent.glob("*BeforeRestore*"))
    before = files(lib.pdfs)
    for n in (3, 4):
        old = lib
        result = recovery.restore(lib, request(lib, path))
        assert verify_backup(path.parent / result["before"])["papers"] == 2
        with pytest.raises(Conflict):
            old.update(pid, Edit(version=2, discussion="stale"))
        lib = Library(tmp_path)
        assert lib.get(pid)["personal"]["notes"] == "保留笔记"
        assert add(lib, "new") == f"L{n:06}"
        assert note(lib, pid, "new") == n - 1
        assert files(lib.pdfs) == before


def test_conflicting_paths_and_purged_records(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    lib.ingest(path=translation(lib.inbox / "译文"), target=pid, translation=True)
    path = lib.base / "05_备份" / lib.backup()
    stale = request(lib, path)
    pdf = lib.pdf(pid)
    raw = pdf.read_bytes()
    pdf.write_bytes(b"other")
    with pytest.raises(Conflict):
        lib.sources(pid)
    with pytest.raises(Conflict):
        recovery.restore(lib, stale)
    assert recovery.preview(lib, path)["blocked"]
    pdf.write_bytes(raw)
    lib.recycle(pick(lib, pid))
    assert recovery.preview(lib, path)["issues"][0]["reason"] == "位置冲突"
    trash = path.parent / lib.backup()
    item = Selection(id=pid, version=4)
    lib.recycle(item, restore=True)
    with pytest.raises(Conflict):
        recovery.restore(lib, request(lib, trash))
    lib.recycle(pick(lib, pid))
    lib.purge(Destroy(id=pid, version=6, confirm_id=pid))
    extra = lib.pdfs / "my-file.txt"
    extra.write_bytes(b"keep")
    check = recovery.preview(lib, path)
    assert not check["blocked"] and len(check["issues"]) == 7
    recovery.restore(lib, request(lib, path))
    reopened = Library(tmp_path)
    assert not reopened.get(pid)["local"]
    assert files(lib.pdfs) == {Path("my-file.txt"): b"keep"} and not files(lib.trash)


def test_legacy_archive_and_recovered_active_library(tmp_path):
    lib, pid, _ = prepared(tmp_path / "A")
    with lib.session(True) as c:
        c.execute("drop table library_state")
        c.execute("pragma user_version=7")
    archive = lib.base / "05_备份" / legacy(lib)
    original = Library(lib.base)
    assert recovery.preview(original, archive)["blocked"]
    dest = Library.create(tmp_path / "B")
    imported = recovery.backup_dir(dest.base) / archive.name
    shutil.copyfile(archive, imported)
    recovery.restore(dest, request(dest, imported))
    fresh = Library(dest.base)
    assert fresh.get(pid)["discussion"] == "原讨论" and not files(fresh.pdfs)
    key = "R-20251201-010101-abcdef1234"
    legacy_home = fresh.base / "07_恢复库" / key
    legacy_home.mkdir(parents=True)
    with ZipFile(archive) as z:
        z.extractall(legacy_home)
    active = recovery.activate(
        fresh, recovery.Switch(library=key, generation=fresh.generation, confirmed=True)
    )
    assert Library(fresh.base).home == legacy_home and active.get(pid)["has_pdf"]
    assert active.inbox == fresh.inbox and active.base == dest.base
    with pytest.raises(Conflict):
        add(fresh, "stale")
    returned = recovery.activate(
        active,
        recovery.Switch(
            library="original", generation=active.generation, confirmed=True
        ),
    )
    assert returned.home == dest.base and legacy_home.is_dir()


@pytest.mark.parametrize(
    "phase", ["space", "backup", "transaction", "marker", "pending"]
)
def test_refuse_or_rollback(tmp_path, monkeypatch, phase):
    lib, pid, _ = prepared(tmp_path)
    path = lib.base / "05_备份" / lib.backup()
    lib.update(pid, Edit(version=2, discussion="keep me"))
    req = request(lib, path)
    before = files(lib.pdfs)
    marker = lib.db.parent / ".litmind-trash.pending"

    def fail(*args, **kwargs):
        raise OSError("simulated failure")

    with monkeypatch.context() as m:
        if phase == "pending":
            marker.write_bytes(b"pending")
        elif phase == "space":
            m.setattr(
                shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 0)
            )
        elif phase == "backup":
            m.setattr(recovery, "make_backup", fail)
        elif phase == "transaction":
            m.setattr(recovery, "check_db", fail)
        else:
            m.setattr(recovery, "rotate", fail)
        with pytest.raises((ValueError, OSError)):
            recovery.restore(lib, req)
    if phase == "pending":
        assert marker.read_bytes() == b"pending"
        marker.unlink()
    assert Library(tmp_path).get(pid)["discussion"] == "keep me"
    assert files(lib.pdfs) == before


def test_crash_after_invalidation_and_before_commit(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    path = lib.base / "05_备份" / lib.backup()
    add(lib, "still here")
    code = """
import sys,os
from backend import recovery
from backend.library import Library
lib=Library(sys.argv[1])
rotate=recovery.rotate
def exit_now(lib):
    rotate(lib)
    os._exit(73)
recovery.rotate=exit_now
recovery.restore(lib,recovery.Recover.model_validate_json(sys.argv[2]))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), request(lib, path).dump()],
        cwd=ROOT,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 73
    reopened = Library(tmp_path)
    assert reopened.search()["total"] == 2 and reopened.get(pid)["has_md"]
    assert len(list(path.parent.glob("*BeforeRestore*"))) == 1
    with pytest.raises(Conflict):
        add(lib, "stale")


def test_process_waits_for_restore_then_rejects_old_writer(tmp_path):
    import time

    lib, _pid, _ = prepared(tmp_path)
    path = lib.base / "05_备份" / lib.backup()
    req = request(lib, path)
    code = """
import sys
from backend.library import Library,Conflict
from backend.models import Metadata
lib=Library(sys.argv[1])
print("ready",flush=True)
input()
print("writing",flush=True)
try:
    lib.ingest(meta=Metadata(title="old"))
except Conflict:
    print("rejected",flush=True)
"""
    with subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    ) as proc:
        assert proc.stdout.readline().strip() == "ready"
        with workspace.locked(lib.db.parent):
            proc.stdin.write("\n")
            proc.stdin.flush()
            assert proc.stdout.readline().strip() == "writing"
            time.sleep(0.2)
            assert proc.poll() is None
            recovery.restore(lib, req)
        assert proc.wait(timeout=10) == 0
        assert proc.stdout.read().strip() == "rejected"
    assert Library(tmp_path).search()["total"] == 1


def test_wrong_folder_version_and_replaced_attachment(tmp_path):
    import sqlite3
    from contextlib import closing

    folder = tmp_path / "foreign"
    path = folder / DATABASE
    path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("pragma user_version=999")
    prior = files(folder)
    with pytest.raises(ValueError):
        Library(folder)
    assert prior == files(folder)
    lib, pid, _ = prepared(tmp_path / "other")
    img = lib.figure(pid, "images/图 1.jpg")
    img.write_bytes(b"wrong")
    with pytest.raises(Conflict):
        lib.figure(pid, "images/图 1.jpg")
    assert lib.backup()
    assert recovery.check_attachments(lib)["issues"][0]["reason"] == "内容已变化"


def test_protected_source_library(tmp_path, monkeypatch):
    program = tmp_path / "software"
    monkeypatch.setattr(workspace, "PROGRAM", program)
    monkeypatch.setattr(workspace, "FROZEN", False)
    guard = program / "config/protected-libraries.json"
    guard.parent.mkdir(parents=True)
    live = Library.create(tmp_path / "live")
    test = Library.create(tmp_path / "test")
    protected = live.base
    guard.write_text(json.dumps([str(protected)]), encoding="utf8")
    monkeypatch.setenv("LITMIND_HOME", str(protected))
    with pytest.raises(ValueError, match="正式库"):
        Library()
    with pytest.raises(ValueError, match="正式库"):
        Library.create(protected / "subfolder")
    with pytest.raises(ValueError, match="正式库"):
        workspace.location(protected.parent)
    with TestClient(
        build_app(test.base), base_url="http://localhost", headers={"X-LitMind": "1"}
    ) as c:
        r = c.post("/api/library", json={"home": str(protected), "confirmed": True})
        assert r.status_code == 422 and "正式库" in r.json()["error"]
        assert c.get("/api/library").json()["base"] == str(test.base)
    assert not (protected / "subfolder").exists()
    assert Library(test.base).base == test.base
    monkeypatch.setattr(workspace, "FROZEN", True)
    assert workspace.location(protected) == protected
    monkeypatch.setattr(workspace, "FROZEN", False)
    guard.write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="protected-libraries"):
        Library(test.base)
