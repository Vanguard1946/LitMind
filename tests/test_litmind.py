import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from mcp.client.stdio import stdio_client
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from backend.library import ROOT, Conflict, Library
from backend.models import Collection, Edit, Metadata, Personal, Reading, Reflection
from backend.web import build_app
from mcp import ClientSession, StdioServerParameters
from tests.legacy_backup import make_backup as legacy_backup


def make_pdf(p):
    doc = Canvas(str(p))
    doc.setTitle("Urban climate (demo)")
    doc.drawString(100, 600, "Synthetic paper for testing")
    doc.showPage()
    doc.drawString(100, 500, "Street temperature")
    doc.save()
    return p


def make_md(folder):
    images = folder / "auto" / "images"
    images.mkdir(parents=True)
    Image.new("RGB", (32, 32), "green").save(images / "图 1.jpg")
    (folder / "auto" / "full.md").write_text(
        "# Synthetic paper for testing\n\n![图1](images/图%201.jpg)\n\nStreet temperature",
        encoding="utf-8",
    )
    return folder


def fixture_reading():
    return Reading(
        status="已全文粗读",
        scope="PDF 1–2",
        grade="B",
        reason="选读图 1",
        points=[
            {
                "category": "研究方法",
                "text": "植被样本 RGB 图像处理",
                "uses": ["方法借鉴"],
                "location": "PDF 1",
            }
        ],
    )


def test_library(tmp_path):
    lib = Library.create(tmp_path)
    src = make_pdf(lib.inbox / "原始 资料 (2).pdf")
    a = lib.ingest(path=src)["paper"]
    assert lib.ingest(path=src)["result"] == "duplicate"
    pid = a["id"]
    with pytest.raises(Conflict):
        lib.release(pid, 1)
    lib.update(pid, Edit(version=1, personal=Personal(notes="原创思考")))
    with pytest.raises(Conflict):
        lib.update(pid, Edit(version=1, discussion="过期草稿"))
    d = lib.update(pid, Edit(version=2, reading=fixture_reading()))
    assert lib.update(pid, Edit(version=2, reading=fixture_reading())) == d
    assert d["personal"]["notes"] == "原创思考"
    assert lib.search("植被 rgb")["total"] == 1
    assert lib.knowledge("RGB", use="方法借鉴")["items"][0]["paper_id"] == pid
    assert lib.knowledge("RGB", use="候选引用")["total"] == 0
    assert not lib.release(pid, 3)["local"]
    assert src.exists()
    assert lib.ingest(path=src)["result"] == "attached"
    lib.update(pid, Edit(version=5, collection=Collection(cited=True)))
    with pytest.raises(Conflict):
        lib.release(pid, 6)
    assert lib.update(pid, Edit(version=6, collection=Collection()))["collection"][
        "cited"
    ]
    with pytest.raises(Conflict):
        lib.update(pid, Edit(version=6, collection=Collection(cited=False)))
    with pytest.raises(ValueError):
        lib.inbox_file("../资料.pdf")
    with ZipFile(lib.home / "05_备份" / legacy_backup(lib)) as z:
        z.extractall(tmp_path / "restored")
    restored = Library(tmp_path / "restored")
    assert (
        restored.get(pid) == lib.get(pid)
        and restored.pdf(pid).read_bytes() == src.read_bytes()
    )


def test_meta(tmp_path):
    lib = Library.create(tmp_path)
    d = lib.ingest(meta=Metadata(title="试验", doi="https://doi.org/10.1234/DEM.O"))[
        "paper"
    ]
    assert (
        lib.ingest(meta=Metadata(title="试验", doi="10.1234/dem.o"))["result"]
        == "duplicate"
    )
    b = lib.ingest(meta=Metadata(title="试验2"))["paper"]
    with pytest.raises(Conflict):
        lib.update(
            b["id"], Edit(version=1, meta=Metadata(title="test", doi="10.1234/dem.o"))
        )
    ref = Reflection(
        category="科学问题",
        status="未解决",
        text="平面代表性",
        papers=[b["id"], d["id"]],
    )
    assert lib.reflect(ref) == lib.reflect(ref)
    assert lib.search("平面代表性")["total"] == 2


