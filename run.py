import asyncio
import json
import time

from core.ai_controller import AIController
from core.config import TTS_ENABLED
from core.skill_registry import remove_skill, restore_default_skill
from speech.hardware import microphone_available, speaker_available
from speech.recorder import ManualRecorder
from speech.stt import STTService


def run_skill_command(message: str) -> None:
    command, _, skill_id = message.partition(" ")
    try:
        if command == "/restore":
            kept = restore_default_skill(skill_id.strip())
            print(f"คืน Skill {skill_id.strip()} เป็นค่าเริ่มต้นแล้ว")
        else:
            kept = remove_skill(skill_id.strip())
            print(f"ลบ Skill {skill_id.strip()} แล้ว")
        if kept is not None:
            print(f"เก็บฉบับเดิมไว้ที่ {kept}")
        print()
    except (ValueError, OSError) as error:
        print(f"ไม่สำเร็จ: {error}\n")


async def listen(recorder: ManualRecorder | None, stt: STTService | None) -> str:
    """Enter starts recording and Enter stops it; typed text is used as it is."""
    if recorder is None or stt is None:
        return (await asyncio.to_thread(input, "คุณ (พิมพ์): ")).strip()
    typed = (await asyncio.to_thread(input, "[Enter] เริ่มพูด ")).strip()
    if typed:
        return typed
    recorder.start()
    print("กำลังบันทึกเสียง...")
    try:
        await asyncio.to_thread(input, "[Enter] หยุด ")
    finally:
        audio = recorder.stop()
    if not audio.size:
        return ""
    stt.prepare_transcription()
    return (await asyncio.to_thread(stt.transcribe_audio, audio)).strip()


async def main() -> None:
    started = time.perf_counter()
    async def no_speaker() -> bool:
        return False

    has_microphone, has_speaker = await asyncio.gather(
        asyncio.to_thread(microphone_available),
        asyncio.to_thread(speaker_available) if TTS_ENABLED else no_speaker(),
    )
    if not has_microphone:
        print("ไม่พบไมโครโฟน: ใช้การพิมพ์แทนการพูด")
    if not TTS_ENABLED:
        print("ปิดเสียงพูด (TTS_ENABLED=false): แสดงคำตอบเป็นข้อความเท่านั้น")
    elif not has_speaker:
        print("ไม่พบลำโพงหรือหูฟัง: ปิดเสียงพูด แสดงคำตอบเป็นข้อความเท่านั้น")
    if has_speaker:
        # Imported only when speech is on, so the voice model is never loaded otherwise.
        from speech.tts import AudioQueue
    controller = AIController()
    # Speech parts start only when their device works, so a missing or broken
    # microphone or speaker never stops the system.
    stt = STTService() if has_microphone else None
    recorder = ManualRecorder() if has_microphone else None
    audio_queue = AudioQueue() if has_speaker else None
    try:
        await asyncio.gather(
            controller.start(),
            *([asyncio.to_thread(stt.start)] if stt else []),
            *([audio_queue.start()] if audio_queue else []),
        )
        print(f"\nLocal AI: {controller.model_file}")
        if controller.translator:
            print(f"แปลภาษา: {controller.translator.model_file}")
        print(f"พร้อมใช้งาน: {time.perf_counter() - started:.2f} วินาที")
        if has_microphone:
            print("กด Enter เพื่อเริ่มพูด และกด Enter อีกครั้งเพื่อหยุด (หรือพิมพ์ข้อความแทนการพูด)")
        print("พูดหรือพิมพ์ 'ปิดระบบ' หรือพิมพ์ 'c' แล้วกด Enter เพื่อปิดระบบทั้งหมด")
        print("พิมพ์ '/restore <ชื่อ skill>' เพื่อคืน skill เป็นค่าเริ่มต้น")
        print("พิมพ์ '/remove <ชื่อ skill>' เพื่อลบ skill (เก็บสำเนาไว้ใน removed_skills/)\n")

        while True:
            try:
                message = await listen(recorder, stt)
            except (EOFError, KeyboardInterrupt):
                break
            except Exception as error:
                print(f"\nSTT ERROR: {error}\n")
                continue
            if message.casefold() == "c":
                break
            if not message:
                print("ไม่ได้ยินข้อความ กรุณาลองใหม่ครับ\n")
                continue
            print(f"\nคุณ: {message}")
            if STTService.is_shutdown_command(message):
                break
            if message.startswith(("/restore ", "/remove ")):
                run_skill_command(message)
                continue

            turn_started = time.perf_counter()
            try:
                chat_result = await controller.generate_chat(message)
                translation = chat_result.pop("translation")
                translate_seconds = 0.0
                if translation:
                    translate_seconds = translation["seconds"]
                    print(f"แปล: {translation['text'] or '(แปลไม่ได้ ใช้ภาษาไทยแทน)'}")
                    print(f"แปล เวลา: {translate_seconds:.2f} วินาที\n", flush=True)
                print("CHAT:")
                print(json.dumps(chat_result, ensure_ascii=False, indent=2), flush=True)
                print(
                    f"CHAT เวลา: {time.perf_counter() - turn_started - translate_seconds:.2f} วินาที\n",
                    flush=True,
                )
                # When a skill runs, only its answer is spoken, so speech never
                # competes with the worker for the CPU.
                if audio_queue and chat_result["task"] is None:
                    audio_queue.enqueue(chat_result["respond"])
                if chat_result["task"] is not None:
                    worker_started = time.perf_counter()
                    worker_result = await controller.execute_worker(chat_result["task"])
                    print("WORKER:")
                    print(json.dumps(worker_result, ensure_ascii=False, indent=2), flush=True)
                    print(
                        f"WORKER เวลา: {time.perf_counter() - worker_started:.2f} วินาที\n",
                        flush=True,
                    )
                    if audio_queue:
                        audio_queue.enqueue(worker_result["response"])
            except Exception as error:
                print(f"เกิดข้อผิดพลาด: {error}\n")
            finally:
                if audio_queue:
                    await audio_queue.wait_until_idle()
            print(f"TOTAL: {time.perf_counter() - turn_started:.2f} วินาที\n")
    finally:
        if recorder:
            recorder.close()
        if stt:
            await asyncio.to_thread(stt.close)
        try:
            if audio_queue:
                await audio_queue.close()
        finally:
            await controller.close()
        print("ปิดระบบแล้ว")


if __name__ == "__main__":
    asyncio.run(main())
