import asyncio
import contextlib

import httpx
from playwright.async_api import async_playwright

from config import CHROMIUM_URL


class VideoPlayer:
    """Plays videos in the browser that the chromium service shares between
    skills, so closing the browser also stops the video."""

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.lock = asyncio.Lock()

    async def _context(self):
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{CHROMIUM_URL}/open")
            response.raise_for_status()
            cdp_url = response.json()["cdp_url"]
        async with self.lock:
            if self.browser is None or not self.browser.is_connected():
                if self.playwright is None:
                    self.playwright = await async_playwright().start()
                self.browser = await self.playwright.chromium.connect_over_cdp(cdp_url)
            return self.browser.contexts[0]

    async def play(self, url: str) -> None:
        context = await self._context()
        page = await context.new_page()
        # Answers as soon as YouTube starts sending the page; the video
        # keeps loading and plays on its own, so the user hears the
        # answer seconds earlier.
        await page.goto(url, wait_until="commit", timeout=30000)
        await page.bring_to_front()
        for other in list(context.pages):
            if other is not page and other.url == "about:blank":
                with contextlib.suppress(Exception):
                    await other.close()

    async def close(self) -> None:
        """Disconnect when the skill stops; the browser itself stays open."""
        playwright, self.playwright, self.browser = self.playwright, None, None
        if playwright is not None:
            with contextlib.suppress(Exception):
                await playwright.stop()
