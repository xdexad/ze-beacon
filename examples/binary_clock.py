"""A binary clock for 13 lamps or more: hours 4, minutes 6 bits, then seconds as far as the lamps go"""


def frame(t, i, n):
    hour, minute, second = sense.clock()
    bits = f"{hour % 12:04b}{minute:06b}{int(second):06b}"
    color = "red" if i < 4 else "green" if i < 10 else "blue"
    if i >= len(bits):
        return "black"
    return dim(color, 0.9 if bits[i] == "1" else 0.12)
