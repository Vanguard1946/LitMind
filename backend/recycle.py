"""Move only registered files. The committed SQLite row decides crash recovery."""

import json
import os
from contextlib import suppress

from .errors import Conflict
from .integrity import attachments, bin_folder, storage_root
from .originals import checksum, member, safe_file

JOURNAL = ".litmind-trash.pending"


def upgrade(c):
    if not c.in_transaction:
        c.execute("begin immediate")
    if "in_bin" not in {x["name"] for x in c.execute("pragma table_info(papers)")}:
        c.execute("alter table papers add column in_bin integer not null default 0")
    c.execute("pragma user_version=7")


def paths(lib, row):
    current = storage_root(lib, row)
    other = (
        safe_file(lib.home, "02_原文收藏") if row["in_bin"] else bin_folder(lib, row)
    )
    for path, digest in attachments(current, row):
        relative = path.relative_to(current).as_posix()
        yield path, member(other, relative), digest


def move_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        # Windows rename fails if the destination already exists.
        source.rename(dest)
    else:
        os.link(source, dest)
        source.unlink()


def move_locked(lib, row):
    files = list(paths(lib, row))
    if not files:
        return
    for source, dest, digest in files:
        if not source.is_file() or checksum(source) != digest:
            raise Conflict(f"附件缺失或内容已变化，请核对 {source.name}")
        if dest.exists():
            raise Conflict(f"目标位置已有同名文件，请先处理 {dest.name}")
    marker = safe_file(lib.db.parent, JOURNAL)
    part = safe_file(lib.db.parent, JOURNAL + ".part")
    part.unlink(missing_ok=True)
    with part.open("x", encoding="utf8") as f:
        json.dump([row["id"], row["version"]], f)
        f.flush()
        os.fsync(f.fileno())
    part.rename(marker)
    for source, dest, digest in files:
        move_file(source, dest)
        if checksum(dest) != digest:
            raise Conflict(f"移动过程中附件发生变化，请核对 {dest.name}")


def recover_locked(lib, c):
    """Reconcile either side of a commit while holding the library writer lock."""
    marker = safe_file(lib.db.parent, JOURNAL)
    if not marker.exists():
        return
    pid, version = json.loads(marker.read_text(encoding="utf8"))
    row = c.execute("select * from papers where id=?", (pid,)).fetchone()
    if not row or row["purged"] or row["version"] not in (version, version + 1):
        raise Conflict("回收站移动记录与数据库不符，请保留恢复记录")
    other = (
        safe_file(lib.home, "02_原文收藏") if row["in_bin"] else bin_folder(lib, row)
    )
    dirs = set() if row["in_bin"] else {other}
    for expected, alternate, digest in paths(lib, row):
        if not expected.exists():
            if not alternate.is_file() or checksum(alternate) != digest:
                raise Conflict(f"回收站移动未完成，请核对 {alternate.name} 后重试")
            move_file(alternate, expected)
        elif os.name != "nt" and alternate.is_file() and expected.samefile(alternate):
            alternate.unlink()
        dirs.update(
            p for p in alternate.parents if p != other and p.is_relative_to(other)
        )
    for directory in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        with suppress(OSError):
            directory.rmdir()
    marker.unlink()


def migrate_existing(lib):
    # Do not block unrelated cards if an old, logically deleted source is absent.
    with lib.session() as c:
        ids = [
            r[0]
            for r in c.execute(
                "select id from papers where trashed_at is not null and not purged and not in_bin"
            )
        ]
    for pid in ids:
        try:
            with lib.session(True) as c:
                r = c.execute(
                    "select * from papers where id=? and trashed_at is not null and not purged and not in_bin",
                    (pid,),
                ).fetchone()
                if r:
                    move_locked(lib, r)
                    c.execute("update papers set in_bin=1 where id=?", (pid,))
        except (OSError, ValueError):
            # Visible as an unmigrated entry in the bin. It can still be restored.
            pass
        finally:
            finish_move(lib)


def finish_move(lib):
    if (lib.db.parent / JOURNAL).exists():
        with lib.session(True):
            pass
