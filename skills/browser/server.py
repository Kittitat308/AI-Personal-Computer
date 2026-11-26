import asyncio
import contextlib
import sys

from mcp.server.mcpserver import MCPServer

from browser import BrowserController
from config import MCP_HOST, MCP_PORT


BROWSER = BrowserController()
SERVER = MCPServer(
    name="browser",
    instructions="Use these tools only for opening websites and closing the managed browser.",
)


@SERVER.tool(
    description=(
        "Open a website in a new browser tab. The url argument must be the "
        "website's full URL exactly as written in the task."
    )
)
async def open_website(url: str) -> dict:
    return await BROWSER.open_website(url)


@SERVER.tool(description="Close the managed browser session and all of its tabs.")
async def close_browser() -> dict:
    return await BROWSER.close_browser()


async def wait_for_shutdown() -> None:
    await asyncio.to_thread(sys.stdin.buffer.readline)


async def main() -> None:
    server_task = asyncio.create_task(
        SERVER.run_streamable_http_async(
            host=MCP_HOST,
            port=MCP_PORT,
            streamable_http_path="/mcp",
        )
    )
    shutdown_task = asyncio.create_task(wait_for_shutdown())

    done, _ = await asyncio.wait(
        {server_task, shutdown_task},
        return_when=asyncio.FIRST_COMPLETED,
    )

    if shutdown_task in done:
        await BROWSER.close()
        server_task.cancel()

        with contextlib.suppress(asyncio.CancelledError):
            await server_task
    else:
        shutdown_task.cancel()
        await server_task


if __name__ == "__main__":
    asyncio.run(main())
