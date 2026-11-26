import asyncio
import contextlib
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer

from calendar_service import CalendarService
from config import MCP_HOST, MCP_PORT, PROJECT_ROOT, TOKEN_PATH


CALENDAR = CalendarService(
    project_root=PROJECT_ROOT,
    token_path=TOKEN_PATH,
)
SERVER = MCPServer(
    name="calendar",
    instructions="Use this tool only to read events from the user's primary Google Calendar.",
)


@SERVER.tool(
    description=(
        "Read events from the primary Google Calendar, oldest first. period "
        "uses Asia/Bangkok dates; a week runs Monday to Sunday."
    )
)
async def read_events(
    period: Literal["today", "tomorrow", "this_week", "next_week"],
) -> dict:
    return await asyncio.to_thread(CALENDAR.read_events, period=period)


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
        server_task.cancel()

        with contextlib.suppress(asyncio.CancelledError):
            await server_task
    else:
        shutdown_task.cancel()
        await server_task


if __name__ == "__main__":
    asyncio.run(main())
