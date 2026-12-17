"""Conservative, opt-in eye cues for frontal, open-eyed motion donors."""

import wave

import numpy as np


EYES = (
    (33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7),
    (362, 398, 384, 385, 386, 387, 388, 466, 263, 249, 390, 373, 374, 380, 381, 382),
)


def timeline(wav):
    """Pause-led blinks and restrained gaze beats from the actual PCM, in seconds."""
    with wave.open(str(wav), "rb") as stream:
        rate = stream.getframerate()
        if stream.getsampwidth() != 2 or stream.getnchannels() not in (1, 2):
            raise ValueError("Eye timing requires mono or stereo PCM16.")
        pcm = np.frombuffer(stream.readframes(stream.getnframes()), "<i2").astype(float)
        pcm = pcm.reshape(-1, stream.getnchannels()).mean(axis=1)
    events = {"blinks": [], "gaze": []}
    if rate < 8000 or len(pcm) < rate:
        return events
    bins = np.rint(np.arange(len(pcm) * 100 // rate + 1) * rate / 100).astype(int)
    # Speech-band energy proxy. Do not let very low rumble trigger gestures.
    signal = np.diff(pcm, prepend=0)
    energy = np.diff(np.r_[0, np.cumsum(signal**2)][bins]) / np.diff(bins)
    env = np.convolve(energy, np.ones(5) / 5, mode="same")
    audible = env[env > 4]
    if len(audible) < 12:
        return events
    peak = np.percentile(audible, 95)
    active = np.flatnonzero(env > peak * 0.001)
    cuts = np.flatnonzero(np.diff(active) >= 13) + 1
    phrases = [(int(p[0]), int(p[-1])) for p in np.split(active, cuts) if len(p) >= 12]
    if not phrases:
        return events
    # Prefer longer interior breaks. A sentence end can add a final settling blink.
    gaps = [(min(50, b - a), a, b) for (_, a), (b, _) in zip(phrases, phrases[1:])]
    end = phrases[-1][1]
    if len(env) - end >= 34:
        gaps.append((12, end, len(env)))
    for _, a, b in sorted(gaps, key=lambda g: -g[0]):
        center = (a + min(11, (b - a) // 2)) / 100
        if center >= 0.7 and all(
            abs(time - center) >= 3.1 for time in events["blinks"]
        ):
            events["blinks"].append(center)
    events["blinks"].sort()
    stress = np.convolve(env, np.ones(11) / 11, mode="same")
    for a, b in phrases:
        if b - a < 60:
            continue
        i = a + 12 + int(np.argmax(stress[a + 12 : b - 20]))
        if events["gaze"] and i / 100 - events["gaze"][-1][0] < 1.8:
            continue
        if min((abs(i / 100 - time) for time in events["blinks"]), default=1) < 0.4:
            continue
        sign = 1 if len(events["gaze"]) % 2 == 0 else -1
        events["gaze"].append(
            [i / 100, sign * round(float(np.clip(stress[i] / (2 * peak), 0.48, 1)), 3)]
        )
    return events


def safe_track(points, width, height):
    """Fail closed for small, clipped, oblique, blinking or unstable tracks."""
    p = np.asarray(points)
    if (
        p.ndim != 3
        or p.shape[0] < 2
        or p.shape[1] < 478
        or p.shape[2] != 2
        or not np.isfinite(p).all()
    ):
        return False
    spans = []
    for ids, iris in zip(EYES, (468, 473)):
        e = p[:, ids]
        span = e[:, 8, 0] - e[:, 0, 0]
        if (span < 44).any() or (abs(e[:, 8, 1] - e[:, 0, 1]) > 0.16 * span).any():
            return False
        # Avoid redirecting an existing glance or editing an off-axis eye.
        center = (p[:, iris, 0] - e[:, 0, 0]) / span
        if center.min() < 0.3 or center.max() > 0.7 or np.ptp(center) > 0.10:
            return False
        spans.append(span)
        gap = (e[:, 12, 1] - e[:, 4, 1]) / span
        if gap.min() < max(0.185, 0.78 * np.median(gap)) or gap.max() > 0.5:
            return False
        if (np.linalg.norm(np.diff(e, axis=0), axis=2) > span[1:, None] * 0.075).any():
            return False
        margin = span[:, None] * 0.45
        if (e[:, :, 0] < margin).any() or (e[:, :, 0] > width - margin).any():
            return False
        if (e[:, :, 1] < margin).any() or (e[:, :, 1] > height - margin).any():
            return False
        for arc in (e[:, :9], e[:, [0, 15, 14, 13, 12, 11, 10, 9, 8]]):
            if (np.diff(arc[:, :, 0], axis=1) <= 0).any():
                return False
    return bool((abs(spans[0] - spans[1]) < np.minimum(*spans) * 0.22).all())


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def animate(frame, points, time, events):
    """Edit only local eye pixels in place, after mouth compositing."""
    import cv2

    close = max(
        (
            smooth(1 - abs(time - t) / (0.095 if time < t else 0.178))
            for t in events["blinks"]
        ),
        default=0,
    )
    gaze = sum(
        scale * smooth((time - t + 0.09) / 0.095) * smooth((t + 0.47 - time) / 0.16)
        for t, scale in events["gaze"]
    )
    if not close and not gaze:
        return
    for ids in EYES:
        path = points[list(ids)]
        w = path[8, 0] - path[0, 0]
        start = np.floor(path.min(0) - w * np.array([0.11, 0.40])).astype(int)
        x0, y0 = start
        x1, y1 = np.ceil(path.max(0) + w * np.array([0.11, 0.14])).astype(int)
        roi = frame[y0:y1, x0:x1]
        y, x = np.indices(roi.shape[:2], dtype=np.float32)
        path = path - start
        top = np.interp(x, *path[:9].T)
        bot = np.interp(x, *path[[0, 15, 14, 13, 12, 11, 10, 9, 8]].T)
        gap = np.maximum(0, bot - top)
        mask = (
            smooth((y - top) / (0.06 * w))
            * smooth((bot - y) / (0.05 * w))
            * smooth(gap / (0.14 * w))
        )
        sx = x - gaze * w * 0.021 * mask
        sy = y - abs(gaze) * w * 0.007 * mask
        iris = cv2.remap(roi, sx.astype("f"), sy.astype("f"), cv2.INTER_LINEAR)
        if not close:
            roi[:] = iris
            continue
        # Preserve the lash edge, spreading the lid displacement into the crease.
        taper = smooth(gap / (0.12 * w))
        top -= 0.029 * w * taper
        bot += 0.008 * w * taper
        travel = min(1.05, close * 1.18) * cv2.GaussianBlur(
            bot - top, (0, 1), 0.071 * w
        )
        drop, lift = travel * 0.82, travel * 0.18
        edge = top + drop
        spread = cv2.GaussianBlur(drop, (0, 1), 0.08 * w)
        broad = smooth((edge - y) / (0.07 * w))
        upper = y - (drop * (1 - broad) + spread * broad) * smooth(
            (y - top + 0.36 * w) / (0.30 * w + drop)
        )
        upper -= (
            0.43
            * close
            * np.maximum(0, edge - y)
            * smooth((y - edge + 0.16 * w) / (0.10 * w))
        )
        lower = y + lift * smooth((bot + 0.12 * w - y) / (0.12 * w + lift))
        above = cv2.remap(roi, x, upper.astype("f"), cv2.INTER_CUBIC)
        below = cv2.remap(roi, x, lower.astype("f"), cv2.INTER_CUBIC)
        bottom_mix = smooth((y - bot + lift + 0.014 * w) / (0.035 * w))[..., None]
        top_mix = smooth((edge + 0.025 * w - y) / (0.035 * w))[..., None]
        merged = iris * (1 - bottom_mix) + below * bottom_mix
        blend = merged * (1 - top_mix) + above * top_mix
        # Taper the deformation to zero before each lateral patch edge.
        feather = smooth(np.minimum(x, roi.shape[1] - 1 - x) / (0.1 * w))[..., None]
        roi[:] = np.rint(roi + (blend - roi) * feather).astype("uint8")


def prepare(decode, width, height, count):
    """Preflight the exact normalized frames before changing any eye pixels."""
    import subprocess
    import cv2
    import mediapipe as mp

    tracks = []
    with mp.solutions.face_mesh.FaceMesh(
        max_num_faces=2,
        refine_landmarks=True,
        min_detection_confidence=0.75,
        min_tracking_confidence=0.75,
    ) as mesh:
        with subprocess.Popen(decode, stdout=subprocess.PIPE) as source:
            try:
                for _ in range(count):
                    data = source.stdout.read(width * height * 3)
                    if len(data) != width * height * 3:
                        return None
                    bgr = np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)
                    faces = mesh.process(
                        cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                    ).multi_face_landmarks
                    if not faces or len(faces) != 1:
                        return None
                    tracks.append(
                        [(p.x * width, p.y * height) for p in faces[0].landmark]
                    )
            finally:
                source.stdout.close()
        if source.returncode:
            return None
    if not safe_track(tracks, width, height):
        return None
    return np.array(
        [np.mean(tracks[max(0, i - 2) : i + 3], axis=0) for i in range(count)]
    )
