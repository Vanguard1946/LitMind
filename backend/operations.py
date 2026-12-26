"""Explicit, versioned operations on selected papers. No unattended purging."""

import io
import json
import sqlite3
from datetime import UTC, datetime
from typing import Literal
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from pydantic import Field, model_validator

from . import history, recycle
from .archive import remove_empty_dirs, stage_and_remove
from .errors import Conflict
from .export import markdown
from .inbox import finish_transfer
from .models import Edit, Record
from .workspace import guarded


class Selection(Record):
    id: str = Field(pattern=r"^L[0-9]{6,12}$")
    version: int = Field(ge=1)


class Batch(Record):
    items: list[Selection] = Field(min_length=1, max_length=1000)
    action: Literal[
        "favorite",
        "unfavorite",
        "discipline",
        "keyword",
        "status",
        "release",
        "trash",
        "restore",
        "export",
    ]
    confirmed: Literal[True]
    value: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def check_items(self):
        if len({x.id for x in self.items}) != len(self.items):
            raise ValueError("选择中存在重复编号")
        if self.action in ("keyword", "discipline", "status") and not self.value:
            raise ValueError("请填写批量修改的内容")
        return self


class Destroy(Selection):
    confirm_id: str


def check_version(r, version):
    if r["version"] != version:
        raise Conflict("版本已变化，请刷新后重选")


def upgrade(c):
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    if "trashed_at" not in {x["name"] for x in c.execute("pragma table_info(papers)")}:
        c.execute("alter table papers add column trashed_at text")
        c.execute("alter table papers add column purged integer not null default 0")
    c.execute("pragma user_version=5")


def protect(row):
    if any(json.loads(row["data"])["collection"].values()):
        raise Conflict("收藏或已引用的文献受保护")


def purge_blockers(c):
    reasons = {}
    for row in c.execute(
        "select data from reflections union all select data from reflection_history"
    ):
        for pid in json.loads(row["data"])["papers"]:
            reasons[pid] = "随记或随记历史仍关联该文献"
    for row in c.execute(
        "select distinct merged_into from papers where merged_into is not null"
    ):
        reasons[f"L{row[0]:06}"] = "有旧编号指向该文献，请保留主卡"
    return reasons


