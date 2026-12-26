import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from backend.integrity import verify_backup
from backend.library import Conflict, Library
from backend.models import Collection, Edit, Metadata, Reflection
from tests.test_litmind import make_md, make_pdf
from tests.test_reliability import prepared
from tests.test_workflow import client


def selected(lib, pid):
    return {"id": pid, "version": lib.get(pid)["version"]}


def batch(c, action, items, value=""):
    return c.post(
        "/api/batch",
        json={"action": action, "items": items, "value": value, "confirmed": True},
    )


def test_trash_search_protection_and_recovery(tmp_path):
    lib, pid, src = prepared(tmp_path)
    ref = Reflection(category="科学问题", text="关联", status="未解决", papers=[pid])
    lib.reflect(ref)
    before = lib.get(pid)
    raw = lib.pdf(pid)
    with client(tmp_path) as c:
        result = batch(c, "trash", [selected(lib, pid)]).json()
        assert result["results"][0]["ok"]
        assert not lib.search()["total"] and not lib.knowledge()["total"]
        assert not lib.pending() and lib.overview()["counts"]["回收站"] == 1
        assert (lib.trash / pid / raw.name).is_file()
        assert not raw.exists() and (src / "paper.pdf").exists()
        for action in [
            lambda: lib.ingest(path=src),
            lambda: lib.ingest(meta=Metadata(title="test", doi=before["meta"]["doi"])),
            lambda: lib.get(pid),
            lambda: lib.update(pid, Edit(version=3, discussion="x")),
        ]:
            with pytest.raises(Conflict):
                action()
        record = c.get("/api/trash").json()[0]
        assert record["blocked"] and record["pdf"] and record["md"]
        item = {"id": pid, "version": record["version"]}
        assert (
            c.post("/api/trash/purge", json={**item, "confirm_id": pid}).status_code
            == 409
        )
        backup = lib.base / "05_备份" / lib.backup()
        assert verify_backup(backup)["trash"] == 1
        assert batch(c, "restore", [item]).json()["results"][0]["ok"]
        assert not batch(c, "restore", [item]).json()["results"][0]["ok"]
    after = lib.get(pid)
    assert raw.is_file() and not (lib.trash / pid).exists()
    assert after["version"] == 4 and after["reading"] == before["reading"]
    assert after["personal"] == before["personal"] and lib.reflections()[0][
        "papers"
    ] == [pid]
    assert lib.knowledge()["total"] == 1 and lib.figure(pid, "images/图 1.jpg").exists()


def test_purge_confirmation_failure_and_originals(tmp_path, monkeypatch):
    lib, pid, src = prepared(tmp_path)
    pdf = lib.pdf(pid)
    md = lib.md(pid)
    with client(tmp_path) as c:
        batch(c, "trash", [selected(lib, pid)])
        pdf, md = [lib.trash / pid / file.relative_to(lib.pdfs) for file in (pdf, md)]
        data = {"id": pid, "version": 3, "confirm_id": "wrong"}
        url = "/api/trash/purge"
        assert c.post(url, json=data).status_code == 422
        data["confirm_id"] = pid
        unlink = Path.unlink

        def lock(p, *a, **kw):
            if p == md:
                raise PermissionError("simulated")
            return unlink(p, *a, **kw)

        with monkeypatch.context() as m:
            m.setattr(Path, "unlink", lock)
            assert c.post(url, json=data).status_code == 409
        assert pdf.is_file() and md.is_file() and lib.trash_list()
        assert c.post(url, json=data).status_code == 200
    assert not pdf.exists() and not md.exists() and (src / "paper.pdf").is_file()
    assert lib.trash_list() == [] and lib.search()["total"] == 0
    assert verify_backup(lib.base / "05_备份" / lib.backup())["papers"] == 0
    assert lib.ingest(path=src)["paper"]["id"] != pid


def test_batch_edits_and_export(tmp_path):
    lib, pid, src = prepared(tmp_path)
    other = lib.ingest(meta=Metadata(title="other"))["paper"]["id"]
    with client(tmp_path) as c:

        def both():
            return [selected(lib, x) for x in (pid, other)]

        stale = both()
        assert batch(c, "favorite", both()).is_success
        assert not any(r["ok"] for r in batch(c, "trash", both()).json()["results"])
        batch(c, "unfavorite", both())
        assert not any(r["ok"] for r in batch(c, "favorite", stale).json()["results"])
        for a, v in [
            ("status", "阅读中"),
            ("keyword", "植物"),
            ("keyword", "植物"),
            ("discipline", "环境科学"),
        ]:
            assert all(r["ok"] for r in batch(c, a, both(), v).json()["results"])
        assert lib.get(pid)["personal"] == {"status": "阅读中", "notes": "保留笔记"}
        assert lib.get(other)["meta"]["keywords"] == ["植物"]
        assert lib.search(discipline="环境科学")["total"] == 2
        assert batch(c, "trash", [both()[0]] * 2).status_code == 422
        assert (
            c.post("/api/batch", json={"action": "trash", "items": both()}).status_code
            == 422
        )
        out = tmp_path / "export.zip"
        out.write_bytes(batch(c, "export", both()).content)
        with ZipFile(out) as z:
            assert (
                len(z.namelist()) == 2
                and "保留笔记" not in z.read(pid + ".md").decode()
            )
        released = batch(c, "release", both()).json()["results"]
        assert [x["ok"] for x in released] == [True, False] and (
            src / "paper.pdf"
        ).exists()
        lib.update(
            other,
            Edit(version=lib.get(other)["version"], collection=Collection(cited=True)),
        )
        assert [x["ok"] for x in batch(c, "trash", both()).json()["results"]] == [
            True,
            False,
        ]


