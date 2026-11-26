import asyncio
import contextlib
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer

from config import MCP_HOST, MCP_PORT, PROJECT_ROOT, TOKEN_PATH
from reader import GmailReader


READER = GmailReader(
    project_root=PROJECT_ROOT,
    token_path=TOKEN_PATH,
)
SERVER = MCPServer(
    name="gmail",
    instructions=(
        "Use this read-only tool to retrieve messages from the user's Gmail "
        "Inbox. Never modify or send email."
    ),
)


@SERVER.tool(
    description=(
        "Read Inbox messages, newest first, through the read-only Gmail API. "
        "period: latest is the newest message; today, yesterday and this_week "
        "use Asia/Bangkok dates. read_content: true includes the message text, "
        "false gives only sender, subject and date. unread_only: true returns "
        "only unread messages."
    )
)
async def read_emails(
    period: Literal["latest", "today", "yesterday", "this_week"],
    read_content: bool = False,
    unread_only: bool = False,
) -> dict:
    return await asyncio.to_thread(
        READER.read_emails,
        period=period,
        read_content=read_content,
        unread_only=unread_only,
    )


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

