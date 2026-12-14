"""Independently check an uncertain audio transcript with local VAD and Whisper small."""
import argparse
from pathlib import Path
import hashlib
import json
import os

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from faster_whisper.vad import get_speech_timestamps


def inspect(path, out):
    candidate=json.loads(path.read_bytes())
    source=Path(candidate["source"]["audio_path"])
    with source.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    assert digest==candidate["source"]["sha256"]
    pcm=decode_audio(str(source),sampling_rate=16000)
    duration=len(pcm)/16000
    assert abs(duration-candidate["duration"])<.25
    vad=get_speech_timestamps(pcm,sampling_rate=16000)
    cache=Path("C:/works/BiliNote/backend/models/whisper/models--Systran--faster-whisper-small")
    revision=(cache/"refs/main").read_text().strip()
    model=WhisperModel(str(cache/"snapshots"/revision),device="cpu",compute_type="int8",cpu_threads=2,local_files_only=True)
    result,_=model.transcribe(pcm,language="zh",beam_size=1,temperature=0.,condition_on_previous_text=False)
    segments=[dict(start=s.start,end=s.end,text=s.text,avg_logprob=s.avg_logprob,no_speech_prob=s.no_speech_prob)
              for s in result if s.text.strip()]
    report=dict(bvid=candidate["bvid"],page=candidate.get("page",1),source_audio_sha256=digest,duration_seconds=duration,
                peak=float(np.max(np.abs(pcm))),rms=float(np.sqrt(np.mean(pcm*pcm))),
                silero_vad=[dict(start=s["start"]/16000,end=s["end"]/16000) for s in vad],
                local_asr_engine=candidate["engine"],local_asr_segments=candidate["segments"],
                whisper_small_revision=revision,faster_whisper_small=segments)
    if not vad and not candidate["segments"] and (not segments or all(s["avg_logprob"] < -.8 or s["no_speech_prob"]>.5 for s in segments)):
        report.update(reliable_utterance_status="no_reliable_words",decision="全轨独立转写与语音检测未共同确认可辨识的发言。")
    else:
        report["reliable_utterance_status"]="needs_source_review"
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_name(out.name+f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    os.replace(tmp,out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("candidate",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    inspect(args.candidate,args.output)
