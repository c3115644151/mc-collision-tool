#!/usr/bin/env python
"""Where the glass is on screen: the panel matrix, the projection, and the pixel predicates.

Kept apart from the acceptance sequence because these are the parts that must never drift from the
model - the panel matrix is MirrorGeometry's own transform reproduced in numpy, and every pose is
judged by projecting the real glass corners rather than by a hand-tuned crop. A check that cannot
place the glass fails instead of silently sampling sky.
"""
import math

import numpy as np

ANCHOR = (1995, 200, 26)
FOV = 70.0
GLASS = (2.0, 14.0, 2.0, 27.0, 6.0)  # x0, x1, y0, y1, z in model pixels (north face: v is flipped)


def panel_matrix(anchor=ANCHOR, yaw_deg=0.0, angle=10.0, wall=False):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    y, p = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    m = np.eye(4)
    m = m @ np.array([[1, 0, 0, anchor[0]], [0, 1, 0, anchor[1]], [0, 0, 1, anchor[2]], [0, 0, 0, 1]], float)
    m = m @ np.array([[1, 0, 0, 0.5], [0, 1, 0, 0], [0, 0, 1, 0.5], [0, 0, 0, 1]], float)
    m = m @ np.array([[y, 0, p, 0], [0, 1, 0, 0], [-p, 0, y, 0], [0, 0, 0, 1]], float)
    m = m @ np.array([[1, 0, 0, -0.5], [0, 1, 0, 0], [0, 0, 1, -0.5], [0, 0, 0, 1]], float)
    if wall:
        m = m @ np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 8 / 16], [0, 0, 0, 1]], float)
    if angle:
        hinge = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 6 / 16], [0, 0, 0, 1]], float)
        back = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -6 / 16], [0, 0, 0, 1]], float)
        m = m @ hinge @ np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]], float) @ back
    return m


def point(matrix, x, y, z):
    return (matrix @ np.array([x / 16.0, y / 16.0, z / 16.0, 1.0], float))[:3]


def camera_basis(yaw_deg, pitch_deg):
    y, p = math.radians(yaw_deg), math.radians(pitch_deg)
    forward = np.array([-math.sin(y) * math.cos(p), -math.sin(p), math.cos(y) * math.cos(p)])
    right = np.array([-math.cos(y), 0.0, math.sin(y)])
    up = np.cross(right, forward)
    return forward, right, up


def project(points, eye, yaw_deg, pitch_deg, width, height):
    forward, right, up = camera_basis(yaw_deg, pitch_deg)
    tan_v = math.tan(math.radians(FOV / 2.0))
    tan_h = tan_v * width / float(height)
    out = []
    for p in points:
        d = np.asarray(p, float) - np.asarray(eye, float)
        depth = float(d @ forward)
        if depth <= 1e-6:
            return None
        out.append((width * 0.5 * (1.0 + float(d @ right) / depth / tan_h),
                    height * 0.5 * (1.0 - float(d @ up) / depth / tan_v)))
    return out


def glass_box(eye, yaw_deg, pitch_deg, width, height):
    matrix = panel_matrix()
    corners = [point(matrix, GLASS[0], GLASS[2], GLASS[4]), point(matrix, GLASS[0], GLASS[3], GLASS[4]),
               point(matrix, GLASS[1], GLASS[2], GLASS[4]), point(matrix, GLASS[1], GLASS[3], GLASS[4])]
    projected = project(corners, eye, yaw_deg, pitch_deg, width, height)
    if projected is None:
        return None
    xs = [p[0] for p in projected]
    ys = [p[1] for p in projected]
    return (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))


def mask(image, predicate, box=None):
    r, g, b = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    selected = predicate(r, g, b)
    if box is not None:
        keep = np.zeros_like(selected)
        keep[max(0, box[1]):box[3], max(0, box[0]):box[2]] = True
        selected &= keep
    return selected


def hot(r, g, b):
    return (r > 90) & (g < 80) & (b < 80) & (r - g > 45)


def cold(r, g, b):
    return (b > 80) & (r < 90) & (g < 100) & (b - r > 25)


def gold(r, g, b):
    return (r > 120) & (g > 90) & (b < 90) & (r - b > 70) & (abs(r - g) < 80)


def centroid_x(selected):
    xs = np.nonzero(selected)[1]
    return float(xs.mean()) if xs.size else None


def region_variance(image, box):
    x0, y0, x1, y1 = box
    patch = image[y0:y1, x0:x1]
    return float(patch.reshape(-1, 3).std(axis=0).mean())
