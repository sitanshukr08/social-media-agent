"""Score real, stock and converted recordings with independent CPU models."""
import argparse
import hashlib
import json
import re
import statistics as st
from pathlib import Path

import numpy as np
import torch
from faster_whisper import WhisperModel
from resemblyzer import VoiceEncoder, preprocess_wav
from run import enrollment, pitch_track, read, SPEAKERS


def errors(reference, transcript):
    tokenize = lambda s: re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", s.lower().replace("’", "'"))
    a, b = tokenize(reference), tokenize(transcript)
    prev = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        row = [i]
        for j, other in enumerate(b, 1):
            row.append(min(row[-1]+1, prev[j]+1, prev[j-1]+(word != other)))
        prev = row
    return prev[-1], len(a)


def score(data, split, checkpoint, asr_dir):
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest() == "39373b86598fa3da9fcddee6142382efe09777e8d37dc9c0561f41f0070f134e"
    torch.set_num_threads(2)
    encoder = VoiceEncoder("cpu", weights_fpath=checkpoint)
    asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8", cpu_threads=3, local_files_only=True)
    def embed(y, rate):
        return encoder.embed_utterance(preprocess_wav(y, rate))
    gallery = {s: embed(enrollment(data, s, range(68,72)), 16000) for s in SPEAKERS}
    cache, rows = {}, []
    for trial in json.loads((data/split/"timing.json").read_text()):
        s, v, uid = trial["speaker"], trial["variant"], trial["uid"]
        text = json.loads((data/s/"lines.json").read_text())[uid]
        inputs = [("real", data/s/(uid+".wav")), ("clone", data/split/v/s/(uid+".wav"))]
        if trial["carrier"] is not None:
            inputs.append(("carrier", data/split/"carrier"/trial["carrier"]/(uid+".wav")))
        for kind, path in inputs:
            if path not in cache:
                y, rate = read(path)
                emb = embed(y, rate)
                sims = {sp: float(ref @ emb) for sp,ref in gallery.items()}
                transcript = " ".join(seg.text.strip() for seg in asr.transcribe(str(path), language="en", beam_size=5, temperature=0, condition_on_previous_text=False)[0])
                track = pitch_track(y, rate)
                pitch = float(np.median(track)) if track.size else 0
                spread = float(12*np.log2(np.percentile(track, 90)/np.percentile(track, 10))) if track.size else 0
                cache[path] = (sims, transcript, *errors(text, transcript), pitch, spread, len(y)/rate)
            sims, transcript, err, words, pitch, spread, dur = cache[path]
            other = max((sp for sp in gallery if sp != s),key=sims.get)
            rows.append(dict(**trial, kind=kind, scores=sims, winner=max(sims,key=sims.get),
                             margin=sims[s]-sims[other], transcript=transcript, expected=text,
                             errors=err, words=words, f0=pitch, f0_span_semitones=spread, wav_seconds=dur))
    (data/split/"scores.json").write_text(json.dumps(rows, indent=2))
    for v in sorted(set(r["variant"] for r in rows)):
        rr=[r for r in rows if r["variant"]==v and r["kind"]=="clone"]
        print(v, sum(r["winner"]==r["speaker"] for r in rr), len(rr), sum(r["errors"] for r in rr),
              round(st.median(r["margin"] for r in rr),4), [(s,sum(r["winner"]==s for r in rr if r["speaker"]==s)) for s in SPEAKERS], flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("data",type=Path)
    p.add_argument("split",choices=["dev","test","replicate"])
    p.add_argument("checkpoint",type=Path)
    p.add_argument("asr",type=Path)
    a=p.parse_args()
    score(a.data,a.split,a.checkpoint,a.asr)
