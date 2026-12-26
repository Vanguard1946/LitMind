"""A single rollback journal protected by the SQLite writer lock.

The journal is durable before removing any managed file. SQL commit decides
whether the next opener restores the old attachment set or retires the journal.
No new table or migration is needed.
"""

import json
import os
import shutil
import sqlite3
from contextlib import suppress
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from .integrity import _zip_digest, attachments, storage_root
from .originals import checksum, safe_file


def journal_path(lib):
    return safe_file(lib.db.parent, ".litmind-release.pending")


def removal_files(lib, row):
    # User translations survive light archiving. Only a purge starts from trash.
    return attachments(
        storage_root(lib, row), row, include_translation=bool(row["trashed_at"])
    )


def stage_and_remove(lib, row):
    root = storage_root(lib, row)
    files = list(removal_files(lib, row))
    if not files or any(
        not f.is_file() or checksum(f) != digest for f, digest in files
    ):
        raise ValueError("副本缺失或内容已变化，停止移除")
    pid = f"L{row['id']:06}"
    pending = journal_path(lib)
    part = safe_file(lib.db.parent, pending.name + ".part")
    if pending.exists():
        raise ValueError("上次归档尚未恢复，请重试")
    # The writer lock also serialises disposal of pre-publication leftovers.
    if part.exists():
        part.unlink()
    try:
        with part.open("xb") as stream:
            with ZipFile(stream, "w") as z:
                z.comment = json.dumps([pid, row["version"]]).encode()
                for file, _ in files:
                    z.write(file, file.relative_to(root).as_posix())
            stream.flush()
            os.fsync(stream.fileno())
        with ZipFile(part) as z:
            for file, expected in files:
                if _zip_digest(z, file.relative_to(root).as_posix()) != expected:
                    raise ValueError("归档暂存校验失败，未移除原文")
        part.rename(pending)
    finally:
        if part.exists():
            part.unlink()
    for file, expected in files:
        if checksum(file) != expected:
            raise ValueError("副本在归档期间变化，已停止移除")
        file.unlink()


def _restore_file(z, name, file, digest):
    # Never overwrite a newly appeared file. Only DB-registered names are used.
    temp = safe_file(file.parent, uuid4().hex + ".recover")
    try:
        with z.open(name) as src, temp.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if checksum(temp) != digest:
            raise ValueError(f"校验失败，保留恢复记录：{name}")
        if os.name == "nt":
            temp.rename(file)
        else:
            os.link(temp, file)
    finally:
        if temp.exists():
            temp.unlink()


def recover_locked(lib, c):
    """Caller holds BEGIN IMMEDIATE. A second interruption can be retried."""
    pending = journal_path(lib)
    if not pending.exists():
        return
    try:
        with ZipFile(pending) as z:
            pid, version = json.loads(z.comment)
            # A completed permanent removal leaves only an identifier.
            row = c.execute(
                "select * from papers where id=?", (int(pid[1:]),)
            ).fetchone()
            if not row or pid != f"L{row['id']:06}":
                raise ValueError("无法定位待恢复文献")
            if row["version"] == version:
                # The SQL transaction rolled back. Restore only absent managed files.
                for path, digest in removal_files(lib, row):
                    if not path.exists():
                        path.parent.mkdir(parents=True, exist_ok=True)
                        _restore_file(
                            z,
                            path.relative_to(storage_root(lib, row)).as_posix(),
                            path,
                            digest,
                        )
                for path, digest in removal_files(lib, row):
                    if not path.is_file() or checksum(path) != digest:
                        raise ValueError(f"副本已变化，请先核对：{path.name}")
            elif not (
                row["version"] == version + 1
                and not row["filename"]
                and not row["md_dir"]
            ):
                raise ValueError("归档恢复版本不匹配，已保留恢复记录")
        pending.unlink()
    except (OSError, BadZipFile, KeyError, ValueError, sqlite3.Error) as exc:
        raise ValueError(
            f"归档恢复未完成，已保留恢复记录。请检查磁盘空间和文件占用后重试。{exc}"
        ) from exc


def remove_empty_dirs(lib, row):
    root = storage_root(lib, row)
    dirs = {root} if root != lib.pdfs else set()
    for path, _ in removal_files(lib, row):
        dirs.update(p for p in path.parents if p != root and p.is_relative_to(root))
    for folder in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        # Unknown or newly created files are never removed.
        with suppress(OSError):
            folder.rmdir()
