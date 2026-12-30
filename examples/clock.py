"""The time as a bar: the tips are the hours, the sides the minutes, one breath a second"""

import math


def frame(t, i, n):
    hour, minute, second = sense.clock()
    breath = 0.75 + 0.25 * math.cos(2 * math.pi * second)

    def bar(part, color):
        fill = part * n - i
        return dim(color, max(0.08, min(fill, 1)) * breath)

    return bar((hour % 12 + minute / 60) / 12, "gold"), bar((minute + second / 60) / 60, "blue")