def test_web(tmp_path):
    Library.create(tmp_path)
    with TestClient(build_app(tmp_path), base_url="http://localhost") as c:
        assert c.post("/api/papers", json={"title": "abc"}).status_code == 403
        c.headers.update({"X-LitMind": "1"})
        assert (
            c.post(
                "/api/papers",
                headers={"origin": "http://elsewhere.test"},
                json={"title": "a"},
            ).status_code
            == 403
        )
        assert (
            c.post("/api/pdf", files={"file": ("a.pdf", b"invalid")}).status_code == 422
        )
        b = make_pdf(tmp_path / "test.pdf").read_bytes()
        item = c.post("/api/pdf", files={"file": ("test.pdf", b)}).json()["paper"]
        url = "/api/papers/" + item["id"]
        assert c.get(url + "/pdf").content == b
        assert c.patch(
            url, json={"version": 1, "reading": fixture_reading().model_dump()}
        ).is_success
        assert "植被" in c.get(url + "/markdown").text
        assert c.get("/api/papers?q=rgb").json()["total"] == 1


def test_mcp_and_cli(tmp_path):
    home = tmp_path / "中文 测试库"
    make_pdf(Library.create(home).inbox / "demo.pdf")
    make_md(Library(home).inbox / "资料")
    env = dict(os.environ, LITMIND_HOME=str(home), PYTHONUTF8="1")

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", str(ROOT / "mcp/server.py")],
            cwd=str(tmp_path),
            env=env,
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert "save_review" in names

            async def call(tool, **kw):
                result = await client.call_tool(tool, kw)
                assert not result.isError, result.content
                return result

            assert (
                await client.call_tool(
                    "add_paper", {"metadata": {"title": "未确认"}, "confirmed": False}
                )
            ).isError
            await call("import_inbox", filename="demo.pdf")
            assert not (home / "01_收件箱/demo.pdf").exists()
            pid = "L000001"

            def payload(result):
                return result.structuredContent or json.loads(result.content[0].text)

            assert "read_pdf_pages" not in names
            brief = payload(await call("get_brief", paper_id=pid))
            assert "personal" not in brief and "abstract" not in brief["meta"]
            assert "get_brief" in names
            item = {
                "category": "科研灵感",
                "status": "待探索",
                "text": "AI提出",
                "papers": [pid],
            }
            for bad in [item, item | {"origin": " "}]:
                assert (
                    await client.call_tool("save_reflection", {"item": bad})
                ).isError
            await call("save_reflection", item=item | {"origin": "AI"})
            assert (
                payload(await call("list_reflections"))["result"][0]["origin"] == "AI"
            )
            source = payload(await call("get_sources", paper_id=pid))
            assert source["markdown"] is None and Path(source["pdf"]).is_file()
            assert source["pages"] == 2
            assert (await call("view_pdf_page", paper_id=pid, page=1)).content[
                0
            ].type == "image"
            await call("import_inbox", filename="资料", attach_to=pid)
            source = payload(await call("get_sources", paper_id=pid))
            assert Path(source["markdown"]).is_file() and Path(source["pdf"]).is_file()
            assert source["images"] == ["images/图 1.jpg"]
            text = payload(await call("read_markdown", paper_id=pid))
            assert "Street temperature" in text["text"]
            assert (
                await call("view_md_image", paper_id=pid, ref="images/图%201.jpg")
            ).content[0].type == "image"
            assert (
                await client.call_tool(
                    "view_md_image", {"paper_id": pid, "ref": "images/missing.png"}
                )
            ).isError
            assert (await call("view_pdf_page", paper_id=pid, page=2)).content[
                0
            ].type == "image"
            paper = payload(await call("get_paper", paper_id=pid))
            assert paper["meta"]["title"] == "Urban climate (demo)"
            # The title on the synthetic first page differs from the PDF properties.
            title = text["text"].splitlines()[0].removeprefix("# ")
            assert title == "Synthetic paper for testing"
            corrected = {**paper["meta"], "title": title}
            await call(
                "save_review",
                paper_id=pid,
                version=paper["version"],
                metadata=corrected,
                reading=fixture_reading().model_dump(),
            )
            saved = payload(await call("get_paper", paper_id=pid))
            assert saved["meta"] == corrected
            assert saved["reading"] == fixture_reading().model_dump()
            assert saved["personal"] == paper["personal"]
            await call(
                "save_review",
                paper_id=pid,
                version=saved["version"],
                metadata={"year": "2026"},
                reading={"scope": "核对全文"},
            )
            updated = payload(await call("get_paper", paper_id=pid))
            assert updated["meta"] == corrected | {"year": "2026"}
            assert updated["reading"] == saved["reading"] | {"scope": "核对全文"}
            assert (
                await client.call_tool(
                    "save_review",
                    {
                        "paper_id": pid,
                        "version": updated["version"],
                        "reading": {"points": []},
                    },
                )
            ).isError
            assert "mark_cited" not in names
            # Simulate a legacy protected card from an older release.
            Library(home).update(
                pid, Edit(version=updated["version"], collection=Collection(cited=True))
            )
            evidence = payload(await call("search_knowledge", query=pid + " PDF 1"))
            assert evidence["total"] == 1 and evidence["items"][0]["point_index"] == 0
            await call(
                "add_paper",
                metadata={"title": "无原文", "doi": "10.1234/test"},
                confirmed=True,
            )
            assert payload(await call("pending_papers", queue="missing"))["result"] == [
                "L000002"
            ]
            conflict = await client.call_tool(
                "save_review",
                {
                    "paper_id": pid,
                    "version": updated["version"] + 1,
                    "metadata": {"doi": "10.1234/test"},
                    "reading": {},
                },
            )
            assert conflict.isError and "L000002" in conflict.content[0].text
            local = Library(home)
            folder = make_md(local.inbox / "缺图")
            (folder / "auto" / "full.md").write_text("![x](fig.png)", encoding="utf8")
            await call("import_inbox", filename=folder.name)
            md_id = "L000003"
            assert payload(await call("get_sources", paper_id=md_id))[
                "broken_links"
            ] == ["fig.png"]
            local.update(md_id, Edit(version=1, collection=Collection(cited=True)))
            for queue in ("pending", "citation_pdf"):
                assert payload(await call("pending_papers", queue=queue))["result"] == [
                    md_id
                ]
            doc = make_pdf(local.inbox / "复核.pdf")
            with doc.open("ab") as f:
                f.write(b"\n% different paper")
            await call("import_inbox", filename=doc.name)
            review_id = "L000004"
            await call(
                "save_review",
                paper_id=review_id,
                version=1,
                reading=fixture_reading().model_dump(),
            )
            local.release(review_id, 2)
            assert not doc.exists()
            make_pdf(doc)
            with doc.open("ab") as f:
                f.write(b"\n% revised")
            await call("import_inbox", filename=doc.name, attach_to=review_id)
            assert payload(await call("pending_papers", queue="review"))["result"] == [
                review_id
            ]
            result = payload(
                await call(
                    "save_review",
                    paper_id=review_id,
                    version=4,
                    reading={},
                    confirm_review=True,
                )
            )
            assert not result["review_required"]
            make_md(local.inbox / "批量收件")
            (local.inbox / "批量收件" / "auto" / "full.md").write_text(
                "# New batch paper", encoding="utf8"
            )
            (local.inbox / "demo.pdf").write_bytes(local.pdf(pid).read_bytes())
            imported = payload(
                await call(
                    "import_batch", filenames=["批量收件", "not-found.pdf", "demo.pdf"]
                )
            )
            assert [x.get("result") for x in imported["results"]] == [
                "created",
                None,
                "duplicate",
            ]
            assert not imported["results"][1]["ok"]
            translated = make_md(local.inbox / "自译文")
            (translated / "auto/full.md").write_text("译文示例", encoding="utf8")
            Image.new("RGB", (32, 32), "blue").save(translated / "auto/images/图 1.jpg")
            pdf = make_pdf(translated / "中文.pdf")
            with pdf.open("ab") as f:
                f.write(b"\n% translation")
            assert (
                await client.call_tool(
                    "import_inbox", {"filename": translated.name, "translation": True}
                )
            ).isError
            await call(
                "import_inbox",
                filename=translated.name,
                attach_to=pid,
                translation=True,
            )
            assert not translated.exists()
            assert local.pdf(pid, True).name == "【译文】中文.pdf"
            tr = {"paper_id": pid, "translation": True}
            assert payload(await call("get_brief", paper_id=pid))["translation"][
                "has_md"
            ]
            assert payload(await call("get_sources", **tr))["pdf"] != source["pdf"]
            assert payload(await call("read_markdown", **tr))["text"] == "译文示例"
            assert (
                "Street temperature"
                in payload(await call("read_markdown", paper_id=pid))["text"]
            )
            translated_image = await call("view_md_image", **tr, ref="images/图 1.jpg")
            original_image = await call(
                "view_md_image", paper_id=pid, ref="images/图 1.jpg"
            )
            assert translated_image.content[0].data != original_image.content[0].data
            assert (await call("view_pdf_page", **tr, page=1)).content[
                0
            ].type == "image"

    asyncio.run(exercise())
    out = subprocess.check_output(
        [sys.executable, "-m", "cli", "search", "植被"], env=env, cwd=ROOT
    )
    assert "L000001" in out.decode()
    assert Library(home).get("L000001")["collection"]["cited"]


