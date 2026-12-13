"""Central routing test: which skill Chat picks; nothing is run (no worker, no action).
6 s pause between requests, as if the answer were spoken. Results to tests/routing_<tag>.txt.
Usage (from the project folder, venv active): python tests/routing_suite.py <tag>
On Windows (litert-runtime, same prompts) it scored direct 28/28, vague 17/20."""
import asyncio, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAG = sys.argv[1] if len(sys.argv) > 1 else "run"
OUT = (HERE / f"routing_{TAG}.txt").open("w", encoding="utf-8")
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
from core.ai_controller import AIController

CASES = [  # (said, expected skill; "" = conversation)
    # direct commands: must keep working
    ("เพิ่มเสียงหน่อย", "volume_up"), ("ไม่ค่อยได้ยินเลย", "volume_up"),
    ("ลดเสียงลงหน่อย", "volume_down"), ("เสียงดังเกินไป", "volume_down"),
    ("ปิดเสียง", "mute"), ("ขอเงียบๆ", "mute"),
    ("ปิดจอ", "screen_off"), ("ดับจอไปก่อน", "screen_off"),
    ("เปิดจอ", "screen_on"), ("เปิดหน้าจอขึ้นมา", "screen_on"),
    ("เพิ่มแสงจอ", "brightness_up"), ("จอมืดมองไม่เห็น", "brightness_up"),
    ("ลดแสงจอ", "brightness_down"), ("จอแสบตา", "brightness_down"),
    ("แคปหน้าจอ", "screenshot"), ("ถ่ายภาพหน้าจอเก็บไว้", "screenshot"),
    ("เปิดเวิร์ด", "app_control"), ("ปิดเครื่องคิดเลข", "app_control"),
    ("เปิดยูทูบ", "browser"), ("เข้าเฟซบุ๊ก", "browser"),
    ("เปิดเพลงบอดี้สแลม", "play_video"), ("อยากดูการ์ตูน", "play_video"),
    ("พรุ่งนี้ฝนตกไหม", "check_weather"), ("วันนี้ร้อนไหม", "check_weather"),
    ("มีเมลใหม่ไหม", "check_email"), ("วันนี้มีนัดอะไรบ้าง", "check_schedule"),
    ("สามคูณสี่เท่าไร", "calculator"), ("(12+8)/4", "calculator"),
    # vague, complaints, look-alikes: must be conversation
    ("เครื่องช้าจัง", ""), ("ปิดไฟ", ""), ("เลิกใช้แล้ว", ""), ("ปิดแอร์", ""),
    ("คอมค้าง", ""), ("พักเครื่องหน่อย", ""), ("เปิดไฟห้องนอน", ""), ("ร้อนจังเลย", ""),
    ("เหนื่อยจัง", ""), ("ไปนอนแล้ว ฝันดี", ""), ("ขอบคุณครับ", ""), ("สวัสดีครับ", ""),
    ("วันนี้วันอะไร", ""), ("แมวภาษาอังกฤษว่าอะไร", ""), ("How much does this cost แปลว่าอะไร", ""),
    ("เล่านิทานให้ฟังหน่อย", ""), ("เสียงนกร้องเพราะจัง", ""), ("จอโทรศัพท์แตก", ""),
    ("เพลงนี้ชื่ออะไร", ""), ("ทำไมฟ้าเป็นสีฟ้า", ""),
]


def say(text):
    print(text, flush=True)
    OUT.write(text + "\n")
    OUT.flush()


async def main():
    t0 = time.perf_counter()
    c = AIController()
    await c.start()
    say(f"system ready in {time.perf_counter() - t0:.0f}s")
    good_direct = good_vague = 0
    times = []
    direct = sum(1 for _, w in CASES if w)
    for said, want in CASES:
        t = time.perf_counter()
        chat = await c.generate_chat(said)
        got = chat["task"]["skill_id"] if chat["task"] else ""
        if chat["task"]:
            c._turn = None  # nothing is run in this test
            c.local_ai.remember(said, got, [], "")
        ok = got == want
        if ok:
            good_direct += bool(want)
            good_vague += not want
        times.append(time.perf_counter() - t)
        say(f"{'OK ' if ok else 'NO '} {said:30} -> {got or '(chat)':15} want {want or '(chat)':15} {time.perf_counter() - t:4.1f}s")
        await asyncio.sleep(6)
    say(f"\ndirect {good_direct}/{direct} | vague {good_vague}/{len(CASES) - direct} | total {good_direct + good_vague}/{len(CASES)} "
        f"| median {sorted(times)[len(times) // 2]:.1f}s per request")
    await c.close()


asyncio.run(main())
