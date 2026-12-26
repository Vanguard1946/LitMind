"""Local WebView2 host. The window and the HTTP listener share one lifetime."""

import logging
import secrets
import socket
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import uvicorn

from .web import build_app
from .workspace import PROGRAM, ROOT, program_dirs

TITLE = "LitMind · 个人文献库"


@contextmanager
def local_server(home=None, *, desktop_save=None):
    # Hand the bound socket to Uvicorn without releasing the ephemeral port.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        secret = secrets.token_urlsafe(32)
        app = build_app(home, desktop_session=(host, secret), desktop_save=desktop_save)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=sock.getsockname()[1],
                access_log=False,
                log_config=None,
                loop="asyncio",
                http="h11",
                ws="none",
                lifespan="on",
                proxy_headers=False,
                timeout_keep_alive=2,
            )
        )
        worker = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, name="LitMind HTTP"
        )
        worker.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("本机服务启动失败")
                time.sleep(0.03)
            yield "http://" + host + "/", secret
        finally:
            server.should_exit = True
            worker.join()


def doi_link(url):
    try:
        u = urlsplit(url)
        return (
            u.scheme == "https"
            and u.netloc.lower() == "doi.org"
            and u.path.startswith("/10.")
            and not any(ord(c) < 32 for c in url)
        )
    except ValueError:
        return False


def save_export(name, data):
    import os
    from pathlib import Path
    from uuid import uuid4

    import webview

    suffix = Path(name).suffix
    kind = {".md": "Markdown (*.md)", ".zip": "ZIP (*.zip)"}[suffix]
    paths = webview.windows[0].create_file_dialog(
        webview.FileDialog.SAVE, save_filename=name, file_types=(kind,)
    )
    if not paths:
        return {"saved": False}
    target = Path(paths[0])
    if target.suffix.lower() != suffix:
        raise ValueError("扩展名应为 " + suffix)
    # SaveFileDialog confirms overwrites. Never truncate an existing file on failure.
    part = target.parent / (uuid4().hex + ".part")
    try:
        with part.open("xb") as tmp:
            tmp.write(data)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return {"saved": True, "name": target.name}


def show_window(origin, secret):
    import ctypes
    import os
    from pathlib import Path

    import webview
    import win32api
    import win32gui

    loader_path = (
        Path(webview.__file__).parent / "lib/runtimes/win-x64/native/WebView2Loader.dll"
    )
    loader = ctypes.WinDLL(str(loader_path))
    version = ctypes.c_void_p()
    if (
        loader.GetAvailableCoreWebView2BrowserVersionString(None, ctypes.byref(version))
        or not version.value
    ):
        raise RuntimeError("未找到可用的 Microsoft Edge WebView2 运行时")
    ctypes.windll.ole32.CoTaskMemFree(version)
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["ALLOW_DOWNLOADS"] = True
    # Unhandled popups must never open in the system browser.
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    w, h = win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
    window = webview.create_window(
        TITLE,
        origin,
        width=min(1280, max(760, w - 100)),
        height=min(850, max(530, h - 110)),
        min_size=(640, 480),
        background_color="#f7f9f7",
        text_select=True,
        localization={
            "global.quitConfirmation": "有未保存的修改。确认放弃修改并退出 LitMind？",
            "windows.fileFilter.allFiles": "所有文件",
            "linux.openFolder": "选择文献库根目录",
        },
    )

    def choose_folder():
        paths = window.create_file_dialog(webview.FileDialog.FOLDER)
        return paths[0] if paths else None

    window.expose(choose_folder)

    def authorize(sender, args):
        # This native callback runs synchronously, before WebView2 sends bytes.
        if str(args.Request.Uri).startswith(origin):
            args.Request.Headers.SetHeader("X-LitMind-Session", secret)

    def navigation(sender, args):
        if str(args.Uri) not in (origin, origin + "index.html"):
            args.Cancel = True

    def popup(sender, args):
        args.Handled = True
        url = str(args.Uri)
        if args.IsUserInitiated and doi_link(url):
            try:
                os.startfile(url)
            except OSError:
                win32gui.MessageBox(0, "无法打开 DOI，请检查默认浏览器。", TITLE, 16)

    def draft(sender, args):
        window.confirm_close = str(sender.DocumentTitle).startswith("* ")

    def ready(sender, args):
        if not args.IsSuccess:
            win32gui.MessageBox(
                0, "WebView2 初始化失败，请检查运行时和程序目录写入权限。", TITLE, 16
            )
            window.native.Close()
            return
        core = sender.CoreWebView2
        core.WebResourceRequested += authorize
        core.NewWindowRequested -= window.native.browser.on_new_window_request
        core.NewWindowRequested += popup
        core.DocumentTitleChanged += draft
        core.Settings.IsPasswordAutosaveEnabled = False
        core.Settings.IsGeneralAutofillEnabled = False

    def prepare():
        control = window.native.browser.webview
        control.NavigationStarting += navigation
        control.CoreWebView2InitializationCompleted += ready

    window.events.before_show += prepare
    webview.start(
        gui="edgechromium",
        storage_path=str(PROGRAM / "cache" / "WebView2"),
        private_mode=False,
        icon=str(ROOT / "desktop" / "LitMind.ico"),
    )


def main():
    import ctypes

    import win32api
    import win32event
    import win32gui
    import winerror

    mutex = win32event.CreateMutex(None, False, r"Local\LitMind.Desktop.v1")
    try:
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            for _ in range(50):
                hwnd = win32gui.FindWindow(None, TITLE)
                if hwnd:
                    if win32gui.IsIconic(hwnd):
                        win32gui.ShowWindow(hwnd, 9)
                    try:
                        win32gui.SetForegroundWindow(hwnd)
                    except win32gui.error:
                        win32gui.FlashWindow(hwnd, True)
                    break
                time.sleep(0.1)
            return
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LitMind.Desktop")
        program_dirs()
        logging.basicConfig(
            filename=PROGRAM / "logs" / "desktop.log",
            encoding="utf8",
            level=logging.WARNING,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        if not (ROOT / "frontend" / "dist" / "index.html").is_file():
            raise FileNotFoundError("缺少前端文件，请完整解压程序目录")
        with local_server(desktop_save=save_export) as (origin, secret):
            show_window(origin, secret)
    except Exception as exc:
        logging.getLogger(__name__).exception("桌面启动失败")
        if isinstance(exc, FileNotFoundError):
            hint = "程序文件缺失。请将完整 ZIP 解压到新目录后重试。"
        elif isinstance(exc, PermissionError):
            hint = "无法访问程序文件。请检查目录写入权限。"
        else:
            hint = "请查看程序目录下的 logs/desktop.log。"
        win32gui.MessageBox(
            0,
            f"无法启动 LitMind。{hint}\n\n{exc}",
            TITLE,
            16,
        )
        raise SystemExit(1) from exc
    finally:
        mutex.Close()


if __name__ == "__main__":
    main()