def test_originals(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "中文目录")
    (folder / "ignore.json").write_text("{}")
    (folder / "demo_layout.pdf").write_bytes(b"annotated")
    assert lib.inbox_files() == [folder.name]
    d = lib.ingest(path=folder)["paper"]
    pid = d["id"]
    assert d["local"] and d["has_md"] and not d["has_pdf"]
    assert lib.ingest(path=folder)["result"] == "duplicate"
    assert lib.read_md(pid, limit=4)["next_offset"] == 4
    assert (
        lib.read_md(pid, offset=4)["text"] == lib.md(pid).read_text(encoding="utf8")[4:]
    )
    for ref in [
        "../../unrelated.png",
        "images/%2E%2E/../secret.png",
        "https://example.org/x.jpg",
        "/images/图 1.jpg",
        "C:/private.png",
    ]:
        with pytest.raises(ValueError):
            lib.figure(pid, ref)
    original = make_pdf(folder / "demo_origin.pdf")
    result = lib.ingest(path=folder)
    assert result["result"] == "attached" and result["paper"]["has_pdf"]
    assert lib.search()["total"] == 1
    assert lib.pdf(pid).read_bytes() == original.read_bytes()
    with ZipFile(lib.home / "05_备份" / legacy_backup(lib)) as z:
        assert not any("ignore.json" in name for name in z.namelist())
        z.extractall(tmp_path / "restored")
    restored = Library(tmp_path / "restored")
    assert restored.get(pid) == lib.get(pid)
    assert restored.figure(pid, "images/图 1.jpg").is_file()
    assert restored.pdf(pid).read_bytes() == original.read_bytes()
    d = lib.update(pid, Edit(version=2, reading=fixture_reading()))
    before = lib.md(pid)
    assert not lib.release(pid, d["version"])["local"]
    assert not before.exists() and original.exists()
    assert lib.ingest(path=folder)["paper"]["id"] == pid
    lib.figure(pid, "images/图 1.jpg").unlink()
    assert lib.sources(pid)["missing_images"] == ["images/图 1.jpg"]
    assert lib.sources(pid)["pdf"]
    with pytest.raises(Conflict):
        lib.release(pid, lib.get(pid)["version"])
    assert lib.pdf(pid).exists()


