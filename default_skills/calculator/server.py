import asyncio
import contextlib
import sys

from mcp.server.mcpserver import MCPServer

from calc import CalcError, calculate as work_out
from config import MCP_HOST, MCP_PORT

SERVER = MCPServer(
    name="calculator",
    instructions="Use this tool to work out arithmetic.",
)


@SERVER.tool(description=(
    "Work out an arithmetic expression. expression uses digits, + - * / **, sqrt() and brackets only, "
    "for example 3*2/(5-4) or (120+80)*0.07 or 2**10 or sqrt(144)."
))
async def calculate(expression: str) -> dict:
    try:
        return {"response": f"{work_out(expression)} ครับ"}
    except CalcError as error:
        return {"response": str(error), "failed": True}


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
