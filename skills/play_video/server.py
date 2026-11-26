import asyncio
import contextlib
import sys
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from config import MCP_HOST, MCP_PORT, YOUTUBE_API_KEY
from player import VideoPlayer
from youtube import YouTubeService


YOUTUBE = YouTubeService(YOUTUBE_API_KEY)
PLAYER = VideoPlayer()
SERVER = MCPServer(
    name="youtube",
    instructions="Use this tool to find and play a YouTube video.",
)


@SERVER.tool(
    description=(
        "Search YouTube for the query and play the most relevant video in a "
        "browser window."
    )
)
async def play_youtube(query: Annotated[str, Field(min_length=1)]) -> dict:
    video = await asyncio.to_thread(YOUTUBE.find_video, query)
    await PLAYER.play(video["url"])
    # Spoken as the final answer, so the worker needs no further step.
    return {
        "title": video["title"],
        "channel": video["channel"],
        "response": "เปิดวิดีโอบน YouTube ให้แล้วครับ",
    }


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
        await PLAYER.close()
        server_task.cancel()

        with contextlib.suppress(asyncio.CancelledError):
            await server_task
    else:
        shutdown_task.cancel()
        await server_task


if __name__ == "__main__":
    asyncio.run(main())
