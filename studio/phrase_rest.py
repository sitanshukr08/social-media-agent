"""Relax a sustained opening in verified interior silence. No borrowed pixels."""

import numpy as np


def pauses(samples, rate):
    """Use peak magnitude across channels so anti-phase speech stays protected."""
    active = np.flatnonzero(np.max(np.abs(samples), axis=1) > 0.001)
    result = []
    for i in np.flatnonzero(np.diff(active) >= 0.32 * rate):
        left, right = int(active[i]) + 1, int(active[i + 1])
        # Require substantial adjacent speech, avoiding isolated clicks or room tone.
        flank = round(rate * 0.35)
        if all(
            np.count_nonzero(np.max(np.abs(s), axis=1) > 0.008) > 0.03 * rate
            for s in (
                samples[max(0, left - flank) : left],
                samples[right : right + flank],
            )
        ):
            result.append((left / rate, right / rate))
    return result


def weight(frame, fps, interval):
    # Keep full frames out of either speech boundary and anticipate the next sound.
    t, end = frame / fps, (frame + 1) / fps
    a, b = interval
    x = np.clip(min((t - a - 0.012) / 0.125, (b - end - 0.04) / 0.125), 0, 1)
    return float(x * x * (3 - 2 * x))


def track(path, fps, intervals, donor):
    """Skip the entire pause on ambiguous or unstable tracking."""
    if not intervals:
        return {}
    import cv2
    import mediapipe as mp

    schedule = {}
    cap = cv2.VideoCapture(str(path))
    index = -1
    try:
        with mp.solutions.face_mesh.FaceMesh(
            max_num_faces=2, refine_landmarks=True, static_image_mode=True
        ) as tracker:
            for interval in intervals:
                group = {}
                previous = None
                for i in range(
                    int(interval[0] * fps), min(len(donor), int(interval[1] * fps))
                ):
                    amount = weight(i, fps, interval)
                    if not amount:
                        continue
                    while index < i:
                        if not cap.grab():
                            return schedule
                        index += 1
                    ok, image = cap.retrieve()
                    if not ok or donor[i] is None:
                        break
                    faces = tracker.process(
                        cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                    ).multi_face_landmarks
                    if not faces or len(faces) != 1:
                        break
                    h, w = image.shape[:2]
                    points = np.array([(p.x * w, p.y * h) for p in faces[0].landmark])
                    center = points[[61, 291]].mean(axis=0)
                    width = np.linalg.norm(points[291] - points[61])
                    if (
                        not np.isfinite(points).all()
                        or width < 72
                        or np.linalg.norm(center - donor[i][[61, 291]].mean(axis=0))
                        > 0.18 * width
                        or (
                            previous is not None
                            and np.linalg.norm(center - previous) > 0.09 * width
                        )
                    ):
                        break
                    previous = center
                    group[i] = points, amount
                else:
                    schedule.update(group)
    finally:
        cap.release()
    return schedule


def relax(frame, points, amount):
    """Apply a smooth vertical compression around the tracked inner lip aperture."""
    import cv2

    if amount <= 0 or points is None:
        return False
    left, right, upper, lower = points[[61, 291, 13, 14]]
    axis = right - left
    width = np.linalg.norm(axis)
    if (
        not np.isfinite([left, right, upper, lower]).all()
        or width < 72
        or axis[0] < 0.97 * width
    ):
        return False
    axis = axis / width
    normal = np.array([-axis[1], axis[0]])
    gap = np.dot(lower - upper, normal) / width
    center = (upper + lower) * 0.5
    if (
        not 0.055 < gap < 0.32
        or np.linalg.norm(center - (left + right) * 0.5) > 0.15 * width
        or (center < 0.62 * width).any()
        or (center + 0.62 * width >= frame.shape[1::-1]).any()
    ):
        return False
    x0, y0 = np.floor(center - 0.62 * width).astype(int)
    x1, y1 = np.ceil(center + 0.62 * width).astype(int)
    roi = frame[y0:y1, x0:x1]
    y, x = np.indices(roi.shape[:2], dtype=np.float32)
    dx, dy = (x + x0 - center[0]) / width, (y + y0 - center[1]) / width
    u, v = dx * axis[0] + dy * axis[1], dx * normal[0] + dy * normal[1]
    arch = np.maximum(0, 1 - (u / 0.50) ** 2)
    fade = np.clip((0.38 - abs(v)) / 0.22, 0, 1)
    amplitude = min(0.088, (gap - 0.022) * 0.50) * amount
    # Let the lips cover the teeth rather than scaling the visible tooth row.
    travel = amplitude * arch * arch
    edge = 0.5 * gap * arch - travel
    coverage = np.clip((np.abs(v) - edge + 0.009) / 0.018, 0, 1)
    offset = (
        travel * width * fade * fade * (3 - 2 * fade) * np.sign(v) * coverage
    ).astype("f")
    roi[:] = cv2.remap(
        roi,
        x + offset * np.float32(normal[0]),
        y + offset * np.float32(normal[1]),
        cv2.INTER_LINEAR,
    )
    # As the lips occlude the light, avoid a bright narrow slit at near-contact.
    tight = np.clip((0.040 - edge) / 0.030, 0, 1) * np.clip(travel / 0.038, 0, 1)
    shadow = tight * np.clip((edge + 0.020 - np.abs(v)) / 0.019, 0, 1)
    b, g, r = cv2.split(roi.astype(np.float32))
    tooth = np.clip((g - 92) / 60, 0, 1) * np.clip((58 - r + g) / 25, 0, 1)
    roi[:] = np.rint(roi * (1 - 0.45 * shadow * tooth)[..., None]).astype(np.uint8)
    return True
