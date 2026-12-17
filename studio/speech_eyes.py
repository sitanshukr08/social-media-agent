"""Conservative, opt-in eye cues for frontal, open-eyed motion donors."""

import wave

import numpy as np


EYES = (
    (33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7),
    (362, 398, 384, 385, 386, 387, 388, 466, 263, 249, 390, 373, 374, 380, 381, 382),
)


def timeline(wav):
    """Find longer breaks within speech. Preserve the original gaze throughout."""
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
    # Respect sustained eye contact. Ignore short breaths and trailing padding.
    # Keep the gaze field for older jobs and readers of the timeline schema.
    gaps = [
        (min(60, b - a), a)
        for (_, a), (b, _) in zip(phrases, phrases[1:])
        if b - a >= 28
    ]
    for _, a in sorted(gaps, key=lambda g: -g[0]):
        center = (a + 11) / 100
        if center >= 1.5 and all(
            abs(time - center) >= 4.5 for time in events["blinks"]
        ):
            events["blinks"].append(center)
    events["blinks"].sort()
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
    """Advance the upper lid over the eye without dragging the crease or iris."""
    import cv2

    close = max(
        (
            smooth(1 - abs(time - t) / (0.095 if time < t else 0.155))
            for t in events["blinks"]
        ),
        default=0,
    )
    if close < 0.025:
        return
    for ids in EYES:
        path = points[list(ids)]
        w = path[8, 0] - path[0, 0]
        # Each lid follows the canthi (eye corners), not a stretched lash contour.
        start = np.floor(path.min(0) - w * np.array([0.15, 0.33])).astype(int)
        x0, y0 = start
        x1, y1 = np.ceil(path.max(0) + w * np.array([0.15, 0.14])).astype(int)
        roi = frame[y0:y1, x0:x1]
        y, x = np.indices(roi.shape[:2], dtype=np.float32)
        path = path - start
        top = np.interp(x, *path[:9].T)
        bot = np.interp(x, *path[[0, 15, 14, 13, 12, 11, 10, 9, 8]].T)
        u = (x - path[0, 0]) / w
        chord = path[0, 1] + u * (path[8, 1] - path[0, 1])
        seal = chord + w * 0.087 * 4 * u * (1 - u)
        feather = smooth((0.635 - abs(u - 0.5)) / 0.15)
        lid = top + close * (seal - top)
        lower = bot + close * (seal - bot)
        d = (y - lid) / w

        def sample(field):
            return cv2.remap(
                roi,
                x,
                field.astype("f"),
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT_101,
            ).astype(float)

        beneath = sample(
            y
            + (bot - lower)
            * smooth((bot + 0.14 * w - y) / (0.14 * w + np.maximum(0, bot - lower)))
        )
        # Low-frequency upper-lid tone and bounded local texture stay separate.
        skin = sample(top - w * 0.184 + 0.20 * (y - lid))
        tone = cv2.GaussianBlur(skin, (0, 0), w * 0.071)
        skin = 0.12 * skin + 0.88 * tone
        # Keep reflected grain faint so the brow cannot print through the lid.
        detail = sample(y - 0.28 * w)
        detail = np.flip(detail, axis=1)
        high = detail - cv2.GaussianBlur(detail, (0, 0), 0.016 * w)
        skin += np.clip(high, -4, 4) * 0.57
        ridge = np.exp(-(((d + 0.018) / 0.056) ** 2))
        crease = np.exp(-(((y - top + 0.126 * w) / (0.050 * w)) ** 2))
        skin *= (
            0.986
            - 0.105 * ridge
            - 0.074 * crease
            + 0.052 * np.exp(-(((d + 0.13) / 0.093) ** 2))
        )[..., None]
        # The upper lashes turn down, leaving the crease above them in place.
        lash = sample(top - 0.033 * w - np.maximum(0, y - lid) * 1.16)
        weight = np.exp(-(((d - 0.015) / 0.045) ** 2))
        shade = np.minimum(skin, lash)
        blade = skin + (shade - skin) * weight[..., None]
        edge = smooth((0.025 + 0.08 * close - d) / (0.04))
        cover = smooth((y - top + 0.31 * w) / (0.163 * w))
        rise = smooth((y - lower + 0.023 * w) / (0.046 * w))
        iris = roi + (beneath - roi) * rise[..., None]
        edge = np.maximum(
            smooth((0.011 - d) / 0.016),
            edge * smooth(close) * smooth((0.11 - d) / 0.055),
        )
        blade = np.where((d > 0)[..., None], np.minimum(iris, blade), blade)
        blended = iris + (blade - iris) * (cover * edge)[..., None]
        border = np.minimum(
            np.minimum(x, x.shape[1] - 1 - x), np.minimum(y, y.shape[0] - 1 - y)
        )
        mask = feather * smooth(close / 0.36) * smooth(border / (0.052 * w))
        roi[:] = (
            np.clip(roi + (blended - roi) * mask[..., None], 0, 255)
            .round()
            .astype("uint8")
        )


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
