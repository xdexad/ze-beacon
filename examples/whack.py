"""A game: touch the lamp that lights up before it gets dark. It gets faster. Three misses end the round"""

import random

target, since, score, misses, over, count = -1, 0.0, 0, 0, None, 1


def patience():
    return max(0.7, 2.5 * 0.94**score)


def start(n):
    global count
    count = n


def next_one(t):
    global target, since
    others = [i for i in range(count) if i != target] or [0]
    target, since = random.choice(others), t


def touch(i, gesture):
    global score, misses, over, target
    if gesture != "down":
        return
    if over is not None:
        score, misses, over, target = 0, 0, None, -1
    elif i == target:
        score += 1
        target = -1
    elif target >= 0:
        misses += 1


def frame(t, i, n):
    global misses, over
    if i == 0 and over is None:
        if target < 0:
            next_one(t)
        elif t - since > patience():
            misses += 1
            next_one(t)
        if misses >= 3:
            over = t
            print(f"{score} points. Touch any lamp for a new round.", flush=True)
    if over is not None:  # the points as a bar
        return dim("gold" if i < score % n or score >= n else "red", 0.6 if i < score else 0.15)
    if i == target:
        return dim("green", 1 - 0.8 * (t - since) / patience())
    return dim("blue", 0.12), dim("red", 0.5 if i < misses else 0)
