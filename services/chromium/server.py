"""The one browser that skills share.

Skills ask this service to open the browser and get back an address they
connect to with Playwright (``connect_over_cdp``). Every skill's tabs are then
in the same window and profile, so closing the browser closes them all.

POST /open  -> {"cdp_url": ...}  starts the browser when it is not running
POST /close -> {"closed": bool}  closes the browser and all of its tabs
"""
import asyncio
import contextlib
import socket
import sys

import uvicorn
from playwright.async_api import async_playwright
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from config import BROWSER_ARGUMENTS, HOST, SERVICE_PORT, USER_DATA_DIR


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, 0))
        return int(listener.getsockname()[1])


class Browser:
    def __init__(self) -> None:
        self.playwright = None
        self.context = None
        self.lock = asyncio.Lock()
        # The same port every time the browser starts, so skills that are
        # already connected find it again.
        self.cdp_port = _free_port()

    def _running(self) -> bool:
        try:
            browser = self.context.browser if self.context else None
            return browser is not None and browser.is_connected()
        except Exception:
            return False

    def _on_closed(self, context) -> None:
        # The user closed the window, or the browser stopped.
        if self.context is context:
            self.context = None

    async def open(self) -> str:
        async with self.lock:
            if not self._running():
                await self._close()
                USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
                self.playwright = await async_playwright().start()
                try:
                    self.context = await self.playwright.chromium.launch_persistent_context(
                        user_data_dir=str(USER_DATA_DIR),
                        headless=False,
                        no_viewport=True,
                        # Only this computer may connect.
                        args=[*BROWSER_ARGUMENTS, f"--remote-debugging-port={self.cdp_port}",
                              f"--remote-debugging-address={HOST}"],
                    )
                except Exception:
                    await self._close()
                    raise
                self.context.on("close", self._on_closed)
            return f"http://{HOST}:{self.cdp_port}"

    async def close(self) -> bool:
        async with self.lock:
            was_open = self._running()
            await self._close()
            return was_open

    async def _close(self) -> None:
        context, playwright = self.context, self.playwright
        self.context = None
        self.playwright = None
        if context is not None:
            with contextlib.suppress(Exception):
                await context.close()
        if playwright is not None:
            with contextlib.suppress(Exception):
                await playwright.stop()


BROWSER = Browser()


async def open_browser(request):
    return JSONResponse({"cdp_url": await BROWSER.open()})


async def close_browser(request):
    return JSONResponse({"closed": await BROWSER.close()})


APP = Starlette(routes=[
    Route("/open", open_browser, methods=["POST"]),
    Route("/close", close_browser, methods=["POST"]),
])


async def wait_for_shutdown() -> None:
    await asyncio.to_thread(sys.stdin.buffer.readline)


async def main() -> None:
    server = uvicorn.Server(uvicorn.Config(APP, host=HOST, port=SERVICE_PORT, log_level="warning"))
    server_task = asyncio.create_task(server.serve())
    shutdown_task = asyncio.create_task(wait_for_shutdown())
    done, _ = await asyncio.wait({server_task, shutdown_task}, return_when=asyncio.FIRST_COMPLETED)
    if shutdown_task in done:
        await BROWSER.close()
        server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError):
            await server_task
    else:
        shutdown_task.cancel()
        await server_task


if __name__ == "__main__":
    asyncio.run(main())
