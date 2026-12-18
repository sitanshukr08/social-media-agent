"""Optional CPU finishing in the installed motion backend. Never edit the inputs."""

import json
import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def analyze(x, rate):
    """Measure endpoints on the unprocessed PCM. Preserve either channel and soft tails."""
    peaks = np.max(np.abs(x), axis=1)
    last = np.flatnonzero(peaks > 16 / 32768)
    if not len(last) or peaks.max() < 0.01:
        return None, []
    stop = (int(last[-1]) + 1) / rate
    active = np.flatnonzero(peaks > max(0.001, peaks.max() * 0.002))
    gaps = np.flatnonzero(np.diff(active) >= rate * 0.18)
    ends = []
    for part in np.split(active, gaps + 1):
        if (
            len(part)
            and part[-1] - part[0] >= rate * 0.45
            and len(x) - part[-1] >= rate * 0.10
        ):
            ends.append((int(part[-1]) + 1) / rate)
    return stop, ends


def mix(x, rate, ends):
    """Attenuate a rising low band near a phrase end with linked stereo gain."""
    from scipy.signal import butter, sosfiltfilt

    if not ends:
        return x, []

    def filtered(cut, kind, order):
        return sosfiltfilt(
            butter(order, cut, fs=rate, btype=kind, output="sos"), x, axis=0
        )

    bass = filtered([40, 130], "bandpass", 4)
    low = filtered(165, "lowpass", 3)
    output = x.copy()
    edits = []
    n = round(0.15 * rate)
    for end in ends:
        # Ignore the sparse last samples of an ending before comparing two windows.
        b = round((end - 0.025) * rate)
        if b < 2 * n:
            continue

        def energy(y):
            return float(np.mean(y * y)) + 1.0e-14

        previous = energy(bass[b - 2 * n : b - n])
        after = energy(bass[b - n : b])
        rise = 10 * math.log10(after / previous)
        # Skip noise, steady vowels and strongly bass-dominated fundamentals.
        if rise < 2 or after < 1.0e-6 or after > 0.38 * energy(x[b - n : b]):
            continue
        start = b - round(0.175 * rate)
        stop = min(len(x), b + round(0.09 * rate))
        t = (np.arange(start, stop) - b) / rate
        envelope = smooth((t + 0.175) / 0.046) * smooth((0.09 - t) / 0.09)
        weight = min(0.70, 1 - 10 ** (-rise / 12))
        original = x[start:stop]
        correction = (weight * envelope[:, None]) * low[start:stop]
        # Bound broadband loudness loss and never introduce clipping.
        for _ in range(4):
            trial = original - correction
            if np.max(abs(trial)) < 0.99998 and energy(trial) >= 0.75 * energy(
                original
            ):
                output[start:stop] = trial
                edits.append(round(end, 4))
                break
            correction *= 0.5
    return output, edits


def audio_pass(source, dest):
    with wave.open(str(source), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() not in (1, 2):
            raise ValueError("Finishing expects the padded PCM16 master.")
        rate, channels = wav.getframerate(), wav.getnchannels()
        x = (
            np.frombuffer(wav.readframes(wav.getnframes()), "<i2").reshape(-1, channels)
            / 32768.0
        )
    stop, ends = analyze(x, rate)
    y, edits = mix(x, rate, ends)
    with wave.open(str(dest), "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", "NONE"))
        wav.writeframes(np.rint(y * 32768).astype("<i2").tobytes())
    return stop, edits


def mouth(points, width, height):
    """Require a neutral, visible mouth with space for an oriented feathered mask."""
    left, right, upper, lower = points[[61, 291, 13, 14]]
    span = np.linalg.norm(right - left)
    if not np.isfinite([left, right, upper, lower]).all() or span < 36:
        return None
    center = (left + right) * 0.5
    if (
        abs(right[1] - left[1]) > 0.22 * span
        or right[0] <= left[0]
        or np.linalg.norm(upper - lower) > 0.065 * span
        or np.linalg.norm((upper + lower) * 0.5 - center) > 0.15 * span
        or (center < span * 0.86).any()
        or (center + span * 0.86 >= [width, height]).any()
    ):
        return None
    return center, (right - left) / span, span


def settle(frame, original, geometry, phase, clean_contact=False):
    """Compress the aperture before blending to the matching neutral donor frame."""
    import cv2

    center, axis, span = geometry
    x0, y0 = np.floor(center - span * 0.86).astype(int)
    x1, y1 = np.ceil(center + span * 0.86).astype(int)
    roi = frame[y0:y1, x0:x1]
    donor = original[y0:y1, x0:x1]
    y, x = np.indices(roi.shape[:2], dtype=np.float32)
    dx, dy = (x + x0 - center[0]) / span, (y + y0 - center[1]) / span
    u = dx * axis[0] + dy * axis[1]
    v = dy * axis[0] - dx * axis[1]
    radius = np.hypot(u / 0.60, (v - 0.055) / 0.39)
    alpha = smooth((1.29 - radius) / 0.35) * smooth((phase - 0.18) / 0.82)
    arch = np.maximum(0, 1 - (u / 0.45) ** 2)
    vertical = v - 0.04 * arch
    curve = smooth(arch) * smooth((0.38 - abs(vertical)) / 0.30)
    delta = (
        smooth(phase * 1.65) * span * curve * (np.tanh(vertical / 0.01) * 0.092 + 0.020)
    )
    closed = cv2.remap(
        roi,
        (x - axis[1] * delta).astype("f"),
        (y + axis[0] * delta).astype("f"),
        cv2.INTER_LINEAR,
    )
    if clean_contact and .27 < phase < 1:
        # Compression can leave a horizontal highlight at the contact line.
        # A vertical opening suppresses narrow bright peaks without widening
        # the dark seam. Only process the generated layer before the blend.
        kernel = np.ones((max(3, round(span * .014) * 2 + 1), 1), np.uint8)
        low = cv2.morphologyEx(closed, cv2.MORPH_OPEN, kernel)
        mask = smooth((.032 - abs(vertical)) / .019) * smooth((.355 - abs(u)) / .115)
        closed = np.rint(closed + (low.astype(float) - closed) * mask[..., None]).astype(np.uint8)
    roi[:] = np.rint(closed + (donor.astype(float) - closed) * alpha[..., None]).astype(
        "uint8"
    )


