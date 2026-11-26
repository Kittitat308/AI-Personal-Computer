import sounddevice as sd

from speech.recorder import CHANNELS, SAMPLE_RATE as MICROPHONE_SAMPLE_RATE
from speech.tts.config import SAMPLE_RATE as SPEAKER_SAMPLE_RATE


def microphone_available() -> bool:
    """Use the first input device that can record the STT format."""
    try:
        devices = sd.query_devices()
        default_input = sd.default.device[0]
        candidates = []
        if isinstance(default_input, int) and default_input >= 0:
            candidates.append(default_input)
        candidates.extend(
            index
            for index, device in enumerate(devices)
            if index not in candidates and int(device.get("max_input_channels", 0)) > 0
        )
        for index in candidates:
            if int(devices[index].get("max_input_channels", 0)) <= 0:
                continue
            try:
                sd.check_input_settings(
                    device=index,
                    channels=CHANNELS,
                    dtype="float32",
                    samplerate=MICROPHONE_SAMPLE_RATE,
                )
            except Exception:
                continue
            sd.default.device = (index, sd.default.device[1])
            return True
        return False
    except Exception:
        return False


def speaker_available() -> bool:
    """True when the default output device can play the TTS format."""
    try:
        device = sd.query_devices(kind="output")
        if int(device.get("max_output_channels", 0)) <= 0:
            return False
        sd.check_output_settings(channels=1, dtype="float32", samplerate=SPEAKER_SAMPLE_RATE)
        return True
    except Exception:
        return False
