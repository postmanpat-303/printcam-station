"""Parametric cross-sections of the four rendered demo prints. Never actual machine instructions."""

from math import cos, sin, tau

from .demo import SCENES
from .gcode import Layer, Report

COLOURS = ("#FF8046", "#5DE9CA", "#C19BFF", "#F8C755")
NAMES = ("Twist vase", "Drive gears", "Hex organiser", "Wave lamp")


def report(index, job):
    model, file, _, count, *_ = SCENES[index]
    tool = 3 if index == 0 else 0
    seconds = (job.elapsed or 0) + (job.remaining or 0)
    width = (125, 213, 160, 138)[index]
    r = Report(
        file,
        machine=model,
        flavor="Simulated cross-section",
        material="PLA",
        seconds=seconds,
        layer_count=count,
        tools={tool},
        colours={tool: COLOURS[index]},
        bounds=(-width / 2, -width / 2, width / 2, width / 2),
    )
    for n in range(1, count + 1):
        frac = n / count
        r.layers.append(Layer(n, round(100 * frac, 1), round(seconds * (1 - frac)), tool, z=n * 0.2))
    draw(r, index, 0)
    return r


def draw(r, index, position):
    """Generate only the layers visited. A loop maps to continuous XY strokes."""
    layer = r.layers[position]
    if layer.tools:
        return
    t = layer.number / r.layer_count

    def trace(points):
        first = last = None
        for point in points:
            if last:
                layer.traces.extend((*last, *point))
                layer.tools.append(layer.tool)
            else:
                first = point
            last = point
        if last:
            layer.traces.extend((*last, *first))
            layer.tools.append(layer.tool)

    def ring(x, y, radius, n=96, phase=0):
        points = []
        for i in range(n):
            angle = phase + tau * i / n
            length = radius(i, angle) if callable(radius) else radius
            points.append((x + length * cos(angle), y + length * sin(angle)))
        trace(points)

    if index in (0, 3):

        def outline(i, a):
            if index == 0:
                base = 0.555 + 0.132 * sin(t * 4.4 - 0.35) + 0.054 * cos(t * tau) - 0.038 * t + 0.11 * t**7
                return 80 * (base + 0.052 * cos(17 * a - 9.75 * t) + 0.014 * cos(34 * a - 19.5 * t))
            return 80 * (0.694 + 0.095 * cos(10 * a + 2 * cos(t * 5)) + 0.072 * sin(5 * t))

        ring(0, 0, outline, 408)
        ring(0, 0, lambda i, a: outline(i, a) - 1.4, 408)
        if index == 3 and t < 0.46:
            ring(0, 0, 22)
            ring(0, 0, 17)
    elif index == 1:
        for x, y, radius, teeth, phase, top in (
            (-28, 2, 50, 29, 0.03, 1),
            (58, -35, 31, 18, 0.095, 0.65),
            (61, 43, 35, 20, 0.14, 0.78),
        ):
            if t > top:
                continue

            def tooth(i, _, size=radius):
                return size + (0, 0.2, 3.8, 3.8, 3.8, 0.2, 0, 0)[i % 8]

            ring(x, y, tooth, teeth * 8, phase)
            ring(x, y, radius - 6)
            ring(x, y, radius * 0.375)
            ring(x, y, radius * 0.225)
            for i in range(7):
                angle = phase + tau * i / 7
                trace(
                    (x + radius * d * cos(angle + a), y + radius * d * sin(angle + a))
                    for d, a in (
                        (0.375, 0.15),
                        (0.375, -0.15),
                        (1 - 6 / radius, -0.064),
                        (1 - 6 / radius, 0.064),
                    )
                )
    else:
        for i in range(-2, 3):
            for j in range(-2, 3):
                if abs(i + j) > 2:
                    continue
                x, y = 27 * i, 31.2 * (j + i / 2)
                if t > min(1, 0.7 + y / 196) and (i, j) != (0, 2):
                    continue
                ring(x, y, 18, 6)
                ring(x, y, 15.2, 6)
    r.segments += len(layer.tools)
