import asyncio
import contextlib
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer

from config import MCP_HOST, MCP_PORT
from weather_service import read_weather


SERVER = MCPServer(
    name="weather",
    instructions="Use this tool only to read the weather forecast for a place in Thailand.",
)


@SERVER.tool(
    description=(
        "Read the weather for a place in Thailand. place is the place name "
        "as the user said it; period uses Asia/Bangkok dates and this_week "
        "runs from today to Sunday."
    )
)
async def get_weather(
    period: Literal["now", "today", "tomorrow", "this_week"],
    place: str = "",
) -> dict:
    return await asyncio.to_thread(read_weather, place=place, period=period)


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
