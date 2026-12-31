# ZE Beacon protocol, version 1

A Beacon is a USB serial port (CDC ACM). Any baud rate. Text, ASCII, one command per line, ended by CR or LF, at most 160
characters. Every command answers with exactly one line:

```text
ok[ text]
err <code> <text>
```

Lines that start with `!` are events and may come at any time, see `events`. Fields in answers look like `key=value` and are
separated by spaces. **Ignore fields you do not know**: a later version may add some.

| Code | Meaning |
|---|---|
| 1 | unknown command |
| 2 | wrong or missing argument |
| 3 | unknown name (scene, state, key, LED) |
| 4 | value out of range |
| 5 | line too long or not text |
| 6 | writing the settings failed |

Text that is no command changes nothing. Lines that begin with `ok`, `err` or `!` are ignored without an answer, because a
terminal in its default mode sends the Beacon's own answers back.

Try it without any program:

```sh
stty -F /dev/ttyACM0 raw -echo
echo 'rgb all ff8800 500' > /dev/ttyACM0
```

## Finding a Beacon

1. USB product string `ZE Beacon`. Do not rely on the vendor and product ID: many boards share the pair of today, and it will
   change.
2. The answer to `id` begins with `ok product=ze-beacon`, and `proto` is a version you know.

The USB serial number is the unique ID of the chip and equals `serial`. Port names such as `/dev/ttyACM3` move; never use
them as an address.

## Commands

### Who and how

| Command | Answer |
|---|---|
| `id` | `product proto fw hw serial name build`; `build` is the CRC-32 of the firmware image |
| `status` | see below |
| `help` | all commands |
| `scenes [festive]`, `states` | names |
| `ping [token]` | `ok pong <token> t=<scene clock in ms>` |

`status` fields: `vdda_mv vbus_mv temp_c` (voltages, chip temperature +-5 C), `touch touch_base touched` (raw reading, baseline,
1 while a finger is there), `show` (what decides the light: `base scene state rgb frame selftest`), `scene` (the look with its
parameters), `bright limit on`, `heat` (percent left by the thermal protection, 100 = normal), `limited` (1: the flash limiter
holds something back), `events`, `tip side` (the picture at this moment, RRGGBB, before brightness and colour correction),
`uptime_ms`, `reset` (reason of the last start: `power software watchdog pin other`).

### Light

| Command | Meaning |
|---|---|
| `rgb <tip\|side\|all> RRGGBB [ms] [ttl=s]` | a colour, with a fade time in ms |
| `scene <name> [key=value ...] [ttl=s]` | start a scene |
| `state <name> [ttl=s] [key=value ...]` | show a state. It **always ends**: after 30 s, or after `ttl`, 1 to 86400 |
| `frame RRGGBB RRGGBB` | tip and side at once, for programs that draw by themselves, up to 60 a second. Ends 1 s after the last one |
| `clear` | back to the saved look |
| `off`, `on` | dark, light again |
| `bright 0..100` | brightness until the board is unplugged; steps look equal |

When a look with a time limit ends, the Beacon goes back to its saved look: `idle` with a computer, `scene` without one. The
same `scene` or `state` sent again only starts its time anew, the picture runs on. A new look fades in within 300 ms.

Parameters of scenes and states:

| Key | Range | Meaning |
|---|---|---|
| `color`, `color2` | RRGGBB | main and second colour |
| `speed` | 10..400 | percent |
| `level` | 0..100 | percent of the perceived brightness |
| `seed` | 0..4294967295 | the random part; 0: from the unique ID, so every board is different |
| `phase` | 0..999 | place in a row of boards, for `wave`, `chase`, `rainbow` |
| `n` | 0..1000 | `progress`: percent; `sunrise`: minutes; `working`: helpers at work |
| `text` | up to 24 of `A-Z a-z 0-9 - _ .` | for `morse` |

States: `idle working waiting done error busy notice`. They differ in pattern as well as in colour:

| State | Look |
|---|---|
| `idle` | nearly dark, a warm glow on the tip |
| `working` | slow blue breathing; with `n`, that many extra pulses on the side |
| `waiting` | amber double pulse |
| `done` | green, one swell, then a steady dim light |
| `error` | red, two slow pulses and a hold |
| `busy` | steady red |
| `notice` | light blue, one soft knock every two seconds |

### A pattern of your own

The board keeps one pattern of up to 20 steps and plays it as the scene `custom`, also without a computer.

| Command | Meaning |
|---|---|
| `pattern new` | begin a new one; the old one plays on |
| `pattern add <tip> <side> <fade> <hold>` | one step: two colours RRGGBB, two times in ms, 0..60000, together 50 or more |
| `pattern run` | play the new one: the same as `scene custom` |
| `pattern`, `pattern get` | `n` steps, `max`, `saved` (0: `save` has not stored it yet) |
| `pattern get <i>` | step `i`, from 1, in the form of `pattern add` |
| `pattern clear` | forget it, in the flash too |

`save` stores the pattern while `custom` is shown. `scene custom` answers error 3 while there is no pattern. Since firmware 0.3.0.

### Many boards in step

Scenes are functions of the scene clock, the seed and the parameters. Give all boards the same clock with `time <ms>`
(0..4294967295), then the same `seed`, and they show the same picture; with different `phase` a wave runs over them. To set the
clock well, measure the round trip with `ping` a few times and add half of the shortest one.

### Settings

`get [key]` and `set <key> <value>`. A change works at once and is stored after 2 s without further changes.

| Key | Values | Factory |
|---|---|---|
| `name` | 1 to 24 of `A-Z a-z 0-9 - _ .` | `beacon` |
| `scene` | the look without a computer, `name,key=value,...` | `garland` |
| `idle` | the look with a computer while no program speaks | `idle` |
| `bright` | 0..100 | 100 |
| `limit` | 1..100, percent of the full light, a cap for everything | 50 |
| `gain` | red,green,blue in percent, colour correction | 100,45,100 |
| `touch` | 1, 0: gestures off | 1 |
| `touch_step` | 5..2000 counts below the baseline are a touch | 40 |

`save` makes the present scene or colour the look without a computer, keeps the brightness, and writes at once. A state is never
saved. `factory` brings all settings back.

### Finger

`events on` until the port is closed. Then the Beacon reports and does nothing by itself:

```text
!touch down      !touch up        every contact
!touch tap       !touch double    after it is clear which one it was, 0.3 s
!touch hold      !touch release   longer than 0.6 s, and its end
!temp high       !temp ok         above 70 C, below 65 C
```

Without `events` the finger works as on a charger: tap = next scene, double tap = off / on, hold = brightness.

### Service

| Command | Meaning |
|---|---|
| `selftest` | each of the six colours for 0.4 s |
| `reboot` | restart |
| `dfu` | restart into the boot loader of the chip (USB 0483:df11), for new firmware |

## Limits you cannot switch off

No command makes both LEDs together flash more than three times in a second. The firmware holds back the fourth rise. See
[SAFETY.md](SAFETY.md).

## Versions

`proto` grows when something that worked stops working. New commands, fields, scenes and keys do not change it.
