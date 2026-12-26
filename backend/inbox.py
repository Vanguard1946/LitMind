"""Finish a verified inbox transfer only after the database commit."""

import json
from contextlib import suppress

from .attachments import source_row
from .originals import accepted, checksum, folder_files, member, safe_file


def finish_transfer(lib, name, paper, translation):
    with lib.session(True) as c:
        row = lib.row(c, paper["id"])
        if row["version"] != paper["version"]:
            raise ValueError("入库后卡片已变化")
        stored = source_row(row, translation)
        source = lib.inbox_file(name)
        folder = source.is_dir()
        files = list(folder_files(source, auxiliary=True)) if folder else [source]
        if folder and not stored["md_dir"]:
            raise ValueError("MD 文件夹尚未登记")
        manifest = json.loads(stored["md_manifest"])["files"] if folder else {}
        if sum(f.suffix.lower() == ".pdf" and accepted(f) for f in files) > 1:
            raise ValueError("收件箱多出 PDF，保留全部文件")
        keys = set()
        pairs = []
        dirs = set()
        for file in files:
            if file.suffix.lower() == ".pdf" and accepted(file):
                if not stored["filename"]:
                    raise ValueError("PDF 尚未登记")
                dest = safe_file(lib.pdfs, stored["filename"])
                digest = stored["digest"]
            else:
                key = file.relative_to(source).as_posix()
                dest = member(safe_file(lib.pdfs, stored["md_dir"]), key)
                digest = manifest.get(key)
                keys.add(key)
            if not digest or checksum(dest) != digest or checksum(file) != digest:
                raise ValueError("收件箱文件或库内文件已变化")
            pairs.append((file, digest))
            if folder:
                dirs.update(p for p in file.parents if p.is_relative_to(source))
        if keys != set(manifest):
            raise ValueError("文件清单发生变化")
        # Remove only files that still match the verified copies. Never remove
        # unknown children or links, even if they appeared during import.
        for file, digest in pairs:
            rel = file.relative_to(lib.inbox).as_posix()
            checked = member(lib.inbox, rel)
            if checksum(checked) != digest:
                raise ValueError("收件箱文件已变化")
            checked.unlink()
        for directory in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
            with suppress(OSError):
                directory.rmdir()
        if source.exists():
            raise ValueError("收件箱仍有未登记文件或目录")