def test_inbox_batch_isolated_errors(tmp_path):
    lib = Library.create(tmp_path)
    make_md(lib.inbox / "MD")
    make_pdf(lib.inbox / "test.pdf")
    (lib.inbox / "bad.pdf").write_bytes(b"bad")
    with client(tmp_path) as c:
        names = ["bad.pdf", "MD", "test.pdf", "../x"]
        result = c.post("/api/inbox/batch", json=names).json()["results"]
        assert [r["ok"] for r in result] == [False, True, True, False]
        assert lib.search()["total"] == 2
        assert lib.inbox_files() == ["bad.pdf"]
        make_md(lib.inbox / "MD")
        assert lib.take_many(["MD"])["results"][0]["result"] == "duplicate"
        assert (lib.inbox / "MD").is_dir()


def test_full_restore_and_switch(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    other = lib.ingest(meta=Metadata(title="待还原"))["paper"]["id"]
    with client(tmp_path) as c:
        batch(c, "trash", [selected(lib, other)])
        name = c.post("/api/backup").json()["file"]
        lib.update(pid, Edit(version=2, discussion="备份之后新增"))
        listing = c.get("/api/backups").json()
        assert listing["active"] == "original"
        preview = c.post("/api/backups/verify", params={"name": name}).json()
        assert preview["checked"] == 3 and preview["trash"] == preview["papers"] == 1
        assert preview["changed"] == [pid]
        request = {"file": name, "digest": preview["digest"], "confirmed": True}
        result = c.post("/api/backups/restore", json=request)
        assert result.is_success, result.text
        assert c.post("/api/papers", json={"title": "stale"}).status_code == 409
        with pytest.raises(Conflict):
            lib.update(pid, Edit(version=3, discussion="旧客户端"))
        active = Library(tmp_path)
        assert (
            len(active.trash_list()) == 1 and active.get(pid)["discussion"] == "原讨论"
        )
        assert active.get(pid)["has_md"] and active.get(pid)["has_pdf"]
        assert not (tmp_path / "07_恢复库").exists()
        rollback = result.json()["before"]
        c.headers.update({"X-LitMind-Generation": active.generation})
        plan = c.post("/api/backups/verify", params={"name": rollback}).json()
        assert c.post(
            "/api/backups/restore",
            json={"file": rollback, "digest": plan["digest"], "confirmed": True},
        ).is_success
        assert Library(tmp_path).get(pid)["discussion"] == "备份之后新增"


def test_reject_incomplete_tampered_and_unknown(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    with client(tmp_path) as c:
        name = lib.backup()
        root = lib.base / "05_备份"
        preview = c.post("/api/backups/verify", params={"name": name}).json()
        data = {"file": name, "digest": preview["digest"], "confirmed": True}
        upload = c.post(
            "/api/backups/import",
            files={"file": ("my.zip", (root / name).read_bytes())},
        )
        assert upload.status_code == 200 and upload.json()["file"] != name
        assert (
            c.post("/api/backups/restore", json=data | {"confirmed": False}).status_code
            == 422
        )
        assert (
            c.post("/api/backups/restore", json=data | {"digest": "0" * 64}).status_code
            == 409
        )
        assert (
            c.post("/api/backups/verify", params={"name": "../x.zip"}).status_code
            == 422
        )
        with ZipFile(root / name, "a") as z:
            z.writestr("../junk", b"junk")
        assert c.post("/api/backups/restore", json=data).status_code == 422
        lib.pdf(pid).unlink()
        incomplete = c.post("/api/backup").json()["file"]
        assert (
            c.post("/api/backups/verify", params={"name": incomplete}).json()["issues"][
                0
            ]["reason"]
            == "缺失"
        )
        assert lib.get(pid)["version"] == 2 and not (tmp_path / "junk").exists()


def test_mismatched_snapshot_never_activated(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    path = tmp_path / "05_备份" / lib.backup()
    other = path.with_name("inconsistent.zip")
    with ZipFile(path) as z, ZipFile(other, "w") as modified:
        report = json.loads(z.read("manifest.json"))
        report["papers"] += 1
        modified.writestr("manifest.json", json.dumps(report))
        for name in report["files"]:
            modified.writestr(name, z.read(name))
    with client(tmp_path) as c:
        assert (
            c.post("/api/backups/verify", params={"name": other.name}).status_code
            == 422
        )
        data = c.get("/api/backups").json()
        assert data["active"] == "original" and data["libraries"] == ["original"]
        assert lib.get(pid)["version"] == 2


def test_v4_upgrade(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    with lib.session(True) as c:
        c.execute("alter table papers drop column trashed_at")
        c.execute("alter table papers drop column purged")
        c.execute("pragma user_version=4")
    upgraded = Library(tmp_path)
    assert upgraded.get(pid)["personal"]["notes"] == "保留笔记"
    assert upgraded.get(pid)["has_pdf"] and upgraded.trash_list() == []
    with upgraded.session() as c:
        assert c.execute("pragma user_version").fetchone()[0] == 8
        assert not c.execute("pragma foreign_key_check").fetchone()
