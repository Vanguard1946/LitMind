"""Access only registered sources, and keep text-stream positions in memory."""

import json
import os
import subprocess
from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
from uuid import uuid4

from .errors import Conflict, Missing
from .originals import (
    IMAGES,
    MAX_SIZE,
    checksum,
    folder_files,
    image_path,
    image_report,
    linked,
    member,
    safe_file,
)

_lock = Lock()
_positions = OrderedDict()

SOURCE_COLUMNS = ("filename", "digest", "pages", "md_dir", "md_digest", "md_manifest")


def upgrade_translations(c):
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    existing = {x["name"] for x in c.execute("pragma table_info(papers)")}
    for field in SOURCE_COLUMNS:
        if "tr_" + field not in existing:
            kind = "integer" if field == "pages" else "text"
            c.execute(f"alter table papers add column tr_{field} {kind}")
    for field in ("tr_digest", "tr_md_digest"):
        c.execute(
            f"create unique index if not exists papers_{field} on papers({field})"
        )
    c.execute("pragma user_version=6")


def source_row(row, translation):
    return {k: row["tr_" + k] for k in SOURCE_COLUMNS} if translation else row


def availability(root, row):
    pdf = bool(row["filename"] and safe_file(root, row["filename"]).is_file())
    md = bool(
        row["md_dir"]
        and member(
            safe_file(root, row["md_dir"]), json.loads(row["md_manifest"])["main"]
        ).is_file()
    )
    return {"has_pdf": pdf, "has_md": md, "pages": row["pages"]}


def show_in_folder(path):
    if os.name != "nt":
        return False
    # The shell receives only a validated, registered path. Never execute the file.
    explorer = os.path.join(os.environ["SystemRoot"], "explorer.exe")
    subprocess.Popen([explorer, "/select,", str(path)])
    return True


