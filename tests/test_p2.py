from zipfile import ZipFile

import pytest

from backend.library import Conflict, Library
from backend.models import Collection, Edit, Metadata, Personal, Reflection
from tests.test_litmind import fixture_reading, make_md, make_pdf
from tests.test_workflow import client, duplicate


def test_server_pages_and_facets(tmp_path):
    lib = Library.create(tmp_path)
    for i in range(61):
        lib.ingest(
            meta=Metadata(
                title=f"论文{i}",
                year=str(1900 + i),
                discipline="生态" if i % 2 == 0 else "力学",
            )
        )
    with client(tmp_path) as c:
        overview = c.get("/api/overview").json()
        assert overview["counts"]["待补原文"] == 61 and set(
            overview["disciplines"]
        ) == {"生态", "力学"}
        first = c.get("/api/papers").json()
        assert first["total"] == 61 and len(first["items"]) == 50
        assert len(c.get("/api/papers?offset=50").json()["items"]) == 11
        page = c.get(
            "/api/papers",
            params={
                "q": "论文",
                "section": "待补原文",
                "discipline": "生态",
                "sort_year": True,
                "offset": 1,
                "limit": 3,
            },
        ).json()
        assert page["total"] == 31 and [r["meta"]["year"] for r in page["items"]] == [
            "1958",
            "1956",
            "1954",
        ]
        assert c.get("/api/papers", params={"source": "有原文"}).json()["total"] == 0
        assert c.get("/api/papers?limit=10000").status_code == 422


def test_brief_sources_and_continuation(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "folder")
    doc = folder / "auto" / "full.md"
    expected = "甲乙😀\n章节\n" * 4500 + "结尾"
    doc.write_bytes(b"\xef\xbb\xbf" + expected.replace("\n", "\r\n").encode())
    for n in range(15):
        (doc.parent / "images" / f"{n}.jpg").write_bytes(b"test")
    pid = lib.ingest(path=folder, meta=Metadata(title="标题", abstract="摘要"))[
        "paper"
    ]["id"]
    lib.update(pid, Edit(version=1, personal=Personal(notes="私密")))
    brief = lib.brief(pid)
    assert (
        brief["image_count"] == 16
        and "私密" not in str(brief)
        and "摘要" not in str(brief)
    )
    assert lib.brief(pid, True)["meta"]["abstract"] == "摘要"
    first = lib.sources(pid, offset=0, limit=10)
    rest = lib.sources(pid, offset=first["next_offset"], limit=10)
    assert len(first["images"]) == 10 and rest["next_offset"] is None
    assert len(set(first["images"] + rest["images"])) == 16
    chars = []
    offset = 0
    while offset is not None:
        part = lib.read_md(pid, offset, 997)
        chars.append(part["text"])
        offset = part["next_offset"]
    assert "".join(chars) == expected
    assert lib.read_md(pid, 997, 45)["text"] == expected[997:1042]
    with pytest.raises(ValueError):
        lib.read_md(pid, len(expected) + 1)
    lib.md(pid).write_text("X" * 2000, encoding="utf8")
    with pytest.raises(Conflict, match="正文内容已变化"):
        lib.read_md(pid, 997, 45)


def test_history_restore_protects_citation_and_files(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="原题"))["paper"]["id"]
    lib.ingest(path=make_pdf(lib.inbox / "paper.pdf"), target=pid)
    assert "粗读" in lib.get(pid)["release_blocker"]
    d = lib.update(
        pid, Edit(version=2, reading=fixture_reading(), meta={"title": "更新后"})
    )
    assert not d["release_blocker"]
    lib.release(pid, 3)
    lib.update(
        pid,
        Edit(
            version=4,
            personal=Personal(notes="研究笔记"),
            collection=Collection(cited=True),
        ),
    )
    with client(tmp_path) as c:
        url = "/api/papers/" + pid
        history = c.get(url + "/history").json()
        assert [r["version"] for r in history] == [4, 3, 2, 1]
        assert history[1]["action"] == "轻量归档" and history[1]["attachments"]["pdf"]
        assert (
            history[-1]["action"] == "补充原文"
            and not history[-1]["attachments"]["pdf"]
        )
        assert history[2]["data"]["meta"]["title"] == "原题"

        def restore(old, version, confirmed=True):
            return c.post(
                url + "/restore",
                json={"snapshot": old, "version": version, "confirmed": confirmed},
            )

        assert restore(1, 5, False).status_code == 422
        assert restore(1, 4).status_code == 409
        d = restore(1, 5).json()
        assert d["version"] == 6 and d["meta"]["title"] == "原题"
        assert d["collection"]["cited"] and not d["local"]
        reverted = restore(5, 6).json()
        assert reverted["personal"]["notes"] == "研究笔记" and reverted["version"] == 7
        assert c.get(url + "/history").json()[0]["action"] == "恢复版本"
    assert (lib.inbox / "paper.pdf").exists()


