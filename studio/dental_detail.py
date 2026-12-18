"""Align an exposed central upper incisor gap on adjacent frames only."""
import numpy as np


class DentalDetail:
    def __init__(self):
        self.last = None

    def apply(self, frame, points):
        import cv2
        prev, self.last = self.last, None
        corners = points[[61, 291], :2]
        dx, dy = corners[1] - corners[0]
        if not np.isfinite(corners).all() or dx < 80 or abs(dy) > .18 * dx:
            return False
        x, y = corners.mean(0)
        x0, x1 = int(x - .24 * dx), int(x + .24 * dx)
        y0, y1 = int(y - .12 * dx), int(y + .105 * dx)
        if x0 < 0 or y0 < 0 or x1 > frame.shape[1] or y1 > frame.shape[0]:
            return False
        patch = frame[y0:y1, x0:x1]
        yy, xx = np.indices(patch.shape[:2], np.float32)
        u = (xx + x0 - x) / dx
        v = (yy + y0 - y - dy * u) / dx
        blue, green, red = cv2.split(patch.astype('f'))
        tooth = (green > 107) & (np.abs(red - green) < 46) & (np.abs(red - blue) < 60)
        lum = cv2.GaussianBlur(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype('f'), (3, 1), .72)
        # Require visible incisors on both sides at the same height.
        d = max(3, round(dx * .047))
        score = np.minimum(np.roll(lum, d, 1), np.roll(lum, -d, 1)) - lum
        both = np.roll(tooth, d, 1) & np.roll(tooth, -d, 1)
        score = np.where(both & (abs(u) < .064) & (v > -.077) & (v < .05), score, 0.)
        weight = np.clip(score - 6, 0, 38)
        weight *= abs(xx - score.argmax(1)[:, None]) < .026 * dx
        pos = (weight * u).sum(1) / np.maximum(1, weight.sum(1))
        rows = score.max(1) > 13
        if rows.sum() < 3:
            return False
        rows &= abs(pos - np.median(pos[rows])) < .013
        if rows.sum() < 3 or not np.any(rows[2:] & rows[1:-1] & rows[:-2]):
            return False
        center = np.median(pos[rows])
        self.last = (x, y, dx, center)
        if prev is None:
            return False
        px, py, size, anchor = prev
        if (np.hypot(px-x, py-y) > .05*dx or abs(size-dx) > .05*dx or abs(center-anchor) > .029):
            return False
        self.last = (x, y, dx, .85 * anchor + .15 * center)
        movement = np.clip((center-anchor)*dx*.95, -1.8, 1.8)
        gate = cv2.GaussianBlur(rows[:,None].astype('f'), (1,5), .75)
        taper = np.clip((.126-abs(u-center))/.085, 0, 1)
        offset = movement * taper * gate * both[:, np.argmin(abs(u[0]-center)), None]
        moved = cv2.remap(patch, xx + offset.astype('f'), yy, cv2.INTER_LINEAR)
        if np.array_equal(moved, patch):
            return False
        patch[:] = moved
        return True