class Attachments:
    def reveal(self, pid, *, translation=False, md=False):
        path = self.md(pid, translation) if md else self.pdf(pid, translation)
        try:
            opened = show_in_folder(path)
        except OSError:
            opened = False
        return {"opened": opened, "path": str(path)}

    def pdf(self, pid, translation=False):
        with self.session() as c:
            src = source_row(self.row(c, pid, follow=True), translation)
            name = src["filename"]
        if not name or not safe_file(self.pdfs, name).is_file():
            raise Missing("未找到译文 PDF" if translation else "原文需要下载")
        path = safe_file(self.pdfs, name)
        if checksum(path) != src["digest"]:
            raise Conflict("PDF 内容已变化，请核对附件")
        return path

    @contextmanager
    def stage(self, stream):
        temp = self.temp / (uuid4().hex + ".pdf")
        try:
            with temp.open("xb") as f:
                while chunk := stream.read(1024 * 1024):
                    if f.tell() + len(chunk) > MAX_SIZE:
                        raise ValueError("单个文件上限 100 MB")
                    f.write(chunk)
            yield temp
        finally:
            temp.unlink(missing_ok=True)

    def inbox_file(self, name):
        p = safe_file(self.inbox, name)
        if p.is_dir() or (p.suffix.lower() == ".pdf" and p.is_file()):
            return p
        raise Missing("未找到收件箱中的 PDF 或 MD 文件夹")

    def inbox_files(self):
        self.ensure_active()
        files = []
        for p in self.inbox.iterdir():
            if linked(p):
                continue
            if (
                p.is_file()
                and p.suffix.lower() == ".pdf"
                or p.is_dir()
                and any(f.suffix.lower() == ".md" for f in folder_files(p))
            ):
                files.append(p.name)
        return sorted(files)

    def md_info(self, pid, translation=False):
        with self.session() as c:
            r = source_row(self.row(c, pid, follow=True), translation)
            if not r["md_dir"]:
                raise Missing(
                    "未找到译文 MD 文件夹" if translation else "此文献没有 MD 文件夹"
                )
            return safe_file(self.pdfs, r["md_dir"]), json.loads(r["md_manifest"])

    def md(self, pid, translation=False):
        root, manifest = self.md_info(pid, translation)
        path = member(root, manifest["main"])
        if not path.is_file():
            raise Missing("未找到 MD 正文，请查看 PDF")
        if checksum(path) != manifest["files"][manifest["main"]]:
            raise Conflict("正文内容已变化，请核对附件")
        return path

    def figure(self, pid, ref, translation=False):
        root, manifest = self.md_info(pid, translation)
        path = image_path(root, manifest, ref)
        if checksum(path) != manifest["files"][path.relative_to(root).as_posix()]:
            raise Conflict("配图内容已变化，请核对附件")
        return path

    def brief(self, pid, include_abstract=False):
        with self.session() as c:
            row = self.row(c, pid, follow=True)
            d = self.describe(row, detail=False)
            count = (
                sum(
                    os.path.splitext(name)[1].lower() in IMAGES
                    for name in json.loads(row["md_manifest"])["files"]
                )
                if row["md_dir"]
                else 0
            )
        if not include_abstract:
            d["meta"].pop("abstract")
        return {
            k: d[k]
            for k in (
                "id",
                "version",
                "meta",
                "has_md",
                "has_pdf",
                "translation",
                "pages",
                "review_required",
                "needs_citation_pdf",
                "queue",
            )
        } | {
            "image_count": count,
            "reading_status": d["reading"]["status"],
            "point_count": len(d["reading"]["points"]),
        }

    def sources(self, pid, offset=0, limit=None, translation=False):
        if offset < 0 or (limit is not None and not 1 <= limit <= 100):
            raise ValueError("图片起点不能为负，每页 1–100 张")
        with self.session() as c:
            card = self.row(c, pid, follow=True)
            row = source_row(card, translation)
            d = availability(self.pdfs, row)
        result = {
            "translation": translation,
            "pdf": str(self.pdf(pid, translation)) if d["has_pdf"] else None,
            "pages": d["pages"] if d["has_pdf"] else None,
            "markdown": None,
            "images": [],
            "missing_images": [],
            "broken_links": [],
            "lost_images": [],
            "review_required": bool(card["review_required"]),
        }
        if row["md_dir"]:
            root, manifest = (
                safe_file(self.pdfs, row["md_dir"]),
                json.loads(row["md_manifest"]),
            )
            result.update(image_report(root, manifest))
            if d["has_md"]:
                result["markdown"] = str(self.md(pid, translation))
        images = result["images"]
        result["image_count"] = len(images)
        end = len(images) if limit is None else offset + limit
        result["images"] = images[offset:end]
        result["next_offset"] = end if end < len(images) else None
        return result

    def read_md(self, pid, offset=0, limit=16000, translation=False):
        if offset < 0 or not 1 <= limit <= 40000:
            raise ValueError("起点不能为负，每次读取 1–40000 个字符")
        with self.md(pid, translation).open(encoding="utf-8-sig") as f:
            st = os.fstat(f.fileno())
            key = (f.name, st.st_ino, st.st_size, st.st_mtime_ns)
            # TextIO tell cookies preserve UTF-8 and universal newline decoding.
            with _lock:
                positions = _positions.get(key, {})
                start = max((i for i in positions if i <= offset), default=0)
                cookie = positions.get(start, 0)
            if cookie:
                f.seek(cookie)
            if offset > MAX_SIZE or len(f.read(offset - start)) < offset - start:
                raise ValueError("超出正文范围")
            text = f.read(limit)
            cookie = f.tell()
            if len(text) == limit and f.read(1):
                with _lock:
                    positions = _positions.setdefault(key, {})
                    positions[offset + limit] = cookie
                    if len(positions) > 512:
                        positions.pop(next(iter(positions)))
                    _positions.move_to_end(key)
                    if len(_positions) > 16:
                        _positions.popitem(last=False)
                return {"text": text, "next_offset": offset + limit}
        return {"text": text, "next_offset": None}
