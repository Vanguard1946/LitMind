"""Regression coverage of v0.1.0 audit P1 findings, using isolated libraries."""

import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from backend.export import markdown
from backend.library import Conflict, Library
from backend.models import Collection, Edit, Metadata, Personal, Reflection
from backend.web import build_app
from tests.legacy_backup import make_backup as legacy_backup
from tests.test_litmind import fixture_reading, make_md, make_pdf

DOI = "10.1234/field"


def client(folder):
    client = TestClient(
        build_app(folder), base_url="http://localhost", headers={"X-LitMind": "1"}
    )
    client.headers.update(
        {
            "X-LitMind-Generation": client.get("/api/library").headers[
                "X-LitMind-Generation"
            ]
        }
    )
    return client


def test_queues_and_cited_md(tmp_path):
    lib = Library.create(tmp_path)
    empty = lib.ingest(meta=Metadata(title="无原文"))["paper"]
    md = lib.ingest(path=make_md(lib.inbox / "仅 MD"))["paper"]
    pid = md["id"]
    assert empty["queue"] == "missing" and md["queue"] == "pending"
    card = lib.update(pid, Edit(version=1, collection=Collection(cited=True)))
    assert card["local"] and card["needs_citation_pdf"]
    assert lib.pending("missing") == [empty["id"]]
    assert lib.pending("citation_pdf") == lib.pending() == [pid]
    pdf = make_pdf(lib.inbox / "引用.pdf")
    lib.ingest(path=pdf, target=pid)
    assert lib.pending("citation_pdf") == []
    lib.update(pid, Edit(version=3, reading=fixture_reading()))
    assert lib.pending() == []
    lib.pdf(pid).unlink()
    assert lib.pending("citation_pdf") == [pid] and lib.get(pid)["local"]
    assert not lib.ingest(path=pdf)["paper"]["needs_citation_pdf"]


@pytest.mark.parametrize("kind", ["pdf", "md"])
def test_replaced_original(tmp_path, kind):
    lib = Library.create(tmp_path)
    src = (
        make_pdf(lib.inbox / "test.pdf") if kind == "pdf" else make_md(lib.inbox / "md")
    )
    pid = lib.ingest(path=src)["paper"]["id"]
    lib.update(
        pid, Edit(version=1, reading=fixture_reading(), personal=Personal(notes="留存"))
    )
    lib.release(pid, 2)
    assert not lib.ingest(path=src, target=pid)["paper"]["review_required"]
    lib.release(pid, 4)
    body = src if kind == "pdf" else src / "auto" / "full.md"
    with body.open("ab") as out:
        out.write(b"\n% changed")
    card = lib.ingest(path=src, target=pid)["paper"]
    assert card["review_required"] and card["personal"]["notes"] == "留存"
    assert lib.pending() == [pid] and lib.pending("review") == [pid]
    assert lib.knowledge()["items"][0]["review_required"]
    assert "待复核" in markdown(card, [])
    with pytest.raises(Conflict):
        lib.release(pid, 6)
    with pytest.raises(Conflict):
        lib.update(pid, Edit(version=6, collection=Collection(cited=True)))
    assert lib.update(pid, Edit(version=6, discussion="仍未核查"))["review_required"]
    assert not Library(tmp_path).update(pid, Edit(version=7, confirm_review=True))[
        "review_required"
    ]
    assert not lib.pending()


def test_broken_links_and_later_loss(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "观测")
    make_pdf(folder / "original.pdf")
    with (folder / "auto" / "full.md").open("a", encoding="utf8") as f:
        f.write("""
![missing](images/absent.png "失效")
![图][2]

[2]: images/ref.png

<img alt="fig" src='images/html.jpg'>

![remote](https://example.org/not-local.png)
`![ignored](images/code.png)`
""")
    pid = lib.ingest(path=folder)["paper"]["id"]
    s = lib.sources(pid)
    assert set(s["broken_links"]) == {
        "images/absent.png",
        "images/ref.png",
        "images/html.jpg",
    }
    assert s["missing_images"] == s["broken_links"] and not s["lost_images"]
    lib.figure(pid, "images/图 1.jpg").unlink()
    s = lib.sources(pid)
    assert s["lost_images"] == ["images/图 1.jpg"] and len(s["missing_images"]) == 4
    assert s["pdf"] and s["broken_links"] == lib.get(pid)["broken_links"]
    assert lib.ingest(path=folder)["result"] == "attached"
    assert lib.sources(pid)["missing_images"] == s["broken_links"]


def duplicate(lib):
    target = lib.ingest(meta=Metadata(title="主卡", doi=DOI))["paper"]["id"]
    src = lib.ingest(path=make_pdf(lib.inbox / "paper.pdf"))["paper"]["id"]
    for pid in [target, src]:
        lib.update(
            pid,
            Edit(
                version=1,
                personal=Personal(notes=pid + "笔记"),
                discussion=pid + "讨论",
                collection=Collection(cited=pid == target, favorite=pid == src),
                reading=fixture_reading(),
            ),
        )
    lib.reflect(
        Reflection(
            category="科学问题", status="未解决", text="待查", papers=[src, target]
        )
    )
    lib.reflect(
        Reflection(category="科研灵感", status="待探索", text="灵感", papers=[src])
    )
    return target, src


