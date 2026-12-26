"""Interactive Windows launcher. No machine-wide startup registration."""

import asyncio
import webbrowser

import uvicorn

from .web import build_app


async def main():
    server = uvicorn.Server(
        uvicorn.Config(build_app(), host="127.0.0.1", port=8765, access_log=False)
    )

    async def launch():
        while not server.started:
            await asyncio.sleep(0.1)
        await asyncio.to_thread(webbrowser.open, "http://127.0.0.1:8765/")

    task = asyncio.create_task(launch())
    try:
        await server.serve()
    finally:
        task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