def test_private_export_and_reflection_history(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="标题"))["paper"]["id"]
    lib.update(
        pid,
        Edit(
            version=1,
            reading=fixture_reading(),
            personal=Personal(status="已精读", notes="私有笔记"),
            discussion="内部讨论",
        ),
    )
    item = Reflection(
        category="科研灵感", text="独立灵感", papers=[pid], status="待探索"
    )
    rid = lib.reflect(item)["id"]
    lib.reflect(item.model_copy(update={"progress": "验证中"}), rid, 1)
    with client(tmp_path) as c:
        url = f"/api/reflections/{rid}"
        assert c.get(url + "/history").json()[0]["data"]["progress"] == ""
        assert (
            c.post(
                url + "/restore", json={"snapshot": 1, "version": 1, "confirmed": True}
            ).status_code
            == 409
        )
        restored = c.post(
            url + "/restore", json={"snapshot": 1, "version": 2, "confirmed": True}
        ).json()
        assert restored["version"] == 3 and restored["progress"] == ""
        assert c.get(url + "/history").json()[0]["data"]["progress"] == "验证中"
        export = f"/api/papers/{pid}/markdown"
        public = c.get(export + "?private=false").text
        private = c.get(export + "?private=true").text
        for secret in ("私有笔记", "内部讨论", "独立灵感", "个人已精读"):
            assert secret not in public and secret in private
        assert "植被样本" in public
    with ZipFile(tmp_path / "05_备份" / lib.backup()) as z:
        z.extractall(tmp_path / "restored")
    with client(tmp_path / "restored") as c:
        assert len(c.get(url + "/history").json()) == 2


def test_history_merged_reflection(tmp_path):
    lib = Library.create(tmp_path)
    target, src = duplicate(lib)
    with client(tmp_path) as c:
        result = c.post(
            "/api/papers/" + src + "/merge",
            json={
                "target": target,
                "target_version": 2,
                "confirmed": True,
                "edit": {"version": 2, "meta": {"doi": "10.1234/field"}},
            },
        )
        assert result.status_code == 200
        url = "/api/reflections/1"
        assert src in c.get(url + "/history").json()[0]["data"]["papers"]
        r = c.post(
            url + "/restore", json={"snapshot": 1, "version": 2, "confirmed": True}
        )
        assert r.json()["papers"] == [target]
        assert (
            c.post(
                "/api/papers/" + src + "/restore",
                json={"snapshot": 1, "version": 3, "confirmed": True},
            ).status_code
            == 409
        )


def test_restore_doi_and_version_safety(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="原题", doi="10.1234/first"))["paper"]["id"]
    lib.update(pid, Edit(version=1, meta={"doi": "10.1234/cited"}))
    lib.ingest(meta=Metadata(title="其他记录", doi="10.1234/first"))
    with client(tmp_path) as c:
        url = f"/api/papers/{pid}/restore"
        body = {"snapshot": 1, "version": 2, "confirmed": True}
        assert c.post(url, json=body).status_code == 409
        assert lib.get(pid)["version"] == 2
        lib.update(pid, Edit(version=2, collection=Collection(cited=True)))
        d = c.post(url, json=body | {"version": 3}).json()
        assert d["collection"]["cited"] and d["meta"]["doi"] == "10.1234/cited"


def test_v3_history_upgrade_and_rollback(tmp_path):
    lib = Library.create(tmp_path)
    pid = lib.ingest(meta=Metadata(title="原题"))["paper"]["id"]
    lib.update(pid, Edit(version=1, meta={"title": "新题"}))
    with lib.session(True) as c:
        c.execute("drop table reflection_history")
        c.execute("alter table history drop column attachments")
        c.execute("alter table history drop column action")
        c.execute("pragma user_version=3")
    upgraded = Library(tmp_path)
    old = upgraded.versions(pid)[0]
    assert old["data"]["meta"]["title"] == "原题" and old["attachments"] is None
    with client(tmp_path) as c:
        response = c.post(
            f"/api/papers/{pid}/restore",
            json={"version": 2, "snapshot": 1, "confirmed": True},
        )
        assert response.json()["meta"]["title"] == "原题"
    assert Library(tmp_path).versions(pid)[0]["data"]["meta"]["title"] == "新题"


def test_restore_old_evidence_after_image_change(tmp_path):
    lib = Library.create(tmp_path)
    folder = make_md(lib.inbox / "md")
    pid = lib.ingest(path=folder)["paper"]["id"]
    lib.update(pid, Edit(version=1, reading=fixture_reading()))
    lib.release(pid, 2)
    with (folder / "auto" / "images" / "图 1.jpg").open("ab") as out:
        out.write(b"changed")
    lib.ingest(path=folder)
    lib.update(pid, Edit(version=4, confirm_review=True))
    with client(tmp_path) as c:
        restored = c.post(
            f"/api/papers/{pid}/restore",
            json={"version": 5, "snapshot": 2, "confirmed": True},
        ).json()
        assert restored["review_required"] and restored["has_md"]
