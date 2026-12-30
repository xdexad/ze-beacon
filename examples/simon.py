"""A game: the lamps play a row, touch them in the same order. The row grows by one each time"""

import random

row, step, phase, since, lit, count, clock = [], 0, "grow", 0.0, -1, 1, 0.0
COLORS = ["red", "green", "blue", "gold", "violet", "cyan", "pink", "orange"]


def start(n):
    global count
    count = n


def go(new):
    global phase, since, step
    phase, since, step = new, clock, 0


def touch(i, gesture):
    global step, lit
    if gesture == "up":
        lit = -1
    if gesture != "down":
        return
    if phase == "lost":
        row.clear()
        go("grow")
    elif phase == "listen":
        lit = i
        if i != row[step]:
            print(f"A row of {len(row) - 1}. Touch any lamp for a new game.", flush=True)
            go("lost")
        elif step + 1 == len(row):
            go("won")
        else:
            step += 1


def frame(t, i, n):
    global clock
    clock = t
    age = t - since
    color = COLORS[i % len(COLORS)]
    if i == 0 and phase == "grow" and age > 0.8:
        row.append(random.randrange(count))
        go("show")
    if i == 0 and phase == "won" and age > 0.8:
        go("grow")
    if phase == "show":
        k, part = divmod(age / 0.7, 1)
        if k >= len(row):
            if i == 0:
                go("listen")
        elif row[int(k)] == i and part < 0.65:
            return color
    if phase == "lost":
        return dim("red", max(0.1, 0.8 - age / 2))
    if phase == "won":
        return dim("green", 0.6)
    return dim(color, 1 if i == lit and phase == "listen" else 0.12)
