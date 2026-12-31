# Your own light

A script has one function. It is asked about 40 times a second, for each lamp, which colour it shall have.

```lua
-- blink.lua: a slow wave of colour
function frame(t, i, n)
  return hsv(t / 10 + i / n, 1, 0.6)
end
```

```python
# the same in Python: wave.py
def frame(t, i, n):
    return hsv(t / 10 + i / n, 1, 0.6)
```

```sh
beacon play wave.py            # all lamps
beacon play wave.py --on desk  # some
beacon play                    # lists the examples; beacon play marble starts one
```

`t` is the time in seconds, `i` the number of the lamp from 0 (in the order of `beacon arrange`), `n` how many there are. Return one
colour, or two: the tip and the side.

No lamp at hand? `beacon sim --count 15` in another terminal.

## Colours

| | |
|---|---|
| `hsv(h, s, v)` | hue, saturation, brightness, 0..1; the hue goes round. `v` is what the eye sees: 0.5 looks half as bright |
| `rgb(r, g, b)` | light, 0..1 |
| `"gold"`, `"#ff8800"` | names: black white warm red green blue gold orange amber yellow cyan violet pink |
| `dim(colour, x)` | the same colour, darker |
| `mix(a, b, x)` | between two colours |
| `noise(x, seed)` | a smooth random line, 0..1; the same x gives the same value |

## Senses

| | |
|---|---|
| `sense.cpu()`, `sense.memory()` | load, 0..1 |
| `sense.battery()`, `sense.charging()` | 0..1, true or false |
| `sense.temperature()` | the hottest sensor, degrees Celsius |
| `sense.network()` | bytes a second |
| `sense.clock()` | hour, minute, second (three values) |
| `sense.bass()`, `mid()`, `high()`, `loud()` | the sound that plays now, 0..1 |
| `sense.beat()` | jumps to 1 at a beat, then falls |

A sense that the computer does not have gives nothing (`nil`, `None`). Most need Linux.

## Touch, start

`start(n)` is called once. `touch(i, gesture)` is called for each finger: `down up tap double hold release`. A script with `touch` is a
game: other states do not interrupt it. All other scripts give way for a moment when an agent waits for you or something failed.

## What a script may do

- **Lua** runs in a box: mathematics, strings, tables, the helpers above. No files, no network, no programs, and it is stopped when one
  picture takes too long, after five seconds at the latest. A Lua script of somebody else is safe to try.
- **Python** is a program with all your rights. Read a script of somebody else before you start it.
- No script can flash the lamp more than three times in a second: the firmware holds that back.

When you choose a scene by hand, the script ends. When it dies, the lamps go back to their look after two seconds.

To keep a script running, put it into `config.toml`:

```toml
[[program]]
run = "play /home/me/desk.lua --on desk"
```

## From other programs

With the library, for anything that is more than a picture:

```python
from ze_beacon.link import Link, Stage

with Link() as link:                      # the daemon, or one of its own
    link.call("show", line="scene candle", on="desk")
    stage = Stage(link, "my-program")
    while stage.draw([((1, 0, 0), (0, 0, 1))] * len(stage.lamps)):   # red light, blue light
        ...
```

`Stage.draw` returns `False` when somebody chose another look. From a shell: `beacon event --source backup --state done`. Straight to the
port: [PROTOCOL.md](PROTOCOL.md).
