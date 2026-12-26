"""Bounded XY arc approximation for local layer previews, in millimetres."""

import math

TOLERANCE = 0.045
MAX_EDGES = 768


def arc_points(x, y, end_x, end_y, clockwise, offsets):
    """Return successive XY points, or None for an unsupported or inconsistent arc.

    I/J are relative to the start. A negative R chooses the longer of the
    two sweeps. Never draw the straight chord if the centre is ambiguous.
    """
    dx, dy = end_x - x, end_y - y
    chord = math.hypot(dx, dy)
    if "R" in offsets:
        if "I" in offsets or "J" in offsets or not chord:
            return None
        signed = offsets["R"]
        radius = abs(signed)
        if chord > 2 * radius + 1e-5:
            return None
        height = math.sqrt(max(0, radius**2 - (chord * 0.5) ** 2))
        side = -1 if clockwise != (signed < 0) else 1
        a = dx * 0.5 - side * height * dy / chord
        b = dy * 0.5 + side * height * dx / chord
    else:
        a = offsets.get("I", 0)
        b = offsets.get("J", 0)
    radius = math.hypot(a, b)
    if not 0.0001 < radius <= 100000:
        return None
    if abs(math.hypot(dx - a, dy - b) - radius) > max(0.08, radius * 0.001):
        return None
    # Subtract polar angles in the requested direction and wrap to one turn.
    start = math.atan2(-b, -a)
    end = math.atan2(dy - b, dx - a)
    sweep = (start - end if clockwise else end - start) % math.tau
    if chord < 1e-8:
        sweep = math.tau
    elif sweep < 1e-10:
        return None
    max_angle = min(math.pi / 12, 2 * math.acos(max(-1.0, 1.0 - TOLERANCE / radius)))
    edges = max(1, math.ceil(sweep / max_angle))
    if edges > MAX_EDGES:
        return None
    step = (-sweep if clockwise else sweep) / edges
    points = []
    for i in range(1, edges):
        angle = start + i * step
        points.append((x + a + radius * math.cos(angle), y + b + radius * math.sin(angle)))
    points.append((end_x, end_y))
    return points
