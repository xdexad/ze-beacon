# ZE Beacon

A small open USB status light: two RGB LEDs, one touch key, an STM32. It shows what a computer is doing, or simply glows.

![Fifteen simulated Beacons with the scene "garland"](docs/images/garland.svg)

*Drawn by the simulator, which runs the light code of the firmware. Not a photo.*

- **As a lamp**: garland, candle, aurora and more, from any USB charger, without a computer.
- **As a signal**: a build broke, an agent waits for you, a server is down, a message came. One glance is enough.
- **As a set**: many Beacons on one computer, each with a name, or all together as one picture.
- **As a toy**: it follows your music, plays games on its touch keys, and runs your own scripts in Python or Lua.

Effects run on the device. The computer says "candle, warm, 40 %" and may crash afterwards; a state like "working" always ends by
itself.

## First light in five minutes

```sh
git clone https://github.com/xdexad/ze-beacon && cd ze-beacon
python3 -m venv .venv && .venv/bin/pip install -e '.[all]'
. .venv/bin/activate
```

No board yet? Virtual ones run the firmware's own code on your computer:

```sh
beacon sim --count 15          # one terminal
beacon ui                      # another one
```

A new board:

```sh
sh firmware/fetch_deps.sh && make -C firmware   # needs arm-none-eabi-gcc
beacon flash                                    # then unplug it and plug it in again
beacon list
```

The garland for New Year's Eve, step by step: [docs/NEW_YEAR.md](docs/NEW_YEAR.md).

## What it can do

Single commands work without the daemon. For everything that lasts, let it run: `beacon daemon`, or at every login with
`beacon autostart install`.

| You want | Command |
|---|---|
| a colour, a scene | `beacon set all "#ff8800"`, `beacon scene candle --on desk` |
| that look without a computer too | `beacon save` |
| blinking of your own, kept by the lamp | `beacon pattern 'red green 300 700; green red 300 700' --save` |
| a job on the lamp | `beacon run -- make test`, `beacon progress 42` |
| to see what Claude Code does | `beacon hook install claude`, or [any other agent](docs/INTEGRATIONS.md) |
| lamps that follow the music | `beacon music --mode spectrum` |
| lamps that follow your desktop notifications | [three lines of rules](docs/INTEGRATIONS.md#rules) |
| a tea timer, work and rest in turns | `beacon timer 4m`, `beacon focus` |
| your own light | `beacon play marble`, then [write one](docs/SCRIPTS.md) |
| a game | `beacon play whack`, `beacon play simon` |
| servers, printers, backups, GitHub, battery, "on air" | [a few lines in config.toml](docs/INTEGRATIONS.md) |
| many boards in a row | `beacon arrange`, `beacon scene wave` |
| midnight | `beacon newyear --rehearse` |
| to know what is wrong | `beacon doctor` |

Every command has `--help`, and `--json` where it prints data. Or without any program: `echo 'scene aurora' > /dev/ttyACM0`.

![The terminal app with fifteen simulated Beacons](docs/images/ui.svg)

## The finger on the lamp

A tap acknowledges what the lamp shows and brings its window to the front, where the desktop allows that. **It never approves an action
of an agent, never answers a question, never sends a message.** A finger on a lamp is no consent.

## Privacy

The text of a message is never stored, logged or sent anywhere; rules see the application, the sender and the urgency. Tokens live in the
keyring of the system or in an environment variable, a token in the configuration file is refused. The sound is measured and
forgotten. No telemetry, no network port unless you ask for the webhook.

## What is tested

Three words, used strictly: *built*, *simulated*, *tested on the board*.

| | |
|---|---|
| Tested on the board (rev 1, one piece) | colours, USB port, protocol, touch gestures, garland without a computer, settings and a pattern of your own over a restart, `beacon flash`, all three ways back to the boot loader, `beacon run`, frames of `beacon music` and of a script, the New Year rehearsal; one hour of commands without a break |
| Simulated | many boards (one hour with 15), order by touch, the New Year show, the terminal app, rules and quiet hours, the flash limiter, thermal protection, touch through a cap, power cut while saving |
| Tested on Ubuntu 22.04 | desktop notifications (GNOME), capture of the sound (PulseAudio), hooks of Claude Code: start of a session and "working" |
| Tested against stand-in servers only | Telegram, Matrix, Slack, Discord, IMAP, MQTT |
| Not tested | a whole conversation with Claude Code, many real boards on one hub, a closed tube, macOS and Windows |

## Documents

[Integrations and rules](docs/INTEGRATIONS.md) · [Scripts](docs/SCRIPTS.md) · [Protocol](docs/PROTOCOL.md) · [Hardware](docs/HARDWARE.md) ·
[Safety](docs/SAFETY.md) · [New Year](docs/NEW_YEAR.md) · [Ideas](docs/IDEAS.md) · [Third-party components](THIRD_PARTY.md) ·
[Changelog](CHANGELOG.md)

The USB ID in the source is the demo pair of STMicroelectronics, for the bench only. Get your own before you give boards away.

## Licence

MIT, see [LICENSE](LICENSE).
