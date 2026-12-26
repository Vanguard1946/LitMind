"""Package a fresh PyInstaller directory, never a user's running copy."""

import hashlib
import json
import sys
from importlib.metadata import distributions
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def notices():
    python = Path(sys.base_prefix)
    license_file = next(python.glob("LICENSE_PYTHON.txt"), python / "LICENSE.txt")
    yield "licenses/Python.txt", license_file
    for dist in distributions():
        for item in dist.files or ():
            parts = item.parts
            if len(parts) < 2 or not parts[0].endswith(".dist-info"):
                continue
            if parts[1].lower().startswith(("license", "copying", "notice")):
                yield "licenses/" + item.as_posix(), Path(item.locate())
    modules = ROOT / "frontend/node_modules"
    for name in ("react", "react-dom", "lucide-react", "scheduler"):
        folder = modules / name
        if name == "scheduler":
            folder = (modules / "react-dom").resolve().parent / name
        package = json.loads((folder / "package.json").read_text(encoding="utf8"))
        yield f"licenses/{name}-{package['version']}/LICENSE", folder / "LICENSE"


def payload(bundle):
    allowed = {"LitMind.exe", "LitMind-MCP.exe", "_internal"}
    if {p.name for p in bundle.iterdir()} != allowed:
        raise ValueError("需要未运行过的 PyInstaller 目录")
    runtimes = bundle / "_internal/webview/lib/runtimes"
    for arch in ("win-arm64", "win-x64", "win-x86"):
        loader = runtimes / arch / "native/WebView2Loader.dll"
        if not loader.is_file():
            raise FileNotFoundError(loader)
    for p in bundle.rglob("*"):
        if p.is_symlink() or p.is_junction() or not p.resolve().is_relative_to(bundle):
            raise ValueError(f"不打包外部链接 {p.name}")
        if p.is_file():
            yield p.relative_to(bundle).as_posix(), p
    yield "使用说明.txt", ROOT / "desktop/使用说明.txt"
    for path in (
        "docs/AI接入指引.md",
        "skills/litmind/SKILL.md",
        "skills/litmind/references/reading.md",
        "skills/litmind/references/cli.md",
    ):
        yield path, ROOT / path
    for name, source in notices():
        yield "docs/" + name, source


def package(bundle):
    version = json.loads(
        (ROOT / "frontend/package.json").read_text(encoding="utf-8-sig")
    )["version"]
    output = ROOT / "dist" / "上传版" / f"LitMind-Portable-v{version}-win-x64.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".part")
    private_dirs = {
        "config",
        "cache",
        "logs",
        "__pycache__",
        ".git",
        ".codex",
        "backups",
    }
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as z:
        for name, source in sorted(payload(bundle)):
            path = Path(name.lower())
            if (
                path.is_absolute()
                or ".." in path.parts
                or private_dirs.intersection(path.parts)
                or path.name
                in {"library.json", "litmind.local.json", ".env", "config.toml"}
                or (path.suffix == ".zip" and name != "_internal/base_library.zip")
                or path.suffix
                in {
                    ".db",
                    ".sqlite",
                    ".sqlite3",
                    ".log",
                    ".pdf",
                    ".bak",
                    ".db-wal",
                    ".db-shm",
                    ".key",
                    ".pfx",
                    ".sql",
                    ".lnk",
                    ".docx",
                    ".xlsx",
                }
            ):
                raise ValueError(name)
            # Fixed metadata keeps local timestamps and file attributes out of releases.
            entry = ZipInfo("LitMind/" + name)
            entry.compress_type = ZIP_DEFLATED
            z.writestr(entry, source.read_bytes())
    with ZipFile(tmp) as z:
        if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("ZIP 校验失败")
        print(len(z.namelist()), "files")
    tmp.replace(output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    (output.parent.parent / (output.name + ".sha256")).write_text(
        f"{digest}  {output.name}\n", encoding="ascii"
    )
    print(output, output.stat().st_size, digest)


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve())
