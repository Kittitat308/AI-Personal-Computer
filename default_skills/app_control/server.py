import asyncio
import contextlib
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer

from apps import ALLOWED, close, find_installed, launch
from config import MCP_HOST, MCP_PORT

# Looked up once when the server starts; the tool's description (part of the worker's cached
# prompt) lists them. When a later lookup differs, the server stops after answering, so the
# system starts it again with a new list and rebuilds the worker's prompt.
INSTALLED = find_installed()
MISSING = [name for name in ALLOWED if name not in INSTALLED]
DESCRIPTION = "\n".join(
    ["Open a program on this computer. name is one of these programs:"]
    + [f"- {name}: {ALLOWED[name]['about']}" for name in INSTALLED]
    + ([f"Allowed but not installed: {', '.join(MISSING)}"] if MISSING else [])
    + ["Other: any program not in this list."]
)

SERVER = MCPServer(
    name="app_control",
    instructions="Use these tools only to open or close one of the allowed programs on this computer.",
)


def _restart_soon() -> None:
    # After the answer has gone out.
    asyncio.get_running_loop().call_later(0.5, os._exit, 0)


@SERVER.tool(description=DESCRIPTION)
async def open_app(name: Literal["Word", "Excel", "PowerPoint", "Notepad", "Calculator", "Other"]) -> dict:
    if name not in ALLOWED:
        return {"response": "เปิดได้เฉพาะ Word Excel PowerPoint Notepad และเครื่องคิดเลขครับ", "failed": True}
    try:
        # Checked again now: a program may have been removed, moved or installed since the start.
        installed = await asyncio.to_thread(find_installed)
        if set(installed) != set(INSTALLED):
            _restart_soon()
        if name not in installed:
            return {"response": f"เครื่องนี้ไม่ได้ติดตั้ง {name} ครับ", "failed": True}
        await asyncio.to_thread(launch, name, installed[name])
    except Exception:
        return {"response": f"เปิด {name} ไม่สำเร็จครับ", "failed": True}
    return {"response": f"เปิด {name} แล้วครับ"}


@SERVER.tool(
    description=(
        "Close a program on this computer, like pressing its X: every window of it is asked to "
        "close. name is one of the programs listed for open_app, or Other for any other program."
    )
)
async def close_app(name: Literal["Word", "Excel", "PowerPoint", "Notepad", "Calculator", "Other"]) -> dict:
    if name not in ALLOWED:
        return {"response": "ปิดได้เฉพาะ Word Excel PowerPoint Notepad และเครื่องคิดเลขครับ", "failed": True}
    try:
        result = await asyncio.to_thread(close, name)
    except Exception:
        return {"response": f"ปิด {name} ไม่สำเร็จครับ", "failed": True}
    if result == "not_running":
        return {"response": f"{name} ไม่ได้เปิดอยู่ครับ", "failed": True}
    if result == "unsaved":
        return {"response": f"{name} มีงานที่ยังไม่บันทึก รอให้เลือกที่หน้าจอครับ", "failed": True}
    return {"response": f"ปิด {name} แล้วครับ"}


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
