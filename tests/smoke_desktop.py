"""Exercise a copied Windows bundle, with only synthetic data and no developer PATH."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

import httpx
import win32con
import win32gui
import win32process
from mcp.client.stdio import stdio_client
from playwright.sync_api import expect, sync_playwright

from backend.library import ROOT, Library
from mcp import ClientSession, StdioServerParameters
from tests.test_litmind import make_md, make_pdf


def windows(proc):
    found = []

    def visit(hwnd, _):
        if win32process.GetWindowThreadProcessId(hwnd)[
            1
        ] == proc.pid and win32gui.IsWindowVisible(hwnd):
            found.append(
                (hwnd, win32gui.GetClassName(hwnd), win32gui.GetWindowText(hwnd))
            )

    win32gui.EnumWindows(visit, None)
    return found


def dialog(proc):
    for _ in range(80):
        for hwnd, cls, _ in windows(proc):
            if cls == "#32770":
                return hwnd
        time.sleep(0.1)
    raise AssertionError(f"No native dialog {windows(proc)}")


def native_path(proc, path):
    parent = dialog(proc)
    time.sleep(0.6)
    for _ in range(40):
        edits = []

        def visit(hwnd, _, edits=edits):
            if win32gui.GetClassName(hwnd) == "Edit" and win32gui.IsWindowVisible(hwnd):
                edits.append(hwnd)

        win32gui.EnumChildWindows(parent, visit, None)
        if len(edits) == 1:
            win32gui.SendMessage(edits[0], win32con.WM_SETTEXT, 0, str(path))
            assert win32gui.SendMessage(
                edits[0], win32con.WM_GETTEXTLENGTH, 0, 0
            ) == len(str(path))
            ok = win32gui.GetDlgItem(parent, 1)
            time.sleep(0.15)
            win32gui.PostMessage(ok, win32con.BM_CLICK, 0, 0)
            if path.is_dir():
                time.sleep(0.65)
                if win32gui.IsWindowVisible(parent) and win32gui.IsWindowVisible(ok):
                    win32gui.PostMessage(ok, win32con.BM_CLICK, 0, 0)
            return
        time.sleep(0.1)
    raise AssertionError("Cannot identify file name control")


def dismiss(proc):
    win32gui.PostMessage(dialog(proc), win32con.WM_COMMAND, 2, 0)


def application(proc):
    return next(
        hwnd for hwnd, cls, _ in windows(proc) if cls.startswith("WindowsForms")
    )


def debug_page(pw, proc, port):
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(trust_env=False, timeout=1) as client:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError(f"Desktop exited {proc.returncode}")
            try:
                tabs = client.get(url + "/json/list").json()
                if any(
                    t["url"].startswith("http://127.0.0.1:") and t["type"] == "page"
                    for t in tabs
                ):
                    browser = pw.chromium.connect_over_cdp(url, timeout=8000)
                    return browser.contexts[0].pages[0]
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
    raise RuntimeError("No WebView2 page")


async def mcp_check(app, env, folder, version=None):
    params = StdioServerParameters(
        command=str(app / "LitMind-MCP.exe"), env=env, cwd=str(folder)
    )
    log = folder / "stdio.log"
    with log.open("w", encoding="utf8") as err:
        await check_session(params, err, version)
    messages = log.read_text(encoding="utf8", errors="replace")
    assert "Traceback" not in messages, messages


async def check_session(params, err, version):
    async with (
        stdio_client(params, errlog=err) as (reader, writer),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()
        tools = {t.name for t in (await session.list_tools()).tools}
        assert "save_close_reading" in tools
        data = await session.call_tool("search_papers", {"query": "", "limit": 1})
        assert not data.isError
        result = data.structuredContent or json.loads(data.content[0].text)
        assert result["total"] == 1
        if version is not None:
            result = await session.call_tool(
                "save_discussion",
                {
                    "paper_id": "L000001",
                    "version": version,
                    "conclusions": "Concurrent test",
                },
            )
            assert not result.isError, result.content
        print("stdio OK", len(tools), flush=True)


def exercise(page, proc, exe, env, folder):
    page.set_default_timeout(6500)
    page.on("pageerror", lambda e: print("page error", str(e), flush=True))

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    expect(page.get_by_text("打开或创建文献库")).to_be_visible()
    page.screenshot(path=str(ROOT / ".venv" / "desktop-first.png"))
    page.wait_for_function("typeof window.pywebview?.api?.choose_folder === 'function'")
    assert httpx.get(page.url, trust_env=False).status_code == 403
    assert (
        subprocess.run([exe], env=env, cwd=folder, timeout=12, check=False).returncode
        == 0
    )
    print("window + instance + session OK", flush=True)
    button("选择文件夹").click()
    dismiss(proc)
    home = folder / "文献库"
    home.mkdir()
    button("选择文件夹").click()
    native_path(proc, home)
    expect(page.get_by_label("文献库根目录")).to_have_value(str(home))
    page.once("dialog", lambda d: d.accept())
    button("创建新库").click()
    expect(page.get_by_text("从第一篇论文开始")).to_be_visible()
    overview = page.evaluate("async () => (await fetch('/api/overview')).json()")
    assert overview["disciplines"] == [] and not any(overview["counts"].values())
    expect(page.get_by_label("学科", exact=True).locator("option")).to_have_count(1)
    print("Empty library and no disciplines OK", flush=True)
    pdf = make_pdf(folder / "demo.pdf")
    page.evaluate(
        """() => {const i=document.createElement('input');i.type='file';i.id='synthetic';i.hidden=true;document.body.appendChild(i)}"""
    )
    page.locator("#synthetic").set_input_files(pdf)
    page.locator(".drop").first.evaluate(
        """el=>{const dt=new DataTransfer();dt.items.add(document.getElementById('synthetic').files[0]);el.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));}"""
    )
    expect(page.get_by_text("Urban climate (demo)", exact=True)).to_be_visible()
    page.get_by_text("查看原文 ·", exact=False).first.click()
    expect(page.locator("iframe.sourceViewer")).to_be_visible()
    page.wait_for_timeout(600)
    page.screenshot(path=str(ROOT / ".venv" / "desktop-pdf.png"))
    page.locator("dialog dialog").get_by_role("button", name="关闭").click()
    button("编辑").click()
    page.locator("dialog input[webkitdirectory]").set_input_files(
        make_md(folder / "目录")
    )
    page.get_by_text("查看 MD", exact=True).click()
    expect(page.frame_locator("iframe.sourceViewer").locator("body")).to_contain_text(
        "Synthetic paper"
    )
    page.locator("dialog dialog").get_by_role("button", name="关闭").click()
    button("原文与译文").click()
    button("编辑").click()
    translated = make_pdf(folder / "译文.pdf")
    with translated.open("ab") as out:
        out.write(b"\n% translation")
    page.get_by_label("选择译文 PDF").set_input_files(translated)
    page.get_by_text("查看译文 · 2 页").click()
    expect(page.locator("iframe.sourceViewer")).to_be_visible()
    page.locator("dialog dialog").get_by_role("button", name="关闭").click()
    button("编辑").click()
    md = make_md(folder / "自译版")
    (md / "auto" / "full.md").write_text("中文译文", encoding="utf8")
    with page.expect_file_chooser() as chooser:
        button("添加译文 MD 文件夹").click()
    chooser.value.set_files(md)
    page.get_by_text("查看译文 MD", exact=True).click()
    expect(page.frame_locator("iframe.sourceViewer").locator("body")).to_contain_text(
        "中文译文"
    )
    page.locator("dialog dialog").get_by_role("button", name="关闭").click()
    button("题录信息").click()
    print("PDF + MD + translation OK", flush=True)
    button("导出已保存版").click()
    button("另存为 Markdown").click()
    dismiss(proc)
    expect(page.get_by_text("已取消导出")).to_be_visible()
    button("另存为 Markdown").click()
    exported = folder / "导出.md"
    native_path(proc, exported)
    for _ in range(60):
        if exported.is_file() and exported.stat().st_size:
            break
        time.sleep(0.1)
    assert "Urban climate" in exported.read_text(encoding="utf8")
    button("返回").click()
    print("native save OK", flush=True)
    button("编辑").click()
    page.get_by_label("作者", exact=True).fill("Temporary draft")
    page.get_by_label("学科分类", exact=True).fill("示例分类")
    page.wait_for_function("document.title.startsWith('* ')")
    time.sleep(0.2)
    win32gui.PostMessage(application(proc), win32con.WM_CLOSE, 0, 0)
    dismiss(proc)
    expect(page.get_by_label("作者", exact=True)).to_have_value("Temporary draft")
    button("保存修改").click()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    button("关闭").click()
    page.screenshot(path=str(ROOT / ".venv" / "desktop-list.png"))
    expect(page.get_by_label("学科", exact=True).locator("option")).to_have_text(
        ["全部学科", "示例分类"]
    )
    button("批量处理").click()
    button("全选本页").click()
    page.get_by_label("批量操作", exact=True).select_option("export")
    button("执行操作").click()
    archive = folder / "批量导出.zip"
    native_path(proc, archive)
    expect(button("执行操作")).to_be_enabled()
    with ZipFile(archive) as z:
        assert z.testzip() is None
        assert any(b"Urban climate" in z.read(n) for n in z.namelist())
    print("ZIP OK", flush=True)
    button("退出批量").click()
    page.locator(".paper").first.click()
    button("编辑").click()
    page.get_by_label("作者", exact=True).fill("Unsaved draft")
    from concurrent.futures import ThreadPoolExecutor

    version = Library(home).get("L000001")["version"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, mcp_check(exe.parent, env, folder, version)).result(
            timeout=20
        )
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("已保留草稿", exact=False)).to_be_visible()
    expect(page.get_by_label("作者", exact=True)).to_have_value("Unsaved draft")
    page.once("dialog", lambda d: d.accept())
    button("取消").click()
    page.wait_for_function("!document.title.startsWith('* ')")
    time.sleep(0.25)
    print("MCP concurrent draft OK", flush=True)
    win32gui.PostMessage(application(proc), win32con.WM_CLOSE, 0, 0)
    assert proc.wait(timeout=15) == 0
    assert Library(home).get("L000001")["meta"]["authors"] == "Temporary draft"
    print("draft + close OK", flush=True)


def unpack(bundle, app):
    if bundle.is_dir():
        shutil.copytree(bundle, app)
    else:
        with ZipFile(bundle) as archive:
            assert archive.testzip() is None
            archive.extractall(app.parent)
        (app.parent / "LitMind").rename(app)
        assert (app / "skills/litmind/SKILL.md").is_file()
        assert (app / "docs/AI接入指引.md").is_file()
    assert not any((app / d).exists() for d in ("config", "cache", "logs"))


def run(bundle):
    with tempfile.TemporaryDirectory(
        prefix="LitMind 测试 ", ignore_cleanup_errors=True
    ) as tmp:
        folder = Path(tmp)
        app = folder / "软件"
        unpack(bundle, app)
        exe = app / "LitMind.exe"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("PYTHON", "CONDA", "LITMIND", "WEBVIEW2"))
        }
        env["PATH"] = (
            os.environ["SystemRoot"] + r"\System32;" + os.environ["SystemRoot"]
        )
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port}"
        proc = subprocess.Popen([exe], cwd=folder, env=env)
        try:
            with sync_playwright() as pw:
                page = debug_page(pw, proc, port)
                exercise(page, proc, exe, env, folder)
            asyncio.run(mcp_check(app, env, folder))
            upgraded = folder / "新版"
            unpack(bundle, upgraded)
            shutil.copytree(app / "config", upgraded / "config")
            proc = subprocess.Popen([upgraded / "LitMind.exe"], cwd=folder, env=env)
            with sync_playwright() as pw:
                page = debug_page(pw, proc, port)
                expect(page.locator(".paper").first).to_contain_text("Urban climate")
                page.locator(".paper").first.click()
                expect(page.locator("dialog")).to_contain_text("Temporary draft")
                win32gui.PostMessage(application(proc), win32con.WM_CLOSE, 0, 0)
                assert proc.wait(timeout=15) == 0
            print("Reopen with copied config OK", flush=True)
        finally:
            if proc.poll() is None:
                print("windows", windows(proc))
                for hwnd, cls, _title in windows(proc):
                    if cls == "#32770":
                        parts = []
                        win32gui.EnumChildWindows(
                            hwnd,
                            lambda h, _, parts=parts: parts.append(
                                win32gui.GetWindowText(h)
                            ),
                            None,
                        )
                        print("dialog", parts[:10])
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
            log = app / "logs" / "desktop.log"
            if log.exists() and log.stat().st_size:
                print(log.read_text(encoding="utf8")[-1800:])


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