class Operations:
    def trash_list(self):
        with self.session() as c:
            items = []
            blocked = purge_blockers(c)
            for r in c.execute(
                "select * from papers where trashed_at is not null and not purged order by trashed_at desc,id desc"
            ):
                card = json.loads(r["data"])
                items.append(
                    {
                        "id": f"L{r['id']:06}",
                        "title": card["meta"]["title"],
                        "version": r["version"],
                        "date": r["trashed_at"],
                        "pdf": bool(r["filename"]),
                        "md": bool(r["md_dir"]),
                        "translation": bool(r["tr_filename"] or r["tr_md_dir"]),
                        "files": [
                            r[k]
                            for k in ("filename", "md_dir", "tr_filename", "tr_md_dir")
                            if r[k]
                        ],
                        "blocked": blocked.get(f"L{r['id']:06}", "")
                        if r["in_bin"]
                        else "旧版附件尚未移入，请还原并核对原文后重试",
                    }
                )
            return items

    @guarded
    def recycle(self, item, restore=False):
        try:
            with self.session(True) as c:
                r = self.row(c, item.id, bin_access=restore)
                if restore and not r["trashed_at"]:
                    raise Conflict("该记录不在回收站")
                check_version(r, item.version)
                if not restore:
                    protect(r)
                stamp = datetime.now(UTC).isoformat(timespec="seconds")
                history.snapshot(c, r, stamp, "还原文献" if restore else "移入回收站")
                if not restore or r["in_bin"]:
                    recycle.move_locked(self, r)
                c.execute(
                    "update papers set trashed_at=?,in_bin=?,updated=?,version=version+1 where id=?",
                    (None if restore else stamp, not restore, stamp, r["id"]),
                )
        finally:
            recycle.finish_move(self)

    @guarded
    def purge(self, item):
        if item.confirm_id != item.id:
            raise ValueError("确认编号不匹配")
        try:
            with self.session(True) as c:
                r = self.row(c, item.id, bin_access=True)
                check_version(r, item.version)
                if not r["trashed_at"]:
                    raise Conflict("请先移入回收站")
                if not r["in_bin"]:
                    raise Conflict("附件尚未移入回收站，请先还原并核对原文")
                protect(r)
                reason = purge_blockers(c).get(f"L{r['id']:06}")
                if reason:
                    raise Conflict(reason)
                if r["filename"] or r["md_dir"] or r["tr_filename"] or r["tr_md_dir"]:
                    stage_and_remove(self, r)
                c.execute("delete from history where paper=?", (r["id"],))
                # Retain a vacant identifier so SQLite cannot reuse the old paper number.
                c.execute(
                    """update papers set data='{}',purged=1,in_bin=0,doi=null,filename=null,digest=null,pages=null,
                       md_dir=null,md_digest=null,md_manifest=null,
                       tr_filename=null,tr_digest=null,tr_pages=null,tr_md_dir=null,tr_md_digest=null,
                       tr_md_manifest=null,version=version+1 where id=?""",
                    (r["id"],),
                )
        except Conflict:
            raise
        except (OSError, sqlite3.Error, ValueError, BadZipFile) as exc:
            with self.session(True):
                pass
            raise Conflict(f"未能删除，已停止。{exc}") from exc
        with self.session(True):
            pass
        remove_empty_dirs(self, r)

    def apply_batch(self, job):
        if job.action == "export":
            out = io.BytesIO()
            with ZipFile(out, "w", ZIP_DEFLATED) as z:
                for x in job.items:
                    d = self.get(x.id)
                    check_version(d, x.version)
                    if x.id != d["id"]:
                        raise Conflict("编号已合并，请刷新选择")
                    z.writestr(x.id + ".md", markdown(d, [], private=False))
            return out.getvalue()
        results = []
        for x in job.items:
            try:
                self.apply_one(x, job.action, job.value)
                results.append({"id": x.id, "ok": True})
            except (OSError, ValueError, sqlite3.Error) as exc:
                results.append({"id": x.id, "ok": False, "error": str(exc)})
        return {"results": results}

    def apply_one(self, x, action, value):
        if action in ("trash", "restore"):
            return self.recycle(x, action == "restore")
        if action == "release":
            return self.release(x.id, x.version)
        d = self.get(x.id)
        check_version(d, x.version)
        if action in ("favorite", "unfavorite"):
            patch = {"collection": {"favorite": action == "favorite"}}
        elif action == "status":
            patch = {"personal": {"status": value}}
        elif action == "keyword":
            words = d["meta"]["keywords"]
            patch = {"meta": {"keywords": words if value in words else [*words, value]}}
        elif action == "discipline":
            patch = {"meta": {"discipline": value}}
        else:
            raise ValueError("操作无效")
        self.update(x.id, Edit(version=x.version, **patch))

    @guarded
    def take_inbox(self, name, *, target=None, translation=False):
        source = self.inbox_file(name)
        result = self.ingest(
            path=source,
            title=source.stem,
            target=target,
            translation=translation,
            include_auxiliary=True,
        )
        if result["result"] == "duplicate":
            result["warning"] = "重复文件留在收件箱"
        else:
            try:
                finish_transfer(self, name, result["paper"], translation)
            except (OSError, ValueError, sqlite3.Error) as exc:
                result["warning"] = f"已入库，收件箱未完全移出。{exc}"
        return result

    def take_many(self, names):
        if not 1 <= len(names) <= 1000 or len(names) != len(set(names)):
            raise ValueError("请指定 1–1000 个不重复的收件箱条目")
        results = []
        for name in names:
            try:
                result = self.take_inbox(name)
                results.append(
                    {
                        "name": name,
                        "id": result["paper"]["id"],
                        "result": result["result"],
                        "warning": result.get("warning"),
                        "ok": True,
                    }
                )
            except (OSError, ValueError, sqlite3.Error) as exc:
                results.append({"name": name, "error": str(exc), "ok": False})
        return {"results": results}
