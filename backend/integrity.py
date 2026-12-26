"""Integrity-checked snapshots and recovery for the library's managed copies."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .attachments import source_row
from .originals import checksum, member, safe_file

DATABASE = "03_数据库/library.db"
MANIFEST = "manifest.json"
TRASH = "08_回收站"


def bin_folder(lib, row):
    return safe_file(safe_file(lib.home, TRASH), f"L{row['id']:06}")


def storage_root(lib, row):
    # v0.2.3 and earlier stored even trashed attachments in the active folder.
    if "in_bin" in row.keys() and row["in_bin"]:  # noqa: SIM118 - sqlite3.Row iterates values
        if not row["trashed_at"]:
            raise ValueError("附件位置与回收站状态不符")
        return bin_folder(lib, row)
    return safe_file(lib.home, "02_原文收藏")


def attachments(root, row, *, include_translation=True):
    """Enumerate expected files from SQLite, even if absent on disk."""
    yield from source_files(root, row)
    if include_translation:
        yield from source_files(root, source_row(row, True))


def source_files(root, row):
    if row["filename"]:
        yield safe_file(root, row["filename"]), row["digest"]
    if row["md_dir"]:
        folder = safe_file(root, row["md_dir"])
        for name, digest in json.loads(row["md_manifest"])["files"].items():
            yield member(folder, name), digest


def _zip_digest(z, name):
    with z.open(name) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _state(name, digest):
    if name:
        return "registered"
    return "archived" if digest else "none"


def summary(c):
    state = c.execute("select uid from library_state").fetchone()
    n, trash = c.execute(
        "select count(*),count(trashed_at) from papers where merged_into is null and not purged"
    ).fetchone()
    return {
        "uid": state[0],
        "schema": c.execute("pragma user_version").fetchone()[0],
        "papers": n - trash,
        "trash": trash,
        "reflections": c.execute("select count(*) from reflections").fetchone()[0],
    }


def check_db(c):
    if (
        c.execute("pragma integrity_check").fetchall()[0][0] != "ok"
        or c.execute("pragma foreign_key_check").fetchone()
    ):
        raise ValueError("数据库完整性检查失败")


def make_backup(lib, *, before=False):
    folder = safe_file(lib.base, "05_备份")
    folder.mkdir(exist_ok=True)
    stamp = datetime.now().astimezone()
    prefix = "BeforeRestore" if before else "Database"
    name = f"LitMind-{prefix}-{stamp:%Y%m%d-%H%M%S}-{uuid4().hex[:10]}.zip"
    temp = safe_file(lib.temp, uuid4().hex + ".db")
    part = folder / (name + ".part")
    try:
        # Never replay attachment journals while inspecting or taking a snapshot.
        with closing(lib.connect()) as src, closing(sqlite3.connect(temp)) as snap:
            src.backup(snap)
            check_db(snap)
            meta = summary(snap)
        digest = checksum(temp)
        entry = {
            "bytes": temp.stat().st_size,
            "sha256": digest,
            "expected_sha256": digest,
        }
        report = dict(
            format=2,
            scope="database",
            created=stamp.isoformat(timespec="seconds"),
            complete=True,
            issues=[],
            files={DATABASE: entry},
            **meta,
        )
        with ZipFile(part, "x", ZIP_DEFLATED) as z:
            z.write(temp, DATABASE)
            z.writestr(MANIFEST, json.dumps(report, ensure_ascii=False, indent=2))
        if verify_backup(part) != report:
            raise ValueError("备份校验失败")
        with part.open("rb+") as f:
            os.fsync(f.fileno())
        part.rename(folder / name)
        return name
    finally:
        temp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)


def verify_backup(path: Path):
    """Check the ZIP or a freshly extracted copy, without opening a live database."""
    z = None
    try:
        if path.is_dir():
            report = json.loads(safe_file(path, MANIFEST).read_text(encoding="utf8"))
        else:
            z = ZipFile(path)
            if z.getinfo(MANIFEST).file_size > 64 * 1024**2:
                raise ValueError("备份清单过大")
            report = json.loads(z.read(MANIFEST))
        if report["format"] not in (1, 2) or not report["complete"] or report["issues"]:
            raise ValueError("备份不完整或格式不支持，请查看 manifest.json")
        if report["format"] == 2 and (
            report["scope"] != "database"
            or set(report["files"]) != {DATABASE}
            or report["schema"] != 8
            or not isinstance(report["uid"], str)
            or any(
                type(report[k]) is not int or report[k] < 0
                for k in ("papers", "trash", "reflections")
            )
        ):
            raise ValueError("数据库快照清单无效")
        if DATABASE not in report["files"]:
            raise ValueError("备份缺少数据库")
        if z and sorted(z.namelist()) != sorted([MANIFEST, *report["files"]]):
            raise ValueError("备份文件列表与清单不一致")
        for name, entry in report["files"].items():
            if z:
                size = z.getinfo(name).file_size
                actual = _zip_digest(z, name)
            else:
                file = member(path, name)
                size = file.stat().st_size
                actual = checksum(file)
            if (
                size != entry["bytes"]
                or actual != entry["sha256"]
                or actual != entry["expected_sha256"]
            ):
                raise ValueError(f"文件校验失败：{name}")
        return report
    except (OSError, KeyError, BadZipFile, TypeError, AttributeError) as exc:
        raise ValueError(f"备份不可读或缺少清单中的文件：{exc}") from exc
    finally:
        if z is not None:
            z.close()
