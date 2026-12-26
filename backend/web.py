import asyncio
import secrets
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Annotated
from uuid import uuid4
from zipfile import BadZipFile

from fastapi import FastAPI, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import recovery
from .export import markdown
from .library import ROOT, Conflict, Duplicate, Library, Missing
from .models import Edit, MergeRequest, Metadata, Reflection, RestoreRequest
from .operations import Batch, Destroy
from .originals import accepted, member
from .workspace import FROZEN, PROGRAM, configured, program_dirs, settings


def build_app(home=None, *, desktop_session=None, desktop_save=None):
    persist = home is None
    error = ""
    try:
        if persist:
            program_dirs()
        lib = Library(configured(desktop=True) if persist else home)
    except (ValueError, OSError, sqlite3.Error) as exc:
        lib = None
        error = str(exc)
    mutation_lock = asyncio.Lock()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(req: Request, call_next):
        host = req.headers.get("host", "")
        origin = req.headers.get("origin")
        if desktop_session is not None:
            expected_host, secret = desktop_session
            supplied = req.headers.get("x-litmind-session", "")
            if host != expected_host or not secrets.compare_digest(
                supplied.encode(), secret.encode()
            ):
                return JSONResponse({"error": "请从 LitMind 桌面窗口访问"}, 403)
        if (
            host.split(":")[0] not in ("127.0.0.1", "localhost")
            or (origin and origin != f"http://{host}")
            or req.headers.get("sec-fetch-site") == "cross-site"
            or (
                req.method not in ("GET", "HEAD")
                and req.headers.get("x-litmind") != "1"
            )
        ):
            return JSONResponse({"error": "仅允许本机同源访问"}, 403)
        if (
            req.url.path not in ("/api/backups/import", "/api/library/verify")
            and int(req.headers.get("content-length", "0")) > 101 * 1024 * 1024
        ):
            return JSONResponse({"error": "文件超过 100 MB"}, 413)
        async with mutation_lock:
            if (
                lib is None
                and req.url.path.startswith("/api/")
                and not req.url.path.startswith("/api/library")
            ):
                return JSONResponse({"error": error}, 409)
            active = lib.generation if lib else "setup"
            token = req.headers.get("X-LitMind-Generation") or req.query_params.get(
                "generation"
            )
            if token != active and (
                token or (req.method != "GET" and active != "original")
            ):
                return JSONResponse(
                    {"error": "文献库已切换，请刷新页面后重新操作"}, 409
                )
            res = await call_next(req)
            res.headers["X-LitMind-Generation"] = lib.generation if lib else "setup"
        if desktop_session is not None:
            res.headers["Referrer-Policy"] = "no-referrer"
            if req.url.path in ("/", "/index.html"):
                res.headers["Content-Security-Policy"] = (
                    "default-src 'self'; connect-src 'self'; frame-src 'self'; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                    "object-src 'none'; base-uri 'none'; form-action 'none'"
                )
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["X-Frame-Options"] = "SAMEORIGIN"
        res.headers["Cache-Control"] = "no-store"
        return res

    @app.exception_handler(ValueError)
    async def invalid(req, exc):
        if isinstance(exc, Duplicate):
            return JSONResponse({"error": str(exc), "duplicate": exc.target}, 409)
        code = (
            409
            if isinstance(exc, Conflict)
            else 404
            if isinstance(exc, Missing)
            else 422
        )
        return JSONResponse({"error": str(exc)}, code)

    @app.exception_handler(RequestValidationError)
    async def invalid_body(req, exc):
        error = exc.errors()[0]
        return JSONResponse(
            {"error": " / ".join(map(str, error["loc"][1:])) + " " + error["msg"]}, 422
        )

    @app.exception_handler(OSError)
    @app.exception_handler(BadZipFile)
    @app.exception_handler(sqlite3.Error)
    async def storage_error(req, exc):
        return JSONResponse(
            {"error": f"存储操作失败，请检查磁盘空间、文件占用和数据库。{exc}"}, 409
        )

    @app.get("/api/trash")
    def trash():
        return lib.trash_list()

    @app.post("/api/trash/purge")
    def purge(item: Destroy):
        lib.purge(item)
        return {"removed": item.id}

    @app.post("/api/batch")
    def batch(job: Batch):
        result = lib.apply_batch(job)
        if job.action == "export":
            if desktop_save:
                return desktop_save("LitMind-cards.zip", result)
            return Response(
                result,
                media_type="application/zip",
                headers={
                    "Content-Disposition": 'attachment; filename="LitMind-cards.zip"'
                },
            )
        return result

    @app.post("/api/inbox/batch")
    def inbox_batch(names: list[str]):
        return lib.take_many(names)

    @app.get("/api/library")
    def status():
        if lib is None:
            return {"error": error, "setup": FROZEN and not settings().exists()}
        if not lib.db.is_file():
            return {"error": "数据库路径失效，请重新选择已有库或新建空库"}
        return {"home": str(lib.home), "base": str(lib.base)}

    @app.post("/api/library")
    def choose(item: recovery.Choose):
        nonlocal lib
        if persist:
            program_dirs()
        current = lib if lib and lib.db.is_file() else None
        lib = recovery.choose(current, item, persist=persist)
        return status()

    @app.post("/api/library/verify")
    def offline(file: UploadFile):
        with tempfile.TemporaryDirectory(
            dir=PROGRAM / "cache" if persist else None
        ) as tmp:
            path = Path(tmp) / "backup.zip"
            with path.open("xb") as out:
                shutil.copyfileobj(file.file, out)
            with recovery.staged(path, Path(tmp)) as (_, meta):
                return meta

    @app.post("/api/attachments/check")
    def check_attachments():
        return recovery.check_attachments(lib)

    @app.get("/api/backups")
    def backups():
        return recovery.inventory(lib)

    @app.post("/api/backups/verify")
    def verify(name: str):
        return recovery.preview(lib, recovery.backup_path(lib, name))

    @app.post("/api/backups/import")
    def import_backup(file: UploadFile):
        dest = recovery.backup_dir(lib.base) / ("Imported-" + uuid4().hex[:14] + ".zip")
        part = dest.with_suffix(".part")
        try:
            with part.open("xb") as out:
                shutil.copyfileobj(file.file, out)
            recovery.inspect(part)
            part.rename(dest)
            try:
                return recovery.preview(lib, dest)
            except Exception:
                dest.unlink(missing_ok=True)
                raise
        finally:
            part.unlink(missing_ok=True)

    @app.post("/api/backups/restore")
    def restore_backup(request: recovery.Recover):
        nonlocal lib
        result = recovery.restore(lib, request)
        lib = Library(lib.base)
        return result

    @app.post("/api/backups/switch")
    def switch(request: recovery.Switch):
        nonlocal lib
        lib = recovery.activate(lib, request)
        return recovery.inventory(lib)

    @app.get("/api/papers")
    def search(
        q: str = "",
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0),
        section: str = "全部文献",
        source: str = "",
        discipline: str = "",
        sort_year: bool = False,
    ):
        return lib.search(
            q,
            limit,
            offset,
            section=section,
            source=source,
            discipline=discipline,
            sort_year=sort_year,
        )

    @app.get("/api/overview")
    def overview():
        return lib.overview()

    @app.get("/api/papers/{pid}/history")
    def paper_history(pid: str):
        return lib.versions(pid)

    @app.post("/api/papers/{pid}/restore")
    def restore_paper(pid: str, request: RestoreRequest):
        return lib.restore(pid, request)

    @app.get("/api/reflections/{rid}/history")
    def reflection_history(rid: int):
        return lib.versions(rid, reflection=True)

    @app.post("/api/reflections/{rid}/restore")
    def restore_reflection(rid: int, request: RestoreRequest):
        return lib.restore(rid, request, reflection=True)

    @app.post("/api/papers")
    def create(meta: Metadata):
        return lib.ingest(meta=meta)

    @app.post("/api/pdf")
    def upload(
        file: UploadFile,
        target: str | None = Form(None),
        translation: bool = Form(False),
        version: int | None = Form(None),
    ):
        with lib.stage(file.file) as path:
            return lib.ingest(
                path=path,
                title=Path(file.filename or "文献.pdf").stem,
                upload_name=file.filename or "文献.pdf",
                target=target,
                translation=translation,
                version=version,
            )

    @app.post("/api/md-folder")
    def upload_folder(
        files: list[UploadFile],
        paths: Annotated[list[str], Form()],
        target: str | None = Form(None),
        translation: bool = Form(False),
        version: int | None = Form(None),
    ):
        if len(files) != len(paths) or len({p.split("/")[0] for p in paths}) != 1:
            raise ValueError("请一次选择一个 MD 文件夹")
        with tempfile.TemporaryDirectory(dir=lib.temp) as tmp:
            for file, name in zip(files, paths):
                out = member(Path(tmp), name)
                if "/" not in name or not accepted(out) or out.exists():
                    raise ValueError("不支持或重复的附件路径")
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("xb") as f:
                    shutil.copyfileobj(file.file, f)
            return lib.ingest(
                path=Path(tmp) / paths[0].split("/")[0],
                target=target,
                translation=translation,
                version=version,
            )

    @app.get("/api/inbox")
    def inbox():
        return lib.inbox_files()

    @app.get("/api/knowledge")
    def knowledge(q: str = "", category: str = "", use: str = "", offset: int = 0):
        return lib.knowledge(q, category, use, max(offset, 0), 50)

    @app.post("/api/inbox")
    def take(name: str, target: str | None = None, translation: bool = False):
        return lib.take_inbox(name, target=target, translation=translation)

    @app.get("/api/papers/{pid}")
    def detail(pid: str):
        return lib.get(pid)

    @app.patch("/api/papers/{pid}")
    def edit(pid: str, edit: Edit):
        return lib.update(pid, edit)

    @app.post("/api/papers/{pid}/merge")
    def merge(pid: str, request: MergeRequest):
        return lib.update(pid, request.edit, merge=request)

    @app.get("/api/papers/{pid}/pdf")
    def pdf(pid: str, translation: bool = False):
        path = lib.pdf(pid, translation)
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=path.name,
            content_disposition_type="inline",
        )

    @app.post("/api/papers/{pid}/reveal")
    def reveal(pid: str, translation: bool = False, md: bool = False):
        return lib.reveal(pid, translation=translation, md=md)

    @app.get("/api/papers/{pid}/source-md")
    def source_md(pid: str, translation: bool = False):
        return FileResponse(
            lib.md(pid, translation),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Security-Policy": "default-src 'none'"},
        )

    @app.post("/api/papers/{pid}/release")
    def release(pid: str, version: int):
        return lib.release(pid, version)

    @app.get("/api/papers/{pid}/markdown")
    def export(pid: str, private: bool = False):
        return Response(
            markdown(
                lib.get(pid), lib.reflections() if private else [], private=private
            ),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{pid}.md"'},
        )

    if desktop_save:

        @app.post("/api/papers/{pid}/export")
        def save_card(pid: str, private: bool = False):
            return desktop_save(f"{pid}.md", export(pid, private).body)

    @app.get("/api/reflection-page")
    def reflection_page(category: str, q: str = "", offset: int = Query(0, ge=0)):
        matches = [
            r
            for r in lib.reflections()
            if r["category"] == category
            and q.strip().casefold()
            in " ".join([r["text"], r["progress"], *r["papers"]]).casefold()
        ]
        return {"items": matches[offset : offset + 50], "total": len(matches)}

    @app.get("/api/reflections")
    def reflections():
        return lib.reflections()

    @app.post("/api/reflections")
    def record(item: Reflection, rid: int | None = None, version: int | None = None):
        return lib.reflect(item, rid, version)

    @app.post("/api/backup")
    def backup():
        return {"file": lib.backup(), "scope": "database", "complete": True}

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(build_app(), host="127.0.0.1", port=8765, access_log=False)