def test_doi_preview_merge_and_restore(tmp_path):
    lib = Library.create(tmp_path)
    target, src = duplicate(lib)
    draft = {"version": 2, "meta": {"doi": DOI, "authors": "作者甲"}}
    raw = lib.pdf(src).read_bytes()
    with client(tmp_path) as c:
        url = "/api/papers/" + src
        resp = c.patch(url, json=draft)
        assert resp.status_code == 409 and target in resp.json()["error"]
        preview = resp.json()["duplicate"]
        assert preview["id"] == target and preview["meta"]["title"] == "主卡"
        assert lib.search()["total"] == 2
        request = {
            "edit": draft,
            "target": target,
            "target_version": 2,
            "confirmed": False,
        }
        assert c.post(url + "/merge", json=request).status_code == 422
        request["confirmed"] = True
        result = c.post(url + "/merge", json=request)
        assert result.status_code == 200, result.text
        d = result.json()
        assert d["id"] == target and d["meta"]["authors"] == "作者甲"
        assert d["collection"] == {"favorite": True, "cited": True}
        assert d["has_pdf"] and not d["needs_citation_pdf"]
        assert c.post(url + "/merge", json=request).status_code == 409
        assert (
            c.patch(url, json={"version": 3, "discussion": "旧编号写入"}).status_code
            == 409
        )
    assert lib.search()["total"] == 1 and lib.get(src)["id"] == target
    assert lib.search(src)["items"][0]["id"] == target
    assert all(r["papers"] == [target] and r["version"] == 2 for r in lib.reflections())
    for pid in [src, target]:
        assert (
            pid + "笔记" in d["personal"]["notes"] and pid + "讨论" in d["discussion"]
        )
    assert lib.pdf(target).read_bytes() == raw
    with lib.session() as c:
        assert c.execute("select count(*) from history").fetchone()[0] == 4
    with ZipFile(tmp_path / "05_备份" / legacy_backup(lib)) as z:
        assert list(json.loads(z.read("manifest.json"))["papers"]) == [target]
        z.extractall(tmp_path / "restore")
    copy = Library(tmp_path / "restore")
    assert copy.get(src) == d and copy.pdf(target).read_bytes() == raw


@pytest.mark.parametrize(
    "case", ["stale_target", "stale_source", "both_pdf", "different_doi", "rollback"]
)
def test_block_unsafe_merge(tmp_path, case):
    lib = Library.create(tmp_path)
    target, src = duplicate(lib)
    if case == "both_pdf":
        other = make_pdf(lib.inbox / "other.pdf")
        with other.open("ab") as f:
            f.write(b"\n% other")
        lib.ingest(path=other, target=target)
    if case == "different_doi":
        lib.update(src, Edit(version=2, meta={"doi": "10.1234/other"}))
    if case == "rollback":
        with lib.session(True) as c:
            c.execute("""CREATE TRIGGER reject BEFORE UPDATE ON reflections
                BEGIN SELECT RAISE(ABORT,'test'); END""")
    a, b = lib.get(target), lib.get(src)
    request = {
        "edit": {
            "version": b["version"] - int(case == "stale_source"),
            "meta": {"doi": DOI},
        },
        "target": target,
        "target_version": a["version"] - int(case == "stale_target"),
        "confirmed": True,
    }
    with client(tmp_path) as c:
        res = c.post("/api/papers/" + src + "/merge", json=request)
        assert res.status_code == 409
    assert lib.get(target) == a and lib.get(src) == b and lib.search()["total"] == 2
    assert all(src in r["papers"] for r in lib.reflections())


def test_evidence_search(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="试验", issue="卷99(4)"))["paper"]["id"]
    reading = fixture_reading()
    reading.scope = "方法与附录"
    reading.points.insert(
        0,
        reading.points[0].model_copy(update={"location": "第3章 图8", "text": "别处"}),
    )
    lib.update(pid, Edit(version=1, reading=reading))
    assert lib.search("卷99 方法与附录")["total"] == 1
    q = pid + " PDF 1"
    assert lib.search(q)["items"][0]["match_point"] == 1
    hit = lib.knowledge(q)
    assert hit["total"] == 1 and hit["items"][0]["point_index"] == 1
    assert lib.knowledge("别处 PDF")["total"] == 0
    assert lib.knowledge("第3章 图8")["items"][0]["location"] == "第3章 图8"
    reading.points[0].location = "PDF 10"
    lib.update(pid, Edit(version=2, reading=reading, replace_points=True))
    assert lib.knowledge(pid + " PDF 1")["total"] == 1
    assert lib.search(pid + " PDF 1")["items"][0]["match_point"] == 1
    assert lib.search(pid + " PDF 10")["items"][0]["match_point"] == 0
    assert lib.search(pid + " PDF 11")["total"] == 0


def test_replaced_figure_only(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "原文")
    pid = lib.ingest(path=folder)["paper"]["id"]
    lib.update(pid, Edit(version=1, reading=fixture_reading()))
    lib.release(pid, 2)
    with (folder / "auto" / "images" / "图 1.jpg").open("ab") as f:
        f.write(b"changed")
    assert lib.ingest(path=folder)["paper"]["review_required"]


def test_v2_upgrade(tmp_path):
    lib = Library.create(tmp_path)
    target, src = duplicate(lib)
    md = make_md(lib.inbox / "原文")
    lib.ingest(path=md, target=src)
    cards = [lib.get(pid) for pid in [target, src]]
    refs = lib.reflections()
    pdf = lib.pdf(src).read_bytes()
    with lib.session(True) as c:
        c.execute("alter table papers drop column merged_into")
        c.execute("alter table papers drop column review_required")
        c.execute("pragma user_version=2")
        history = list(c.execute("select * from history"))
    for _ in range(2):
        copy = Library(tmp_path)
        assert [copy.get(pid) for pid in [target, src]] == cards
        assert copy.reflections() == refs and copy.pdf(src).read_bytes() == pdf
        assert copy.sources(src)["images"] == ["images/图 1.jpg"]
        with copy.session() as c:
            assert list(c.execute("select * from history")) == history
            assert c.execute("pragma user_version").fetchone()[0] == 8
            assert not list(c.execute("pragma foreign_key_check"))
