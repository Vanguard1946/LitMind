"""Collaborative reading uses synthetic sources in a temporary library only."""

import asyncio
import json
import os
import sys

import pytest
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from backend.close_reading import CloseReading
from backend.export import markdown
from backend.library import ROOT, Conflict
from backend.models import Edit, Personal, ReadingPatch, RestoreRequest
from mcp import ClientSession, StdioServerParameters
from tests.test_reliability import prepared


def point(text):
    return {"category": "研究方法", "text": text, "location": "图 1"}


def test_close_reading_mcp(tmp_path):
    lib, pid, _ = prepared(tmp_path / "协同精读")
    first = lib.update(pid, Edit(version=2, personal=Personal(status="阅读中")))

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", str(ROOT / "mcp/server.py")],
            cwd=str(tmp_path),
            env=dict(os.environ, LITMIND_HOME=str(lib.home), PYTHONUTF8="1"),
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            assert "save_close_reading" in {
                t.name for t in (await client.list_tools()).tools
            }

            async def save(version, changes, fail=False):
                result = await client.call_tool(
                    "save_close_reading",
                    {"paper_id": pid, "version": version, "changes": changes},
                )
                assert result.isError == fail, result.content
                if not fail:
                    return result.structuredContent or json.loads(
                        result.content[0].text
                    )

            async def read():
                result = await client.call_tool("get_paper", {"paper_id": pid})
                assert not result.isError
                return result.structuredContent or json.loads(result.content[0].text)

            for invalid in [
                {},
                {"notes": {"text": "未授权"}},
                {
                    "notes": {"authorized": False, "text": "拒绝"},
                    "discussion": "禁止部分写入",
                },
                {"notes": {"authorized": "true", "text": "非法授权"}},
                {"notes": {"authorized": True, "text": "  ", "mode": "replace"}},
                {"notes": {"authorized": True, "text": "错误", "status": "已精读"}},
                {
                    "points": [{"indices": [1], "point": point("越界")}],
                    "discussion": "丢弃",
                },
            ]:
                await save(first["version"], invalid, fail=True)
            assert await read() == first

            changes = {
                "discussion": "讨论结论：不能推断三维结构",
                "notes": {"authorized": True, "text": "个人判断需复验"},
                "points": [
                    {"indices": [0], "point": point("二维截面分析")},
                    {"point": point("比例尺标定")},
                ],
            }
            v = first["version"]
            result = await save(v, changes)
            assert result == {
                "id": pid,
                "version": v + 1,
                "changed": True,
                "point_count": 2,
            }
            saved = await read()
            assert saved["personal"] == {
                "status": "阅读中",
                "notes": "保留笔记\n\n个人判断需复验",
            }
            assert saved["discussion"] == "原讨论\n\n讨论结论：不能推断三维结构"
            assert saved["reading"] == first["reading"] | {
                "points": [
                    point("二维截面分析") | {"uses": ["方法借鉴"]},
                    point("比例尺标定") | {"uses": []},
                ]
            }
            assert lib.knowledge("二维截面")["total"] == 1
            assert lib.knowledge("RGB")["total"] == 0
            assert lib.versions(pid)[0]["version"] == v
            for private in ["个人判断需复验", "不能推断三维结构"]:
                assert private not in markdown(saved, [])
                assert private in markdown(saved, [], private=True)
            await save(v, changes, fail=True)
            assert not (await save(v + 1, changes))["changed"]
            assert await read() == saved
            await save(v + 1, {"discussion": "第二次讨论"})
            assert (await read())["personal"] == saved["personal"]
            await save(
                v + 2,
                {
                    "notes": {
                        "authorized": True,
                        "text": "重写后的笔记",
                        "mode": "replace",
                    }
                },
            )
            final = await read()
            assert final["personal"] == {"status": "阅读中", "notes": "重写后的笔记"}
            assert final["discussion"].endswith("第二次讨论")
            restored = lib.restore(
                pid, RestoreRequest(version=v + 3, snapshot=v, confirmed=True)
            )
            for key in ("personal", "reading", "discussion"):
                assert restored[key] == first[key]

    asyncio.run(exercise())


def test_merge_points_uses_original_positions(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    initial = lib.get(pid)["reading"]["points"]
    initial += [point("保留"), point("重复") | {"uses": ["候选引用"]}, point("待改")]
    old = lib.update(pid, Edit(version=2, reading=ReadingPatch(points=initial)))
    patch = CloseReading(
        points=[
            {"indices": [2, 0], "point": point("合并")},
            {"indices": [3], "point": point("已改") | {"uses": ["创新点"]}},
        ]
    )
    saved = lib.update(pid, patch.to_edit(old, old["version"]))
    assert saved["reading"]["points"] == [
        point("合并") | {"uses": ["方法借鉴", "候选引用"]},
        old["reading"]["points"][1],
        point("已改") | {"uses": ["创新点"]},
    ]
    assert saved["personal"] == old["personal"]
    assert saved["discussion"] == old["discussion"]


def test_bad_point_edit_rejected(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    card = lib.get(pid)
    for malformed in [
        {"indices": [-1], "point": point("负数")},
        {"indices": [False], "point": point("布尔值")},
        {"indices": [0], "point": point("无依据") | {"location": " "}},
        {"indices": [0]},
    ]:
        with pytest.raises(ValidationError):
            CloseReading(points=[malformed])
    change = {"indices": [0], "point": point("重复")}
    with pytest.raises(Conflict):
        CloseReading(points=[change, change]).to_edit(card, card["version"])
    assert lib.get(pid) == card


def test_source_review_and_concurrent_edit(tmp_path):
    lib, pid, _ = prepared(tmp_path)
    card = lib.get(pid)
    changes = CloseReading(discussion="新增", points=[{"point": point("新增")}])
    for flag in [{"review_required": True}, {"local": False}]:
        with pytest.raises(Conflict):
            changes.to_edit(card | flag, card["version"])
    edit = changes.to_edit(card, card["version"])
    newer = lib.update(
        pid, Edit(version=card["version"], personal=Personal(notes="网页修改"))
    )
    with pytest.raises(Conflict):
        lib.update(pid, edit)
    assert lib.get(pid) == newer
