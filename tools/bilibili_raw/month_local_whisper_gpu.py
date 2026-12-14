"""Archive independent, timestamped local Whisper medium ASR for recent videos on Intel GPU."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np
import openvino as ov
import openvino_genai as genai

from .month_local_ctc import BASE, ROOT, RATE, FFMPEG, checksum, chunks, load, now, publish_asr, save


MODEL = ROOT / ".tmp/ov-whisper-medium-int8"


def generate(pipeline, part, meta):
    started = time.monotonic()
    audio = Path(part["audio_path"])
    if checksum(audio) != part["audio_sha256"]:
        raise ValueError("Source audio digest mismatch")
    rows = []
    clamped = 0
    with tempfile.TemporaryDirectory(prefix="finml_ov_pcm_") as folder:
        pcm_path = Path(folder) / "audio.s16"
        subprocess.run([str(FFMPEG), "-v", "error", "-nostdin", "-i", str(audio), "-ac", "1",
                        "-ar", str(RATE), "-f", "s16le", str(pcm_path)], check=True)
        pcm = np.memmap(pcm_path, dtype="<i2", mode="r")
        try:
            duration = len(pcm) / RATE
            if abs(duration - part["audio_seconds"]) > 0.25:
                raise ValueError("Decoded duration mismatch")
            left = 0
            count = 0
            for _, right in chunks(pcm):
                if right != len(pcm) and (right-left)/RATE < 56:
                    continue
                samples = np.asarray(pcm[left:right], dtype=np.float32) / 32768
                decoded = pipeline.generate(samples, language="<|zh|>", task="transcribe", return_timestamps=True)
                for item in decoded.chunks:
                    if not any(char.isalnum() for char in item.text):
                        continue
                    start = max(0, item.start_ts)
                    end = (right-left) / RATE if item.end_ts < 0 else min(item.end_ts, (right-left)/RATE)
                    if end != item.end_ts:
                        clamped += 1
                    if end <= start:
                        raise ValueError(f"Whisper timestamp inversion at {left/RATE:.2f}")
                    rows.append(dict(start=round(left/RATE+start, 3), end=round(left/RATE+end, 3), text=item.text.strip()))
                left = right
                count += 1
            assert left == len(pcm)
        finally:
            del pcm
    if not rows:
        raise ValueError("No lexical output; delegate to the other local engine")
    return dict(bvid=meta["bvid"], page=part["page"], source=dict(audio_path=str(audio), sha256=part["audio_sha256"]),
                engine="openvino-genai-whisper-medium", model_repository="OpenVINO/whisper-medium-int8-ov",
                revision=dict(encoder="e74ff119334068b54a6da0b039d9f8a7a8caa5a2b0a5e940f11eb4a20b2251e1",
                              decoder="4ff8ba47640c78e30fdfd6b1c91f69ead9f67047877ee38baf83349927b429eb"),
                device=ov.Core().get_property("GPU","FULL_DEVICE_NAME"), runtime_version=genai.__version__,
                compute_type="int8 weights", language="zh", timestamps="Whisper acoustic segments within 56–75 s quiet-boundary windows",
                edge_timestamps_bounded=clamped, speech_recognition_status="words_detected",
                total_decoded_samples=round(duration*RATE), windows_processed=count, duration=duration,
                wall_seconds=round(time.monotonic()-started, 3), finished_at=now(), segments=rows)


def main():
    import msvcrt
    with (BASE / ".asr_gpu_worker.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        pipeline = genai.WhisperPipeline(str(MODEL), "GPU", CACHE_DIR=str(ROOT/".tmp/ov-asr-kernel-cache"))
        queue = list(reversed(load(BASE/"media_queue.json")))
        first = ["BV1121RzbEKL", "BV14E19zfEkW", "BV1yf1QzXEpz"]
        queue.sort(key=lambda item: first.index(item["bvid"]) if item["bvid"] in first else len(first))
        errors = {}
        done = []
        state_file = BASE/"asr_gpu_status.json"
        for item in queue:
            bv = item["bvid"]
            receipt = BASE/"media"/bv/"tracks.json"
            if not receipt.is_file():
                continue
            meta = load(receipt)
            for part in meta["parts"]:
                folder = BASE/"videos"/bv
                if len(meta["parts"]) > 1:
                    folder = folder/"parts"/f"p{part['page']:03d}"
                out = folder/"local_asr.json"
                if out.is_file() or part["audio_seconds"] < 15 or part["audio_seconds"] > 3000:
                    continue
                if bv == load(BASE/"asr_status.json").get("active"):
                    continue
                save(state_file, dict(pid=os.getpid(), observed_at=now(), active=bv, done=done, errors=errors))
                try:
                    result = generate(pipeline,part,meta)
                    if publish_asr(out, result):
                        done.append(bv)
                    print(now(),bv,result["duration"],result["wall_seconds"],flush=True)
                except Exception as e:
                    errors[bv] = str(e)
                    print(bv,repr(e),flush=True)
        save(state_file, dict(pid=os.getpid(),observed_at=now(),active=None,done=done,errors=errors))


if __name__ == "__main__":
    main()
