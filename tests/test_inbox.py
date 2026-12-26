import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from backend import attachments
from backend.integrity import verify_backup
from backend.library import ROOT, Library
from tests.legacy_backup import make_backup as legacy_backup
from tests.test_litmind import make_md, make_pdf
from tests.test_workflow import client


def test_inbox_mineru_moves_complete_bundle(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "环境监测 研究")
    make_pdf(folder / "原稿 论文.pdf")
    (folder / "auto/layout.json").write_bytes(b"{}")
    (folder / "auto/result_layout.pdf").write_bytes(b"layout")
    originals = {
        f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()
    }
    with client(tmp_path) as c:
        r = c.post("/api/inbox", params={"name": folder.name})
        assert r.is_success and "warning" not in r.json()
        pid = r.json()["paper"]["id"]
    assert not folder.exists()
    for path, content in originals.items():
        destination = (
            lib.pdfs / path
            if path.suffix == ".pdf" and not path.stem.endswith("_layout")
            else lib.pdfs / folder.name / path
        )
        assert destination.read_bytes() == content
    assert lib.brief(pid)["image_count"] == 1
    assert lib.sources(pid)["images"] == ["images/图 1.jpg"]
    z = lib.base / "05_备份" / legacy_backup(lib)
    assert len(verify_backup(z)["files"]) == len(originals) + 1
    with ZipFile(z) as backup:
        backup.extractall(tmp_path / "restored")
    restored = Library(tmp_path / "restored")
    assert restored.pdf(pid).name == "原稿 论文.pdf"
    assert restored.md(pid).parent.joinpath("layout.json").read_bytes() == b"{}"


def test_original_name_collision_and_external_upload(tmp_path):
    lib = Library.create(tmp_path)
    source = make_pdf(tmp_path / "同名 研究.pdf")
    content = source.read_bytes()
    with client(tmp_path) as c:
        uploaded = c.post("/api/pdf", files={"file": (source.name, content)})
        assert uploaded.is_success, uploaded.text
        assert source.is_file()
        first = lib.pdf("L000001")
        assert first.name == source.name
        second = lib.inbox / source.name
        second.write_bytes(content + b"\n%new")
        assert lib.take_inbox(second.name)["paper"]["id"] == "L000002"
        assert not second.exists()
        assert lib.pdf("L000002").name == "同名 研究 (L000002).pdf"
        assert first.read_bytes() == content
        first.unlink()
        second.write_bytes(content + b"\n%third")
        lib.take_inbox(second.name)
        assert lib.pdf("L000003").name == "同名 研究 (L000003).pdf"
        assert not lib.get("L000001")["has_pdf"]
        assert c.post("/api/pdf", files={"file": (source.name, content)}).is_success
        assert lib.pdf("L000001") == first and first.read_bytes() == content
        assert (
            c.post(
                "/api/pdf", files={"file": ("../bad.pdf", content + b"\n%bad")}
            ).status_code
            == 422
        )


def test_reveal_uses_only_registered_paths(tmp_path, monkeypatch):
    lib = Library.create(tmp_path)
    src = make_md(lib.inbox / "MD")
    pid = lib.take_inbox(src.name)["paper"]["id"]
    other = make_pdf(lib.inbox / "test.pdf")
    lib.take_inbox(other.name, target=pid, translation=True)
    seen = []

    def show(path):
        seen.append(path)
        return True

    monkeypatch.setattr(attachments, "show_in_folder", show)
    with client(tmp_path) as c:
        url = "/api/papers/" + pid + "/reveal"
        assert c.post(url).status_code == 404
        assert c.post(url, params={"md": True, "path": "C:/unrelated"}).json()["opened"]
        assert c.post(url, params={"translation": True}).json()["opened"]
        assert seen == [lib.md(pid), lib.pdf(pid, True)]
        assert seen[1].name == "【译文】test.pdf"
        assert c.get(url).status_code != 200
        monkeypatch.setattr(attachments, "show_in_folder", lambda path: False)
        assert c.post(url, params={"md": True}).json() == {
            "opened": False,
            "path": str(lib.md(pid)),
        }


def test_invalid_or_modified_inbox_sources_stay(tmp_path, monkeypatch):
    lib = Library.create(tmp_path)
    bad = lib.inbox / "错误.pdf"
    bad.write_bytes(b"not pdf")
    assert not lib.take_many([bad.name])["results"][0]["ok"]
    assert bad.exists()
    valid = make_pdf(lib.inbox / "改动.pdf")
    original = valid.read_bytes()
    ingest = lib.ingest

    def change_source(**params):
        result = ingest(**params)
        valid.write_bytes(b"changed")
        return result

    monkeypatch.setattr(lib, "ingest", change_source)
    result = lib.take_inbox(valid.name)
    assert result["warning"] and valid.read_bytes() == b"changed"
    assert lib.pdf(result["paper"]["id"]).read_bytes() == original


def test_locked_and_unmanaged_inbox_files(tmp_path, monkeypatch):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "含其他文件")
    private = folder / "个人笔记.txt"
    private.write_bytes(b"private")
    assert "warning" in lib.take_inbox(folder.name)
    assert private.read_bytes() == b"private"
    assert not (lib.pdfs / folder.name / private.name).exists()
    f = make_pdf(lib.inbox / "locked.pdf")
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == f:
            raise PermissionError("locked")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", locked)
        r = lib.take_inbox(f.name)
    assert r["warning"] and f.read_bytes() == lib.pdf(r["paper"]["id"]).read_bytes()


@pytest.mark.parametrize("inside", [True, False])
def test_cli_moves_only_inbox_files(tmp_path, inside):
    lib = Library.create(tmp_path)
    path = make_pdf((lib.inbox if inside else tmp_path) / "中文论文.pdf")
    subprocess.run(
        [sys.executable, "-m", "cli", "import", str(path)],
        cwd=ROOT,
        env=dict(os.environ, LITMIND_HOME=str(tmp_path), PYTHONUTF8="1"),
        check=True,
    )
    assert path.exists() != inside
    assert lib.pdf("L000001").name == path.name
