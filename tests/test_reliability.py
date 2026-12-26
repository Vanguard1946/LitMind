"""v0.1.1 data safety checks. All tests use private temporary libraries."""

import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from backend.library import ROOT, Conflict, Library
from backend.models import Collection, Edit, Metadata, Personal
from backend.web import build_app
from tests.legacy_backup import make_backup as legacy_backup
from tests.test_litmind import fixture_reading, make_md, make_pdf


def prepared(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "测试论文")
    make_pdf(folder / "paper.pdf")
    card = lib.ingest(
        path=folder,
        meta=Metadata(
            title="原题", authors="作者甲", abstract="摘要", doi="10.1234/test"
        ),
    )["paper"]
    pid = card["id"]
    lib.update(
        pid,
        Edit(
            version=1,
            reading=fixture_reading(),
            personal=Personal(notes="保留笔记"),
            discussion="原讨论",
        ),
    )
    return lib, pid, folder


def test_partial_patch_and_retry(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    previous = lib.get(pid)
    with TestClient(
        build_app(tmp_path), base_url="http://localhost", headers={"X-LitMind": "1"}
    ) as c:
        url = "/api/papers/" + pid
        data = {
            "version": 2,
            "meta": {"title": "更正"},
            "reading": {"scope": "全文复核"},
        }
        res = c.patch(url, json=data)
        assert res.status_code == 200
        saved = res.json()
        assert saved["meta"] == previous["meta"] | {"title": "更正"}
        assert saved["reading"] == previous["reading"] | {"scope": "全文复核"}
        assert c.patch(url, json=data).json() == saved
        assert (
            c.patch(url, json={"version": 2, "meta": {"title": "旧版"}}).status_code
            == 409
        )
        assert (
            c.patch(url, json={"version": 3, "reading": {"reason": ""}}).status_code
            == 422
        )
        remove = {"version": 3, "reading": {"points": []}}
        assert c.patch(url, json=remove).status_code == 409
        assert lib.get(pid) == saved
        remove["replace_points"] = True
        res = c.patch(url, json=remove).json()
        assert res["reading"]["points"] == []
        assert res["reading"]["grade"] == previous["reading"]["grade"]
        assert res["discussion"] == "原讨论" and res["personal"] == previous["personal"]
        cleared = c.patch(url, json={"version": 4, "meta": {"authors": ""}})
        assert cleared.json()["meta"] == saved["meta"] | {"authors": ""}


def test_cli_patch(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    draft = tmp_path / "draft.json"
    draft.write_text(
        json.dumps(
            {"version": 2, "meta": {"year": "2026"}, "personal": {"status": "阅读中"}}
        ),
        encoding="utf8",
    )
    subprocess.run(
        [sys.executable, "-m", "cli", "update", pid, "--input", str(draft)],
        env=dict(os.environ, LITMIND_HOME=str(tmp_path)),
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    d = lib.get(pid)
    assert d["meta"]["title"] == "原题" and d["meta"]["year"] == "2026"
    assert d["personal"] == {"notes": "保留笔记", "status": "阅读中"}


def test_restore_missing_member_and_preserve_modified_pdf(tmp_path):
    lib, pid, folder = prepared(tmp_path)
    lib.update(pid, Edit(version=2, collection=Collection(cited=True)))
    figure = lib.figure(pid, "images/图 1.jpg")
    main = lib.md(pid)
    figure.unlink()
    main.unlink()
    d = lib.ingest(path=folder)
    assert d["result"] == "attached" and d["paper"]["version"] == 4
    assert main.read_bytes() == (folder / "auto" / "full.md").read_bytes()
    assert lib.sources(pid)["missing_images"] == []
    assert lib.ingest(path=folder)["result"] == "duplicate"
    for file in [figure, main, lib.pdf(pid)]:
        before = file.read_bytes()
        file.write_bytes(before + b"delta")
        with pytest.raises(Conflict):
            lib.ingest(path=folder)
        assert file.read_bytes() == before + b"delta"
        file.write_bytes(before)


@pytest.mark.parametrize("kind", ["image", "changed", "pdf", "md"])
def test_incomplete_backup(tmp_path, kind):
    lib, pid, _ = prepared(tmp_path)
    lib.update(pid, Edit(version=2, collection=Collection(cited=True)))
    if kind == "changed":
        lib.pdf(pid).write_bytes(b"altered")
    else:
        {
            "image": lib.figure(pid, "images/图 1.jpg"),
            "md": lib.md(pid),
            "pdf": lib.pdf(pid),
        }[kind].unlink()
    with TestClient(
        build_app(tmp_path), base_url="http://localhost", headers={"X-LitMind": "1"}
    ) as c:
        assert c.post("/api/backup").is_success
        assert c.post("/api/attachments/check").json()["issues"][0]["id"] == pid
    from tests.legacy_backup import IncompleteBackup

    with pytest.raises(IncompleteBackup):
        legacy_backup(lib)
    backups = list((tmp_path / "05_备份").glob("*INCOMPLETE.zip"))
    assert len(backups) == 1 and "INCOMPLETE" in backups[0].name
    with ZipFile(backups[0]) as zipfile:
        report = json.loads(zipfile.read("manifest.json"))
        assert not report["complete"] and report["issues"]
        assert "03_数据库/library.db" in zipfile.namelist()
    from backend.integrity import verify_backup

    with pytest.raises(ValueError):
        verify_backup(backups[0])


def test_verified_restore(tmp_path):
    from backend.integrity import verify_backup

    lib, pid, _ = prepared(tmp_path)
    lib.release(pid, 2)
    lib.ingest(meta=Metadata(title="仅题录"))
    folder = make_md(lib.inbox / "另一篇")
    (folder / "auto" / "full.md").write_text("另一篇", encoding="utf8")
    other = lib.ingest(path=folder)["paper"]["id"]
    archive = tmp_path / "05_备份" / legacy_backup(lib)
    assert verify_backup(archive)["complete"]
    restored = tmp_path / "restored"
    with ZipFile(archive) as z:
        z.extractall(restored)
    report = verify_backup(restored)
    assert report["papers"][pid]["pdf"] == "archived"
    assert report["papers"][other]["pdf"] == "none"
    assert len(report["files"]) == 3
    copy = Library(restored)
    assert copy.md(other).read_bytes() == lib.md(other).read_bytes()
    copy.md(other).write_bytes(b"broken")
    with pytest.raises(ValueError):
        verify_backup(restored)


@pytest.mark.parametrize("locked", ["pdf", "md", "image"])
def test_archive_rollback(tmp_path, monkeypatch, locked):
    lib, pid, folder = prepared(tmp_path)
    before = lib.get(pid)
    files = {
        "pdf": lib.pdf(pid),
        "image": lib.figure(pid, "images/图 1.jpg"),
        "md": lib.md(pid),
    }
    originals = {p: p.read_bytes() for p in files.values()}
    unlink = Path.unlink

    def fail(file, *args, **kwargs):
        if file == files[locked]:
            raise PermissionError("locked")
        return unlink(file, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", fail)
        with pytest.raises(Conflict):
            lib.release(pid, 2)
    assert lib.get(pid) == before and all(
        p.read_bytes() == content for p, content in originals.items()
    )
    assert not lib.release(pid, 2)["local"]
    assert all(not p.exists() for p in originals)
    assert (folder / "paper.pdf").is_file()


@pytest.mark.parametrize("phase", ["first_file", "committed"])
def test_archive_process_termination(tmp_path, phase):
    lib, pid, _ = prepared(tmp_path)
    before = lib.get(pid)
    pdf = lib.pdf(pid)
    content = pdf.read_bytes()
    code = """
from pathlib import Path
import os
from backend.library import Library
lib=Library()
file=lib.pdf('L000001')
unlink=Path.unlink
def interrupt(path,*a,**kw):
    unlink(path,*a,**kw)
    if path==file:
        os._exit(79)
Path.unlink=interrupt
if os.environ['PHASE']=='committed':
    Path.unlink=unlink
    lib.get=lambda pid: os._exit(79)
lib.release('L000001',2)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=dict(os.environ, LITMIND_HOME=str(tmp_path), PHASE=phase),
        cwd=ROOT,
        timeout=20,
        check=False,
    )
    assert result.returncode == 79
    pending = lib.db.parent / ".litmind-release.pending"
    assert pending.exists()
    reopened = Library(tmp_path)
    assert not pending.exists()
    if phase == "committed":
        card = reopened.get(pid)
        assert card["version"] == 3 and not card["local"]
        assert not pdf.exists() and not list(lib.pdfs.rglob("*.md"))
        assert not list(lib.pdfs.rglob("*.jpg"))
        return
    assert reopened.get(pid) == before
    assert reopened.pdf(pid).read_bytes() == content
    assert reopened.sources(pid)["missing_images"] == []
    assert not reopened.release(pid, 2)["local"]


def test_sql_failure_after_file_removal(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    before = lib.get(pid)
    files = {f: f.read_bytes() for f in lib.pdfs.rglob("*") if f.is_file()}
    with lib.session(True) as c:
        c.execute("""CREATE TRIGGER fail_release BEFORE UPDATE OF filename ON papers
                     BEGIN SELECT RAISE(ABORT,'simulate SQL failure'); END""")
    with pytest.raises(Conflict, match="simulate SQL failure"):
        lib.release(pid, 2)
    assert lib.get(pid) == before
    assert all(p.read_bytes() == data for p, data in files.items())


def test_cited_md_without_pdf(tmp_path):
    from tests.legacy_backup import IncompleteBackup

    lib = Library.create(tmp_path)
    pid = lib.ingest(path=make_md(lib.inbox / "仅MD"))["paper"]["id"]
    lib.update(pid, Edit(version=1, collection=Collection(cited=True)))
    with pytest.raises(IncompleteBackup) as raised:
        legacy_backup(lib)
    assert raised.value.issues == [{"id": pid, "reason": "已引用，待补 PDF"}]


def test_verify_cli_offline(tmp_path):
    lib, _, _ = prepared(tmp_path)
    archive = tmp_path / "05_备份" / lib.backup()
    home = tmp_path / "unused"

    def verify(path):
        return subprocess.run(
            [sys.executable, "-m", "cli", "verify-backup", str(path)],
            check=False,
            env=dict(os.environ, LITMIND_HOME=str(home)),
            cwd=ROOT,
            capture_output=True,
            timeout=20,
        )

    folder = tmp_path / "restore"
    with ZipFile(archive) as z:
        z.extractall(folder)
    for path in [archive, folder]:
        result = verify(path)
        assert result.returncode == 0 and json.loads(result.stdout)["complete"]
    (folder / "03_数据库" / "library.db").unlink()
    assert verify(folder).returncode != 0
    with ZipFile(archive, "a") as z:
        z.writestr("unexpected", b"extra")
    assert verify(archive).returncode != 0
    legacy = tmp_path / "legacy.zip"
    with ZipFile(legacy, "w") as z:
        z.writestr("03_数据库/library.db", b"legacy")
    assert verify(legacy).returncode != 0
    assert not home.exists()
