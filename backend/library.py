import json
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile

from . import history, operations, recovery, recycle
from .archive import recover_locked, remove_empty_dirs, stage_and_remove
from .attachments import Attachments, availability, source_row, upgrade_translations
from .catalog import Catalog
from .duplicates import merge_locked
from .errors import Conflict, Duplicate, Missing
from .integrity import TRASH, make_backup
from .models import Card, Edit, MergeRequest, Metadata, Reflection
from .originals import (
    MAX_SIZE,
    bundle,
    checksum,
    copy_bundle,
    destination,
    image_report,
    member,
    safe_file,
)
from .papers import inspect_pdf
from .workspace import ROOT, configured, guarded, location, locked, writable

__all__ = ["ROOT", "Conflict", "Duplicate", "Library", "Missing"]


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def next_id(c, table):
    field = "paper_max" if table == "papers" else "reflection_max"
    return c.execute(f"""update library_state set {field}=
        max({field},(select coalesce(max(id),0) from {table}))+1
        returning {field}""").fetchone()[0]


class Library(Catalog, Attachments, operations.Operations):
    @classmethod
    def create(cls, home):
        base = location(home)
        if base.exists() and (not base.is_dir() or any(base.iterdir())):
            raise ValueError("新库必须使用空目录，请选择其他目录或打开已有库")
        for parent in base.parents:
            if (parent / "03_数据库" / "library.db").exists():
                raise ValueError("不能在已有文献库内创建新库")
        base.mkdir(parents=True, exist_ok=True)
        directory = safe_file(base, "03_数据库")
        directory.mkdir()
        return cls(base, _create=True)

    def __init__(self, home=None, *, migrate_trash=True, _create=False):
        self.follow_config = home is None
        self.base = location(configured() if home is None else home)
        folder = safe_file(self.base, "03_数据库")
        if not folder.is_dir():
            raise ValueError("找不到文献库，请选择包含 03_数据库 的根目录")
        if (
            self.base.parent.name == "07_恢复库"
            and (self.base.parent.parent / "03_数据库").is_dir()
        ):
            raise ValueError("请打开上级文献库，在库内切换恢复库")
        if not _create:
            db = member(
                recovery.directory(self.base, recovery.current(self.base)[0]),
                "03_数据库/library.db",
            )
            if not db.is_file():
                raise ValueError("数据库不存在，请重新选择文献库或从备份恢复")
            # Validate the candidate before creating a lock or any folders there.
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as probe:
                if probe.execute("pragma user_version").fetchone()[0] not in range(
                    1, 9
                ):
                    raise ValueError("请使用配套版本打开有效的 LitMind 数据库")
                probe.execute("select id,data,version from papers limit 0")
                probe.execute("select id,data,version from reflections limit 0")
        with locked(folder):
            self.active, self.generation = recovery.current(self.base)
            self.home = recovery.directory(self.base, self.active)
            self.inbox = safe_file(self.base, "01_收件箱")
            self.pdfs = safe_file(self.home, "02_原文收藏")
            self.trash = safe_file(self.home, TRASH)
            self.db = member(self.home, "03_数据库/library.db")
            self.temp = safe_file(self.home, "06_临时缓存")
            if _create:
                self.db.touch(exist_ok=False)
            elif not self.db.is_file():
                raise ValueError("数据库不存在")
            with closing(self.connect()) as c:
                v = c.execute("pragma user_version").fetchone()[0]
                if v > 8 or (not _create and v < 1):
                    raise ValueError("请使用配套版本打开有效的 LitMind 数据库")
                if not _create:
                    c.execute("select id,data,version from papers limit 0")
                    c.execute("select id,data,version from reflections limit 0")
                    if c.execute("pragma quick_check").fetchone()[0] != "ok":
                        raise ValueError("数据库完整性检查失败")
                for d in (self.db.parent, self.inbox, self.pdfs, self.temp, self.trash):
                    d.mkdir(exist_ok=True)
                    writable(d)
                c.execute("pragma journal_mode=WAL")
                with c:
                    self.upgrade(c, v)
            if 0 < v < 8:
                recovery.rotate(self)
                self.active, self.generation = recovery.current(self.base)
            if migrate_trash and any(
                (self.db.parent / name).exists()
                for name in (recycle.JOURNAL, ".litmind-release.pending")
            ):
                with self.session(True):
                    pass
            # Only an actual pre-v7 upgrade may move legacy trash. Never replay
            # this migration on a restored v8 database or its subsequent opens.
            if migrate_trash and 0 < v < 7:
                recycle.migrate_existing(self)

    def connect(self):
        if (
            not self.db.is_file()
            or member(self.home, "03_数据库/library.db") != self.db
        ):
            raise ValueError("数据库已丢失，请重新选择文献库")
        c = sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("pragma foreign_keys=ON")
        return c

    @staticmethod
    def upgrade(c, v):
        if v == 0:
            c.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS papers(
                    id INTEGER PRIMARY KEY, data TEXT NOT NULL, doi TEXT UNIQUE, digest TEXT UNIQUE,
                    filename TEXT, pages INTEGER, version INTEGER NOT NULL DEFAULT 1,
                    created TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS history(
                    paper INTEGER REFERENCES papers(id), version INTEGER, data TEXT, changed TEXT,
                    PRIMARY KEY(paper,version));
                CREATE TABLE IF NOT EXISTS reflections(
                    id INTEGER PRIMARY KEY, data TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
                PRAGMA user_version=1;
                COMMIT;
                """)

        if v < 2:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 1:
                for field in ("md_dir", "md_digest", "md_manifest"):
                    c.execute(f"ALTER TABLE papers ADD COLUMN {field} TEXT")
                c.execute("CREATE UNIQUE INDEX papers_md ON papers(md_digest)")
                c.execute("PRAGMA user_version=2")
        if v < 3:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            columns = {col["name"] for col in c.execute("pragma table_info(papers)")}
            if "merged_into" not in columns:
                c.execute(
                    "alter table papers add column merged_into integer references papers(id)"
                )
            if "review_required" not in columns:
                c.execute(
                    "alter table papers add column review_required integer not null default 0"
                )
            c.execute("PRAGMA user_version=3")
        if v < 4:
            history.upgrade(c)
        if v < 5:
            operations.upgrade(c)
        if v < 6:
            upgrade_translations(c)
        if v < 7:
            recycle.upgrade(c)
        if v < 8:
            c.execute("""create table if not exists library_state(
                    singleton integer primary key check(singleton=1), uid text not null,
                    paper_max integer not null, reflection_max integer not null,
                    last_restore text)""")
            c.execute(
                """insert or ignore into library_state values(1,?,
                    (select coalesce(max(id),0) from papers),
                    (select coalesce(max(id),0) from reflections),NULL)""",
                (uuid4().hex,),
            )
            c.execute("pragma user_version=8")
        if not c.execute(
            "select uid,paper_max,reflection_max,last_restore from library_state where singleton=1"
        ).fetchone():
            raise ValueError("缺少文献库标识")

    @contextmanager
    def session(self, write=False):
        with locked(self.base / "03_数据库"):
            self.ensure_active()
            with closing(self.connect()) as c, c:
                if (
                    write
                    or (self.db.parent / ".litmind-release.pending").exists()
                    or (self.db.parent / recycle.JOURNAL).exists()
                ):
                    c.execute("begin immediate")
                    self.ensure_active()
                    recover_locked(self, c)
                    recycle.recover_locked(self, c)
                    if not write:
                        c.commit()
                else:
                    self.ensure_active()
                yield c

    def ensure_active(self):
        if self.follow_config and location(configured()) != self.base:
            raise Conflict("当前库路径已变化，请重新连接")
        if recovery.current(self.base) != (self.active, self.generation):
            raise Conflict("文献库已切换，请重启当前客户端并重新读取文献")

    @staticmethod
    def row(c, pid, follow=False, *, bin_access=False):
        if not re.fullmatch(r"L[0-9]{6,12}", pid):
            raise Missing("文献编号无效")
        r = c.execute("select * from papers where id=?", (int(pid[1:]),)).fetchone()
        if not r or r["purged"]:
            raise Missing("未找到该文献")
        if r["trashed_at"] and not bin_access:
            raise Conflict(f"{pid} 在回收站中，请先还原")
        if r["merged_into"]:
            target = f"L{r['merged_into']:06}"
            if not follow:
                raise Conflict(f"{pid} 已合并至 {target}，请打开主卡片")
            return Library.row(c, target)
        return r

    def describe(self, r, *, detail=True):
        data = json.loads(r["data"])
        source = availability(self.pdfs, r)
        has_pdf, has_md = source["has_pdf"], source["has_md"]
        translated = source_row(r, True)
        tr = availability(self.pdfs, translated)
        tr["registered"] = bool(translated["filename"] or translated["md_dir"])
        tr["missing"] = bool(
            (translated["filename"] and not tr["has_pdf"])
            or (translated["md_dir"] and not tr["has_md"])
        )
        review = bool(r["review_required"])
        pending = review or data["reading"]["status"] in ("未读全文", "部分阅读")
        if detail:
            data.update(broken_links=[], lost_images=[])
            if translated["md_dir"]:
                tr["missing_images"] = image_report(
                    safe_file(self.pdfs, translated["md_dir"]),
                    json.loads(translated["md_manifest"]),
                )["missing_images"]
            if r["md_dir"]:
                info = image_report(
                    safe_file(self.pdfs, r["md_dir"]), json.loads(r["md_manifest"])
                )
                data.update(
                    broken_links=info["broken_links"], lost_images=info["lost_images"]
                )
            if any(data["collection"].values()):
                reason = "收藏或已引用的附件受保护"
            elif review:
                reason = "请先复核原文版本、结论、页码和图号"
            elif not (has_pdf or has_md):
                reason = "没有可归档的本地原文"
            elif data["reading"]["status"] not in ("已全文粗读", "已深度研读"):
                reason = "请先完成全文粗读"
            elif (
                (r["filename"] and not has_pdf)
                or (r["md_dir"] and not has_md)
                or data["lost_images"]
            ):
                reason = "副本缺失，请补齐后再归档"
            else:
                reason = ""
            data["release_blocker"] = reason
        return dict(
            data,
            id=f"L{r['id']:06}",
            version=r["version"],
            pages=r["pages"],
            local=has_pdf or has_md,
            has_pdf=has_pdf,
            has_md=has_md,
            translation=tr,
            queue=("pending" if has_md or has_pdf else "missing") if pending else "",
            needs_citation_pdf=data["collection"]["cited"] and not has_pdf,
            review_required=review,
            created=r["created"],
            updated=r["updated"],
        )

    def get(self, pid):
        with self.session() as c:
            return self.describe(self.row(c, pid, follow=True))

    @guarded
    def ingest(
        self,
        meta=None,
        path=None,
        title="",
        target=None,
        *,
        translation=False,
        version=None,
        upload_name=None,
        include_auxiliary=False,
    ):
        if translation and not target:
            raise ValueError("请先指定译文所属的文献编号")
        prefix = "tr_" if translation else ""
        folder = path if path and path.is_dir() else None
        manifest = None
        md_digest = None
        if folder:
            manifest, path = bundle(folder, auxiliary=include_auxiliary)
            md_digest = manifest["files"][manifest["main"]]
            title = Path(manifest["main"]).stem
            if title.lower() in ("full", "index", "main", "document"):
                title = folder.name
        info = {}
        digest = None
        if path:
            if path.stat().st_size > MAX_SIZE:
                raise ValueError("单个文件上限 100 MB")
            digest = checksum(path)
            info = inspect_pdf(path)
        if not target and not meta:
            meta = Metadata(
                title=info.get("title") or title or (path.stem if path else ""),
                authors=info.get("authors", ""),
            )
        if target and not (path or folder):
            raise ValueError("需要指定待补充的原文")
        copied = None
        copied_dir = None
        repaired = []
        try:
            with self.session(True) as c:
                opposite = "" if translation else "tr_"
                other = c.execute(
                    f"select id from papers where {opposite}digest=? or {opposite}md_digest=?",
                    (digest, md_digest),
                ).fetchone()
                if other:
                    role = "原文" if translation else "译文"
                    raise Conflict(
                        f"文件已登记为 L{other['id']:06} 的{role}，请核对原文和译文是否混放"
                    )
                for same in c.execute(
                    f"select id from papers where {prefix}digest=? or {prefix}md_digest=?",
                    (digest, md_digest),
                ):
                    existing = f"L{same['id']:06}"
                    if target and existing != target:
                        raise Conflict("文件已属于 " + existing + "，请核对文献")
                    target = existing
                if target:
                    record = self.row(c, target)
                    if version is not None and record["version"] != version:
                        raise Conflict("记录已更新，请刷新卡片后重试")
                    old = source_row(record, translation)
                    current = self.describe(record)
                    selected = current["translation"] if translation else current
                    if path and old["filename"]:
                        if digest != old["digest"]:
                            raise Conflict("已有其他 PDF，禁止覆盖")
                        if selected["has_pdf"]:
                            if checksum(self.pdfs / old["filename"]) != digest:
                                raise Conflict(
                                    "库内 PDF 已变化，保留现状，请核对原件与备份"
                                )
                            path = None
                    if folder and old["md_dir"]:
                        if manifest != json.loads(old["md_manifest"]):
                            raise Conflict("已有其他 MD 或图片，禁止覆盖")
                        dest = safe_file(self.pdfs, old["md_dir"])
                        missing = {}
                        for name, expected in manifest["files"].items():
                            f = member(dest, name)
                            if not f.exists():
                                missing[name] = expected
                            elif not f.is_file() or checksum(f) != expected:
                                raise Conflict(
                                    f"库内附件已变化，保留现状，请核对 {name}"
                                )
                        if missing:
                            copy_bundle(folder, dest, {"files": missing}, repaired)
                        folder = None
                    if not path and not folder and not repaired:
                        return {"paper": current, "result": "duplicate"}
                    changed = bool(
                        (path and old["digest"] and old["digest"] != digest)
                        or (
                            folder
                            and old["md_digest"]
                            and (
                                old["md_digest"] != md_digest
                                or (
                                    old["md_manifest"]
                                    and json.loads(old["md_manifest"]) != manifest
                                )
                            )
                        )
                    )
                    if changed and not translation and current["collection"]["cited"]:
                        raise Conflict("与引用版本不符，请核对原文件")
                    n = record["id"]
                else:
                    if meta.doi:
                        match = c.execute(
                            "select * from papers where doi=?", (meta.doi,)
                        ).fetchone()
                        if match:
                            if match["trashed_at"]:
                                raise Conflict(
                                    f"L{match['id']:06} 在回收站中，请先还原"
                                )
                            return {
                                "paper": self.describe(match),
                                "result": "duplicate",
                            }
                    if not path and not folder and not meta.doi:
                        for existing in c.execute(
                            "select * from papers where doi is null and merged_into is null and not purged"
                        ):
                            if (
                                json.loads(existing["data"])["meta"]
                                == meta.model_dump()
                            ):
                                if existing["trashed_at"]:
                                    raise Conflict(
                                        f"L{existing['id']:06} 在回收站中，请先还原"
                                    )
                                return {
                                    "paper": self.describe(existing),
                                    "result": "duplicate",
                                }
                    data = Card(meta=meta).dump()
                    stamp = now()
                    n = c.execute(
                        "insert into papers(id,data,doi,created,updated) values(?,?,?,?,?)",
                        (next_id(c, "papers"), data, meta.doi or None, stamp, stamp),
                    ).lastrowid
                pid = f"L{n:06}"
                if path:
                    name = (
                        old["filename"]
                        if target and old["filename"]
                        else destination(
                            c,
                            self.pdfs,
                            upload_name or path.name,
                            pid,
                            pdf=True,
                            translation=translation,
                        ).name
                    )
                    with (self.pdfs / name).open("xb") as out:
                        copied = self.pdfs / name
                        with path.open("rb") as source:
                            shutil.copyfileobj(source, out)
                    if checksum(copied) != digest:
                        raise Conflict("导入期间原件发生变化，请重试")
                    c.execute(
                        f"update papers set {prefix}filename=?,{prefix}digest=?,{prefix}pages=? where id=?",
                        (name, digest, info["pages"], n),
                    )
                if folder:
                    dest = destination(
                        c, self.pdfs, folder.name, pid, translation=translation
                    )
                    dest.mkdir()
                    copied_dir = dest
                    copy_bundle(folder, dest, manifest)
                    c.execute(
                        f"update papers set {prefix}md_dir=?,{prefix}md_digest=?,{prefix}md_manifest=? where id=?",
                        (
                            dest.name,
                            md_digest,
                            json.dumps(manifest, ensure_ascii=False),
                            n,
                        ),
                    )
                if target:
                    history.snapshot(
                        c, record, now(), "补充译文" if translation else "补充原文"
                    )
                    c.execute(
                        "update papers set review_required=review_required OR ?,updated=?,version=version+1 where id=?",
                        (changed and not translation, now(), n),
                    )
                return {
                    "paper": self.describe(self.row(c, pid)),
                    "result": "attached" if target else "created",
                }
        except BaseException:
            for repaired_file in repaired:
                repaired_file.unlink(missing_ok=True)
            if copied:
                copied.unlink(missing_ok=True)
            if copied_dir and copied_dir.resolve().parent == self.pdfs.resolve():
                shutil.rmtree(copied_dir)
            raise

    def update(self, pid, edit: Edit, *, merge: MergeRequest | None = None):
        with self.session(True) as c:
            r = self.row(c, pid)
            prev = json.loads(r["data"])
            patch = edit.model_dump(
                exclude={"version", "replace_points", "confirm_review"},
                exclude_none=True,
                exclude_unset=True,
            )
            merged = prev.copy()
            for key, value in patch.items():
                merged[key] = prev[key] | value if isinstance(value, dict) else value
            # Validate cross-field rules only after the stored values have been merged.
            data = Card.model_validate(merged)
            if (
                data.model_dump() == prev
                and not (edit.confirm_review and r["review_required"])
                and not merge
            ):
                return self.describe(r)
            if edit.version != r["version"]:
                raise Conflict("记录已更新，请重新读取并合并改动")
            if "points" in patch.get("reading", {}) and not edit.replace_points:
                remaining = [point.model_dump() for point in data.reading.points]
                for old in prev["reading"]["points"]:
                    if old not in remaining:
                        raise Conflict(
                            "请保留原有知识点。确认修订或删除时请显式设置 replace_points=true"
                        )
                    remaining.remove(old)
            if prev["collection"]["cited"] and not data.collection.cited:
                raise Conflict("已正式引用，不能取消永久收藏")
            if r["review_required"]:
                if edit.confirm_review:
                    if not self.describe(r, detail=False)["local"] or merge:
                        raise Conflict("请先单独核对本地原文")
                elif data.collection.cited and not prev["collection"]["cited"]:
                    raise Conflict("原文版本待复核，请核对页码、图号和结论后再引用")
            other = (
                data.meta.doi
                and c.execute(
                    "select * from papers where doi=? and id!=?",
                    (data.meta.doi, r["id"]),
                ).fetchone()
            )
            if other and other["trashed_at"]:
                raise Conflict(f"相同 DOI 的 L{other['id']:06} 在回收站中，请先还原")
            if merge:
                if (
                    not other
                    or f"L{other['id']:06}" != merge.target
                    or other["version"] != merge.target_version
                ):
                    raise Conflict("合并目标已变化，请重新核对两张卡片")
                try:
                    merge_locked(c, r, other, data, now())
                except (ValueError, sqlite3.Error) as exc:
                    raise Conflict(f"合并已取消。{exc}") from exc
                return self.describe(self.row(c, merge.target))
            if other:
                raise Duplicate(self.describe(other))
            history.snapshot(
                c, r, now(), "确认复核" if edit.confirm_review else "修改卡片"
            )
            c.execute(
                "update papers set data=?,doi=?,review_required=?,updated=?,version=version+1 where id=?",
                (
                    data.dump(),
                    data.meta.doi or None,
                    r["review_required"] and not edit.confirm_review,
                    now(),
                    r["id"],
                ),
            )
            return self.describe(self.row(c, pid))

    @guarded
    def release(self, pid, version):
        try:
            with self.session(True) as c:
                r = self.row(c, pid)
                d = self.describe(r)
                if d["version"] != version or not d["local"]:
                    raise Conflict("请刷新后重试")
                if d["release_blocker"]:
                    raise Conflict(d["release_blocker"])
                history.snapshot(c, r, now(), "轻量归档")
                stage_and_remove(self, r)
                c.execute(
                    "update papers set filename=NULL,md_dir=NULL,updated=?,version=version+1 where id=?",
                    (now(), r["id"]),
                )
        except Conflict:
            raise
        except (OSError, ValueError, sqlite3.Error, BadZipFile) as exc:
            # Re-open under the writer lock to replay any uncommitted journal.
            with self.session(True):
                pass
            raise Conflict(f"归档失败，请核对副本和文件占用后重试。{exc}") from exc
        result = self.get(pid)
        remove_empty_dirs(self, r)
        return result

    def versions(self, key, *, reflection=False):
        with self.session() as c:
            if not reflection:
                key = self.row(c, key)["id"]
            return history.versions(c, key, reflection=reflection)

    def restore(self, key, request, *, reflection=False):
        with self.session(True) as c:
            if reflection:
                return history.restore_reflection(self, c, key, request, now())
            history.restore_card(c, self.row(c, key), request, now())
            return self.describe(self.row(c, key))

    def reflections(self):
        with self.session() as c:
            return [
                dict(json.loads(r["data"]), id=r["id"], version=r["version"])
                for r in c.execute("select * from reflections order by id desc")
            ]

    def reflect(self, item: Reflection, rid=None, version=None):
        with self.session(True) as c:
            for pid in item.papers:
                self.row(c, pid)
            if rid is None:
                dup = c.execute(
                    "select id,version from reflections where data=?", (item.dump(),)
                ).fetchone()
                if dup:
                    return dict(dup)
                rid = c.execute(
                    "insert into reflections(id,data) values(?,?)",
                    (next_id(c, "reflections"), item.dump()),
                ).lastrowid
            else:
                history.remember_reflection(c, rid, now(), "修改随记")
                changed = c.execute(
                    "update reflections set data=?,version=version+1 where id=? and version=?",
                    (item.dump(), rid, version),
                )
                if not changed.rowcount:
                    raise Conflict("问题或灵感已更改，请重新读取")
            return dict(
                c.execute(
                    "select id,version from reflections where id=?", (rid,)
                ).fetchone()
            )

    @guarded
    def backup(self):
        try:
            return make_backup(self)
        except (OSError, sqlite3.Error, BadZipFile) as exc:
            raise ValueError(f"备份失败，请检查文件占用与磁盘空间。{exc}") from exc
