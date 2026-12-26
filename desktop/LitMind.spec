# Windows x64 directory distribution. Neither analysis includes runtime state.
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).parent
icon = str(root / "desktop/LitMind.ico")
common = dict(
    pathex=[str(root)],
    excludes=[
        "tkinter",
        "pytest",
        "playwright",
        "IPython",
        "numpy",
        "matplotlib",
        "PyQt5",
        "PySide6",
    ],
)
ui = Analysis(
    [str(root / "desktop/launch.py")],
    datas=[(str(root / "frontend/dist"), "frontend/dist"), (icon, "desktop")],
    hiddenimports=[
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "clr",
        "uvicorn.logging",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan.on",
    ],
    **common,
)
mcp = Analysis([str(root / "mcp/server.py")], datas=copy_metadata("mcp"), **common)


def windows_files(entries):
    # pywebview resolves all three Windows runtime paths at import, even on x64.
    unused = (
        "webview/lib/pywebview-android.jar",
        "webview/lib/WebBrowserInterop.x86.dll",
        "clr_loader/ffi/dlls/x86/",
    )
    return [e for e in entries if not Path(e[0]).as_posix().startswith(unused)]


def binary(analysis, name, console):
    return EXE(
        PYZ(analysis.pure),
        analysis.scripts,
        [],
        exclude_binaries=True,
        name=name,
        icon=icon,
        console=console,
        upx=False,
    )


gui = binary(ui, "LitMind", False)
stdio = binary(mcp, "LitMind-MCP", True)
bundle = COLLECT(
    gui,
    stdio,
    windows_files(ui.binaries),
    windows_files(ui.datas),
    mcp.binaries,
    mcp.datas,
    name="LitMind",
    upx=False,
)
