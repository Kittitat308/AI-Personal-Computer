from pathlib import Path

import numpy as np
import onnxruntime


MODEL_PATH = Path(__file__).with_name("silero_vad.onnx")
CONTEXT_SIZE = 64  # Silero keeps the last 64 samples of the previous chunk at 16 kHz.


class SileroVad:
    """Silero VAD v6 on onnxruntime, so the app does not need torch."""

    def __init__(self, sample_rate: int = 16_000):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(MODEL_PATH),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._sample_rate = np.array(sample_rate, dtype=np.int64)
        self.reset_states()

    def reset_states(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SIZE), dtype=np.float32)

    def __call__(self, chunk: np.ndarray) -> float:
        audio = np.concatenate([self._context, chunk.reshape(1, -1).astype(np.float32)], axis=1)
        probability, self._state = self._session.run(
            None,
            {"input": audio, "state": self._state, "sr": self._sample_rate},
        )
        self._context = audio[:, -CONTEXT_SIZE:]
        return float(probability[0, 0])