def test_folder_import(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "MinerU")
    make_pdf(folder / "原文.pdf")
    with TestClient(
        build_app(tmp_path), base_url="http://localhost", headers={"X-LitMind": "1"}
    ) as c:

        def upload(names):
            files = []
            for n in names:
                files.extend([("files", ("data", b"# paper")), ("paths", (None, n))])
            return c.post("/api/md-folder", files=files)

        for files in [
            ["a/../file.md"],
            ["C:/a.md"],
            ["/outside.md"],
            ["a/x.md", "a/y.md"],
            ["a/sub/file.png"],
        ]:
            assert upload(files).status_code == 422
        assert lib.search()["total"] == 0
        d = c.post("/api/inbox", params={"name": "MinerU"}).json()["paper"]
        assert d["has_pdf"] and d["has_md"]
        assert (
            "Street temperature" in c.get("/api/papers/" + d["id"] + "/source-md").text
        )
        assert upload(["folder/full.md"]).json()["paper"]["has_md"]
        assert lib.search()["total"] == 2


def test_v1_pdf_upgrade_and_md_without_images(tmp_path):
    lib = Library.create(tmp_path)
    old = lib.ingest(path=make_pdf(lib.inbox / "old.pdf"))["paper"]
    pid = old["id"]
    with lib.session(True) as c:
        c.execute("DROP INDEX papers_md")
        for column in ("md_manifest", "md_dir", "md_digest"):
            c.execute(f"ALTER TABLE papers DROP COLUMN {column}")
        c.execute("PRAGMA user_version=1")
    upgraded = Library(tmp_path)
    assert upgraded.get(pid) == old
    folder = upgraded.inbox / "旧文献"
    folder.mkdir()
    (folder / "full.md").write_text("![缺图](images/fig1.png)", encoding="utf-8")
    d = upgraded.ingest(path=folder, target=pid)["paper"]
    assert d["version"] == old["version"] + 1
    assert d["has_pdf"] and d["has_md"]
    sources = upgraded.sources(pid)
    assert sources["images"] == [] and Path(sources["pdf"]).exists()
    with pytest.raises(ValueError):
        upgraded.figure(pid, "images/fig1.png")
    upgraded.update(
        pid,
        Edit(
            version=d["version"],
            reading=fixture_reading(),
            collection=Collection(cited=True),
        ),
    )
    with pytest.raises(Conflict):
        upgraded.release(pid, d["version"] + 1)
    assert upgraded.md(pid).exists() and upgraded.pdf(pid).exists()
