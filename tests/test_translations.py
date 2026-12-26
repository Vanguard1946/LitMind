import pytest
from PIL import Image

from backend.integrity import verify_backup
from backend.library import Conflict, Library, Missing
from backend.models import Metadata
from backend.recovery import check_attachments
from tests.test_litmind import make_md, make_pdf
from tests.test_management import batch, selected
from tests.test_reliability import prepared
from tests.test_workflow import DOI, client, duplicate


def translation(folder):
    src = make_md(folder)
    (src / "auto/full.md").write_text(
        "译文\n![译图](images/图%201.jpg)", encoding="utf8"
    )
    Image.new("RGB", (32, 32), "blue").save(src / "auto/images/图 1.jpg")
    pdf = make_pdf(src / "译文.pdf")
    with pdf.open("ab") as f:
        f.write(b"\n% translated")
    return src


def test_parallel_sources_and_permissions(tmp_path):
    lib, pid, original = prepared(tmp_path)
    before = lib.get(pid)
    src = translation(lib.inbox / "自译版")
    with pytest.raises(ValueError):
        lib.ingest(path=src, translation=True)
    with pytest.raises(Conflict):
        lib.ingest(path=original, target=pid, translation=True)
    with pytest.raises(Conflict):
        lib.ingest(path=src, target=pid, translation=True, version=1)
    assert lib.get(pid) == before
    saved = lib.ingest(path=src, target=pid, translation=True, version=2)["paper"]
    for field in (
        "meta",
        "personal",
        "reading",
        "discussion",
        "review_required",
        "collection",
    ):
        assert before[field] == saved[field]
    assert saved["version"] == 3 and lib.search(source="有译文")["total"] == 1
    assert lib.brief(pid)["translation"]["has_pdf"]
    assert lib.search()["total"] == 1
    assert lib.ingest(path=src, target=pid, translation=True)["result"] == "duplicate"
    with pytest.raises(Conflict):
        lib.ingest(path=src)
    with pytest.raises(Conflict):
        lib.ingest(path=make_md(lib.inbox / "另一份"), target=pid, translation=True)
    url = f"/api/papers/{pid}"
    with client(tmp_path) as c:
        for tr, folder in [(False, original), (True, src)]:
            expected = next(folder.glob("*.pdf")).read_bytes()
            assert c.get(url + "/pdf", params={"translation": tr}).content == expected
            assert (
                c.get(url + "/source-md", params={"translation": tr}).content
                == (folder / "auto/full.md").read_bytes()
            )
            assert (
                lib.figure(pid, "images/图 1.jpg", tr).read_bytes()
                == (folder / "auto/images/图 1.jpg").read_bytes()
            )
            assert lib.sources(pid, translation=tr)["images"] == ["images/图 1.jpg"]
    assert lib.get(pid) == saved


def test_translate_only_does_not_replace_missing_source(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="仅有题录"))["paper"]["id"]
    src = translation(lib.inbox / "中文")
    lib.ingest(path=src, target=pid, translation=True)
    assert lib.pending("missing") == [pid] and not lib.pending()
    assert not lib.get(pid)["local"]
    with pytest.raises(Missing):
        lib.pdf(pid)
    with pytest.raises(Missing):
        lib.read_md(pid)
    assert lib.read_md(pid, translation=True)["text"].startswith("译文")
    assert lib.sources(pid)["images"] == []
    lib.figure(pid, "images/图 1.jpg", True).unlink()
    assert lib.get(pid)["translation"]["missing_images"]
    assert check_attachments(lib)["issues"][0]["role"] == "译文"
    lib.backup()
    lib.ingest(path=src, target=pid, translation=True)
    assert not lib.get(pid)["translation"]["missing_images"]
    assert verify_backup(lib.base / "05_备份" / lib.backup())["complete"]


def test_translation_archive_trash_restore_and_purge(tmp_path):
    lib, pid, original = prepared(tmp_path)
    src = translation(lib.inbox / "译文")
    lib.ingest(path=src, target=pid, translation=True)
    paths = [
        lib.pdf(pid, True),
        lib.md(pid, True),
        lib.figure(pid, "images/图 1.jpg", True),
    ]
    card = lib.release(pid, 3)
    assert not card["local"] and all(p.exists() for p in paths)
    with client(tmp_path) as c:
        assert batch(c, "trash", [selected(lib, pid)]).json()["results"][0]["ok"]
        assert lib.trash_list()[0]["translation"]
        assert c.get(f"/api/papers/{pid}/pdf?translation=true").status_code == 409
        item = {"id": pid, "version": 5}
        assert batch(c, "restore", [item]).json()["results"][0]["ok"]
        assert lib.pdf(pid, True) == paths[0]
        assert batch(c, "trash", [selected(lib, pid)]).json()["results"][0]["ok"]
        assert c.post(
            "/api/trash/purge", json={"id": pid, "version": 7, "confirm_id": pid}
        ).is_success
    assert not any(p.exists() for p in paths)
    assert (src / "译文.pdf").exists() and (original / "paper.pdf").exists()


def test_translation_merge_backup_and_switch(tmp_path):
    lib = Library.create(tmp_path)
    target, pid = duplicate(lib)
    src = translation(lib.inbox / "译文")
    lib.ingest(path=src, target=pid, translation=True)
    with client(tmp_path) as c:
        request = {
            "edit": {"version": 3, "meta": {"doi": DOI}},
            "target": target,
            "target_version": 2,
            "confirmed": True,
        }
        r = c.post(f"/api/papers/{pid}/merge", json=request)
        assert r.is_success, r.text
        assert lib.pdf(target, True).read_bytes() == (src / "译文.pdf").read_bytes()
        name = lib.backup()
        preview = c.post("/api/backups/verify", params={"name": name}).json()
        restored = c.post(
            "/api/backups/restore",
            json={"file": name, "digest": preview["digest"], "confirmed": True},
        )
        assert restored.is_success, restored.text
        assert restored.json()["before"]
    fresh = Library(tmp_path)
    assert fresh.read_md(target, translation=True)["text"].startswith("译文")
    assert fresh.pdf(target, True).read_bytes() == (src / "译文.pdf").read_bytes()
    assert (
        fresh.figure(target, "images/图 1.jpg", True).read_bytes()
        == (src / "auto/images/图 1.jpg").read_bytes()
    )
    assert fresh.pdf(target).read_bytes() != fresh.pdf(target, True).read_bytes()
