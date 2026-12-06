import asyncio

import sounddevice as sd

from speech.tts.tts import TTSService


class AudioQueue:
    def __init__(self, tts: TTSService | None = None) -> None:
        self.tts = tts or TTSService()
        # Each text with the future set once its speech has been made. A ready-made
        # error message is queued as ("error", key) in place of the text.
        self._queue: asyncio.Queue[tuple[str | tuple[str, str], asyncio.Future] | None] = asyncio.Queue()
        self._consumer: asyncio.Task | None = None

    async def start(self) -> None:
        if self._consumer is not None:
            return

        await self.tts.start()
        self._consumer = asyncio.create_task(
            self._consume(),
            name="tts-audio-queue",
        )

    def enqueue(self, text: str) -> asyncio.Future:
        """Done once the text's speech has been made, while it may still be
        playing; cancelled if the queue is cancelled first."""
        if self._consumer is None:
            raise RuntimeError("Audio Queue ยังไม่ได้เริ่มทำงาน")

        synthesized = asyncio.get_running_loop().create_future()
        if isinstance(text, str) and text.strip():
            self._queue.put_nowait((text.strip(), synthesized))
        else:
            synthesized.set_result(None)
        return synthesized

    def enqueue_error(self, key: str) -> asyncio.Future:
        """Queues a ready-made error message (speech/tts/error_sounds.py)."""
        if self._consumer is None:
            raise RuntimeError("Audio Queue ยังไม่ได้เริ่มทำงาน")
        played = asyncio.get_running_loop().create_future()
        self._queue.put_nowait((("error", key), played))
        return played

    async def wait_until_idle(self) -> None:
        await self._queue.join()

    @staticmethod
    def stop_playback() -> None:
        sd.stop()

    async def cancel(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            else:
                if item is not None:
                    item[1].cancel()
                self._queue.task_done()

        await asyncio.to_thread(self.stop_playback)
        if self._consumer is not None:
            self._consumer.cancel()
            try:
                await self._consumer
            except asyncio.CancelledError:
                pass
            self._consumer = asyncio.create_task(
                self._consume(),
                name="tts-audio-queue",
            )

    async def close(self) -> None:
        if self._consumer is not None:
            await self._queue.join()
            self._queue.put_nowait(None)
            await self._consumer
            self._consumer = None

        await self.tts.close()

    async def _consume(self) -> None:
        while True:
            item = await self._queue.get()

            try:
                if item is None:
                    return

                text, synthesized = item
                try:
                    if isinstance(text, tuple):
                        await self.tts.play_error(text[1])
                    else:
                        await self.tts.speak(text, synthesized)
                except Exception as error:
                    # One item that cannot be spoken must not stop the queue: everything
                    # after it would wait forever.
                    print(f"TTS ERROR: {error}")
                finally:
                    # Stopped part way, for example by cancel().
                    if not synthesized.done():
                        synthesized.cancel()
            finally:
                self._queue.task_done()
