"""One paper per Markdown folder. Preserve local figures without following links."""

import hashlib
import os
import shutil
import stat
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from PIL import Image

MAX_SIZE = 100 * 1024**2
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_name(name):
    if (
        not name
        or any(c in name for c in "/\\:\0")
        or name in (".", "..")
        or name.endswith((" ", "."))
        or getattr(os.path, "isreserved", lambda _: False)(name)
    ):
        raise ValueError("无效的库内文件名")


def linked(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def safe_file(parent, name):
    check_name(name)
    p = parent / name
    if linked(p) or p.resolve().parent != parent.resolve():
        raise ValueError("文件不在授权目录")
    return p


def destination(c, root, name, pid, *, pdf=False, translation=False):
    """Keep the uploaded name. Missing registered files still own their names."""
    check_name(name)
    if pdf and Path(name).suffix.lower() != ".pdf":
        name += ".pdf"
    if translation and not name.startswith("【译文】"):
        name = "【译文】" + name
    stem, ext = (name[:-4], name[-4:]) if pdf else (name, "")
    for i in range(10000):
        tag = pid if i == 1 else f"{pid}-{i}"
        candidate = name if not i else f"{stem} ({tag}){ext}"
        dest = safe_file(root, candidate)
        if (
            not dest.exists()
            and not c.execute(
                """select 1 from papers where ? collate nocase in
               (filename,md_dir,tr_filename,tr_md_dir) limit 1""",
                (candidate,),
            ).fetchone()
        ):
            return dest
    raise ValueError("同名文件过多，请调整文件名")


def member(root, name):
    for part in name.split("/"):
        root = safe_file(root, part)
    return root


def accepted(path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        return not path.stem.lower().endswith(
            ("_layout", "_span", "_model", "_line_sort")
        )
    return ext == ".md" or ext in IMAGES


def folder_files(folder, *, auxiliary=False):
    if linked(folder):
        raise ValueError("请提供实际文件夹，不能使用链接")
    for p in folder.iterdir():
        if linked(p):
            continue
        if p.is_dir():
            yield from folder_files(p, auxiliary=auxiliary)
        elif p.is_file() and (
            accepted(p) or (auxiliary and p.suffix.lower() in {".json", ".pdf"})
        ):
            yield p


def bundle(folder, *, auxiliary=False):
    paths = list(folder_files(folder, auxiliary=auxiliary))
    docs = [p for p in paths if p.suffix.lower() == ".md"]
    pdfs = [p for p in paths if p.suffix.lower() == ".pdf" and accepted(p)]
    if len(docs) != 1 or len(pdfs) > 1:
        raise ValueError("每个文件夹请放一篇论文，包含一个 .md 和至多一份原始 PDF")
    if sum(p.stat().st_size for p in paths) > MAX_SIZE:
        raise ValueError("原文文件夹上限 100 MB")
    doc = docs[0]
    if not doc.read_text(encoding="utf-8-sig").strip():
        raise ValueError("MD 正文为空，请检查原文或单独导入 PDF")
    files = {
        p.relative_to(folder).as_posix(): checksum(p) for p in paths if p not in pdfs
    }
    return {"main": doc.relative_to(folder).as_posix(), "files": files}, next(
        iter(pdfs), None
    )


def copy_bundle(folder, dest, manifest, created=None):
    for name, digest in manifest["files"].items():
        src = member(folder, name)
        out = member(dest, name)
        out.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as f, out.open("xb") as target:
            if created is not None:
                created.append(out)
            shutil.copyfileobj(f, target)
        if checksum(out) != digest:
            raise ValueError("导入期间文件有变动，请重试")


def image_key(root, manifest, ref):
    # Markdown links are relative to the main document, including nested MinerU exports.
    doc = member(root, manifest["main"])
    name = unquote(ref.split("#", 1)[0].split("?", 1)[0]).replace("\\", "/")
    parts = list(doc.parent.relative_to(root).parts)
    for part in name.split("/"):
        if part == ".":
            continue
        if part == ".." and parts:
            parts.pop()
        else:
            check_name(part)
            parts.append(part)
    key = "/".join(parts)
    if key not in manifest["files"] or Path(key).suffix.lower() not in IMAGES:
        raise ValueError("图片不在此文献的附件内，请查阅 PDF")
    return key


def image_path(root, manifest, ref):
    key = image_key(root, manifest, ref)
    path = member(root, key)
    if not path.is_file():
        raise ValueError("图片缺失，请查阅 PDF")
    return path


class ImageRefs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []

    def handle_starttag(self, tag, attrs):
        if tag == "img" and (src := dict(attrs).get("src")):
            self.refs.append(src)


def image_report(root, manifest):
    """Check local Markdown references without fetching URLs or reading outside the bundle."""
    main = member(root, manifest["main"])
    images, lost, broken = [], [], []
    for name in manifest["files"]:
        if Path(name).suffix.lower() not in IMAGES:
            continue
        path = member(root, name)
        (images if path.is_file() else lost).append(
            Path(os.path.relpath(path, main.parent)).as_posix()
        )
    if main.is_file():
        parser = ImageRefs()
        for block in MarkdownIt("commonmark").parse(
            main.read_text(encoding="utf-8-sig", errors="replace")
        ):
            for token in [block, *(block.children or [])]:
                if token.type == "image":
                    parser.refs.append(token.attrGet("src") or "")
                elif token.type in ("html_inline", "html_block"):
                    parser.feed(token.content)
        for ref in dict.fromkeys(parser.refs):
            try:
                if ref.startswith("//") or urlsplit(ref).scheme.lower() in {
                    "http",
                    "https",
                    "data",
                }:
                    continue
                image_key(root, manifest, ref)
            except ValueError:
                broken.append(ref)
    return {
        "images": images,
        "lost_images": lost,
        "broken_links": broken,
        "missing_images": lost + broken,
    }


def figure_bytes(path):
    import io

    try:
        with Image.open(path) as im:
            im.thumbnail((2400, 2400))
            buf = io.BytesIO()
            im.convert("RGBA").save(buf, format="PNG")
            return buf.getvalue()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取图片，请查阅 PDF") from exc