def video_pass(visual, picture, output, stop, intervals=(), mouth_finish="standard"):
    import cv2
    import mediapipe as mp
    from dental import DentalStabilizer
    from dental_detail import DentalDetail
    from lip_detail import definition
    import phrase_rest

    cv2.setNumThreads(2)
    cap = cv2.VideoCapture(str(picture))
    w, h, fps, count = [round(cap.get(k)) for k in (3, 4, 5, 7)]
    if fps not in (24, 25, 30) or not count or max(w, h) > 1280:
        raise ValueError("Invalid motion intermediate.")
    first = math.ceil((stop + 0.025) * fps) if stop is not None else count
    if count - first < math.ceil(0.3 * fps):
        first = count
    decode = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-noautorotate",
        "-i",
        str(visual),
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"fps={fps},scale={w}:{h}",
        "-frames:v",
        str(count),
        "-threads",
        "2",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ]
    encode = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-pix_fmt",
        "bgr24",
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "fast",
        "-crf",
        "12",
        "-pix_fmt",
        "yuv420p",
        str(output),
    ]
    # Preflight all tail landmarks before changing any of the quiet frames.
    landmarks = []
    with (
        mp.solutions.face_mesh.FaceMesh(max_num_faces=2, refine_landmarks=True) as mesh,
        subprocess.Popen(decode, stdout=subprocess.PIPE) as src,
    ):
        try:
            for _ in range(count):
                buf = src.stdout.read(w * h * 3)
                if len(buf) != w * h * 3:
                    raise ValueError("Incomplete motion source during finishing.")
                image = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
                faces = mesh.process(
                    cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                ).multi_face_landmarks
                points = None
                if faces and len(faces) == 1:
                    points = np.array([(p.x * w, p.y * h) for p in faces[0].landmark])
                landmarks.append(points)
        finally:
            src.stdout.close()
        if src.wait():
            raise RuntimeError("Could not scan motion source.")
    geometry = [mouth(p, w, h) if p is not None else None for p in landmarks[first:]]
    if any(g is None for g in geometry) or any(
        np.linalg.norm(a[0] - b[0]) > 0.10 * a[2] or abs(a[2] - b[2]) > 0.10 * a[2]
        for a, b in zip(geometry, geometry[1:])
    ):
        first = count
    dental = DentalStabilizer()
    ridge = DentalDetail()
    adjusted = defined = 0
    changed = 0
    schedule = phrase_rest.track(picture, fps, intervals, landmarks)
    relaxed = []
    with (
        subprocess.Popen(decode, stdout=subprocess.PIPE) as src,
        subprocess.Popen(encode, stdin=subprocess.PIPE) as dst,
    ):
        try:
            for i, points in enumerate(landmarks):
                ok, frame = cap.read()
                buf = src.stdout.read(w * h * 3)
                if not ok or len(buf) != w * h * 3:
                    raise ValueError("Lost frame during finishing.")
                if i >= first:
                    donor = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
                    settle(
                        frame,
                        donor,
                        geometry[i - first],
                        (i - first + 1) / (0.25 * fps),
                        clean_contact=mouth_finish in ("polished", "complete"),
                    )
                elif points is None:
                    dental = DentalStabilizer()
                    ridge = DentalDetail()
                else:
                    changed += int(dental.apply(frame, points))
                    if mouth_finish in ("steady", "combined", "complete"):
                        adjusted += int(ridge.apply(frame, points))
                if (
                    i < first
                    and i in schedule
                    and phrase_rest.relax(frame, *schedule[i])
                ):
                    relaxed.append(i)
                if mouth_finish in ("detail", "combined", "polished", "complete"):
                    defined += int(definition(frame, points))
                dst.stdin.write(frame.tobytes())
        finally:
            cap.release()
            src.stdout.close()
            dst.stdin.close()
        if src.wait() or dst.wait():
            raise RuntimeError("Could not encode finished picture.")
    return {
        "rest_start": first / fps if first < count else None,
        "dental_frames": changed,
        "pause_frames": relaxed,
        "incisor_frames": adjusted,
        "detail_frames": defined,
        "fps": fps,
    }


if __name__ == "__main__":
    visual, picture, audio, work = map(Path, sys.argv[1:5])
    stop, edits = audio_pass(audio, work / "mix.wav")
    intervals = []
    if "--pause-rest" in sys.argv[5:]:
        from phrase_rest import pauses

        with wave.open(str(audio), "rb") as fp:
            pcm = np.frombuffer(fp.readframes(fp.getnframes()), "<i2")
            intervals = pauses(
                pcm.reshape(-1, fp.getnchannels()) / 32768.0, fp.getframerate()
            )
    mode = next((s[8:] for s in sys.argv[5:] if s.startswith("--mouth=")), "standard")
    report = video_pass(visual, picture, work / "finished.mp4", stop, intervals, mode)
    report.update(last_sound=stop, treated_ends=edits)
    (work / "finish.json").write_text(json.dumps(report))
