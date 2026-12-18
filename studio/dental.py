"""Causal corrections inside visible teeth. No previous image is composited."""

import numpy as np


class DentalStabilizer:
    """One instance per shot. Pass a composited BGR frame and full donor landmarks."""

    def __init__(self):
        self._last = None

    def apply(self, frame, points):
        import cv2

        previous, self._last = self._last, None
        corners = np.asarray(points)[[61, 291], :2]
        dx, dy = corners[1] - corners[0]
        if not np.isfinite(corners).all() or dx < 80 or abs(dy) > .18 * dx:
            return False
        x, y = corners.mean(axis=0)
        h, w = frame.shape[:2]
        left, right = int(x - .36 * dx), int(x + .36 * dx)
        top, bottom = int(y - .15 * dx), int(y + .13 * dx)
        if left < 0 or top < 0 or right > w or bottom > h:
            return False
        patch = frame[top:bottom, left:right]
        yy, xx = np.indices(patch.shape[:2], dtype=np.float32)
        u = (xx + left - x) / dx
        v = (yy + top - y - dy * u) / dx
        blue, green, red = cv2.split(patch.astype(np.float32))
        # Reject lip pigment, skin and dark gaps. Never brighten a missing tooth.
        visible = (green > 98) & (np.abs(red - green) < 48) & (np.abs(red - blue) < 61)
        upper = visible & (np.abs(u) < .13) & (v > -.08) & (v < .055)
        if any(np.count_nonzero(upper & side) < .0015 * dx**2 for side in (u < 0, u > 0)):
            return False

        # Locate a real valley between two bright lobes in the current upper row.
        # A single bright lower-row pixel can obscure the seam in a max projection.
        rank = max(2, round(dx * .021))
        lum = .6 * green + .3 * red + .1 * blue
        row = np.where((v > -.08) & (v < .055), lum, 0)
        profile = np.partition(row, -rank, axis=0)[-rank]
        distance = round(dx * .054)
        candidates = np.flatnonzero(np.abs(u[0]) < .07)
        lobe = np.minimum(profile[candidates - distance], profile[candidates + distance])
        score = np.maximum(lobe - profile[candidates] - 7, 0)
        center = candidates[score.argmax()]
        # Both sides must be exposed on the same scan lines.
        paired = upper[:, center - distance] & upper[:, center + distance]
        if score.max() < 7 or np.count_nonzero(paired) < max(2, rank - 1):
            return False
        score[np.abs(candidates - center) > distance / 2] = 0
        seam = np.average(u[0, candidates], weights=score)
        level = np.percentile(green[upper], 80)
        self._last = (x, y, dx, seam, level)
        if previous is None:
            return False
        px, py, span, anchor, light = previous
        if (np.hypot(px - x, py - y) > .06 * dx or abs(span - dx) > .06 * dx
                or abs(seam - anchor) > .032 or abs(level - light) > 40):
            return False
        self._last = (x, y, dx, .85 * anchor + .15 * seam, .55 * light + .45 * level)

        # Correct only lateral movement, never borrow a tooth from a different frame.
        shift = np.clip((seam - anchor) * dx * .85, -1.75, 1.75)
        taper = np.clip((.14 - np.abs(u - seam)) / .09, 0, 1)
        core = np.clip((.065 - v) / .023, 0, 1) * np.clip((v + .08) / .03, 0, 1)
        support = cv2.dilate(upper.astype(np.uint8), np.ones((1, 7), np.uint8))
        support *= paired[:, None]
        offset = (shift * taper * core * support).astype(np.float32)
        moved = cv2.remap(patch, xx + offset, yy, cv2.INTER_LINEAR)
        inside = cv2.distanceTransform(upper.astype(np.uint8), cv2.DIST_L2, 3)
        gain = np.clip(.5 * (light - level), -9, 9)
        delta = gain * np.clip(inside / (.023 * dx), 0, 1) * core
        result = np.clip(np.rint(moved + delta[..., None]), 0, 255).astype(np.uint8)
        if np.array_equal(result, patch):
            return False
        patch[:] = result
        return True
