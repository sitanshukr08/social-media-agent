"""Locally bounded contrast for the native lip region, before vertical scaling."""

import numpy as np


def definition(frame, points):
    import cv2

    if points is None:
        return False
    corners = points[[61, 291], :2]
    if not np.isfinite(corners).all():
        return False
    dx, dy = corners[1] - corners[0]
    if dx < 80 or abs(dy) > 0.18 * dx:
        return False
    x, y = corners.mean(0)
    x0, x1 = int(x - 0.61 * dx), int(x + 0.61 * dx)
    y0, y1 = int(y - 0.33 * dx), int(y + 0.43 * dx)
    if x0 < 0 or y0 < 0 or x1 > frame.shape[1] or y1 > frame.shape[0]:
        return False
    patch = frame[y0:y1, x0:x1]
    yy, xx = np.indices(patch.shape[:2], np.float32)
    u = (xx + x0 - x) / dx
    v = (yy + y0 - y - dy * u) / dx
    radius = np.hypot(u / 0.54, (v - 0.045) / 0.265)
    alpha = np.clip((1 - radius) / 0.34, 0, 1)
    # Use the same gain across color channels, with zero changes in flat areas.
    lum = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
    residual = lum - cv2.GaussianBlur(
        lum, (0, 0), float(np.clip(0.011 * dx, 1.25, 2.0))
    )
    strength = np.clip((abs(residual) - 0.6) / 2.4, 0, 1)
    correction = np.clip(0.30 * residual, -8, 8) * strength * alpha**2 * (3 - 2 * alpha)
    # Stay inside each channel's existing 3x3 range, including around contact.
    kernel = np.ones((3, 3), dtype=np.uint8)
    target = np.clip(
        np.rint(patch.astype(np.float32) + correction[..., None]),
        cv2.erode(patch, kernel),
        cv2.dilate(patch, kernel),
    ).astype(np.uint8)
    if np.array_equal(target, patch):
        return False
    patch[:] = target
    return True
