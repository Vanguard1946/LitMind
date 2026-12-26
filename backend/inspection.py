"""Validate an isolated database and compare its registrations with local files."""

import hashlib
import json

from .attachments import source_row
from .integrity import (
    DATABASE,
    TRASH,
    _state,
    bin_folder,
    check_db,
    source_files,
    storage_root,
    summary,
)
from .models import Card, Reflection
from .originals import check_name, checksum, linked, member


def validate(c, report):
    check_db(c)
    meta = summary(c)
    legacy = report["format"] == 1
    if not legacy and any(report[k] != v for k, v in meta.items()):
        raise ValueError("数据库与清单统计不一致")
    registered = set()
    files = {DATABASE}
    for row in c.execute(
        "select * from papers where merged_into is null and not purged"
    ):
        pid = f"L{row['id']:06}"
        registered.add(pid)
        card = Card.model_validate_json(row["data"])
        if legacy:
            desc = report["papers"][pid]
            if (
                bool(row["trashed_at"]) != bool(desc.get("trash"))
                or card.collection.cited != desc["cited"]
            ):
                raise ValueError("旧清单与文献状态不符")
        for translated in (False, True):
            src = source_row(row, translated)
            prefix = "tr_" if translated else ""
            if legacy and (
                desc.get(prefix + "pdf", "none")
                != _state(src["filename"], src["digest"])
                or desc.get(prefix + "md", "none")
                != _state(src["md_dir"], src["md_digest"])
            ):
                raise ValueError("旧清单与附件状态不符")
            if src["filename"]:
                check_name(src["filename"])
            if src["md_dir"]:
                check_name(src["md_dir"])
                doc = json.loads(src["md_manifest"])
                for name in doc["files"]:
                    for part in name.split("/"):
                        check_name(part)
                if doc["files"][doc["main"]] != src["md_digest"]:
                    raise ValueError("正文清单与记录不符")
            if legacy:
                root = f"{TRASH}/{pid}" if row["in_bin"] else "02_原文收藏"
                entries = {}
                if src["filename"]:
                    entries[src["filename"]] = src["digest"]
                if src["md_dir"]:
                    entries.update(
                        {src["md_dir"] + "/" + k: v for k, v in doc["files"].items()}
                    )
                for name, digest in entries.items():
                    key = f"{root}/{name}"
                    entry = report["files"][key]
                    if entry["id"] != pid or entry["sha256"] != digest:
                        raise ValueError("旧备份附件登记不一致")
                    files.add(key)
    if legacy and (
        registered != set(report["papers"]) or files != set(report["files"])
    ):
        raise ValueError("旧备份清单不一致")
    for row in c.execute("select data from reflections"):
        item = Reflection.model_validate_json(row[0])
        if not set(item.papers) <= registered:
            raise ValueError("随记引用无效文献")
    for table in ("history", "reflection_history"):
        for row in c.execute(f"select data from {table}"):
            json.loads(row[0])
    return meta


def walk(folder):
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if linked(path):
                yield path
            elif path.is_dir():
                yield from walk(path)
            elif path.is_file():
                yield path


def audit(lib, c):
    issues = []
    seen = set()
    registered = set()
    checked = 0
    for r in c.execute(
        "select * from papers where merged_into is null and not purged order by id"
    ):
        root = storage_root(lib, r)
        other = lib.pdfs if r["in_bin"] else bin_folder(lib, r)
        pid = f"L{r['id']:06}"
        if not r["filename"] and json.loads(r["data"])["collection"]["cited"]:
            issues.append(
                {"id": pid, "role": "原文", "path": "", "reason": "已引用，待补 PDF"}
            )
        for tr in (False, True):
            for file, digest in source_files(root, source_row(r, tr)):
                checked += 1
                alternate = member(other, file.relative_to(root).as_posix())
                reason = None
                registered.add(file)
                if file in seen:
                    reason = "重复登记"
                elif alternate.exists():
                    registered.add(alternate)
                    reason = "两处均有文件" if file.exists() else "位置冲突"
                elif not file.exists():
                    reason = "缺失"
                elif not file.is_file() or checksum(file) != digest:
                    reason = "内容已变化"
                seen.add(file)
                if reason:
                    issues.append(
                        {
                            "id": pid,
                            "role": "译文" if tr else "原文",
                            "reason": reason,
                            "path": file.relative_to(lib.home).as_posix(),
                            "alternate": alternate.relative_to(lib.home).as_posix()
                            if alternate.exists()
                            else "",
                        }
                    )
    for root in (lib.pdfs, lib.trash):
        for path in walk(root):
            if path not in registered:
                issues.append(
                    {
                        "id": "",
                        "role": "",
                        "path": path.relative_to(lib.home).as_posix(),
                        "reason": "未登记",
                    }
                )
    blocked = any(
        i["reason"] not in ("缺失", "未登记", "已引用，待补 PDF") for i in issues
    )
    return {"checked": checked, "issues": issues, "blocked": blocked}


def changes(c, other):
    def index(db, table):
        result = {}
        for row in db.execute(f"select * from {table} order by id"):
            if table == "papers" and (row["purged"] or row["merged_into"]):
                continue
            key = f"L{row['id']:06}" if table == "papers" else f"随记 {row['id']}"
            result[key] = hashlib.sha256(repr(tuple(row)).encode()).digest()
        return result

    a = index(c, "papers") | index(c, "reflections")
    b = index(other, "papers") | index(other, "reflections")
    return {
        "removed": sorted(a.keys() - b.keys()),
        "added": sorted(b.keys() - a.keys()),
        "changed": sorted(k for k in a.keys() & b.keys() if a[k] != b[k]),
    }
