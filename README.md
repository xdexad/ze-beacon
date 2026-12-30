# ZE Beacon

A small open USB status light: two RGB LEDs, one touch key, an STM32. It shows what a computer is doing, or simply glows.

- **As a lamp**: garland, candle, aurora and more, from any USB charger, without a computer.
- **As a signal**: a build broke, an agent waits for you, a job is done. One glance is enough.
- **As a set**: many Beacons on one computer, each with a name, or all together.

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
beacon scene fireworks         # another one
```

A new board:

```sh
sh firmware/fetch_deps.sh && make -C firmware   # needs arm-none-eabi-gcc
beacon flash                                    # then unplug it and plug it in again
beacon list
```

The garland for New Year's Eve, step by step: [docs/NEW_YEAR.md](docs/NEW_YEAR.md).

## Some commands

```sh
beacon set all "#ff8800" --fade 500
beacon scene candle --on desk
beacon state waiting --ttl 60
beacon save                    # make it the look without a computer
beacon name 1A2B3C4D tree-1    # names live on the board
beacon identify                # each one blinks its number
```

Every command has `--help`, and `--json` where it prints data. Or without any program: `echo 'scene aurora' > /dev/ttyACM0`.

## What is tested

| | |
|---|---|
| Tested on the board (rev 1, one piece) | colours, USB port, protocol, touch gestures, garland without a computer, settings over a restart, `beacon flash`, all three ways back to the boot loader |
| Simulated | many boards, the flash limiter, thermal protection, touch through a cap, power cut while saving |
| Not tested | many real boards on one hub, a closed tube, macOS and Windows |

## Documents

[Protocol](docs/PROTOCOL.md) · [Hardware](docs/HARDWARE.md) · [Safety](docs/SAFETY.md) · [New Year](docs/NEW_YEAR.md) ·
[Third-party components](THIRD_PARTY.md) · [Changelog](CHANGELOG.md)

The USB ID in the source is the demo pair of STMicroelectronics, for the bench only. Get your own before you give boards away.

## Licence

MIT, see [LICENSE](LICENSE).
