# The New Year garland

Fifteen Beacons, any USB hubs or phone chargers, no computer. Each one twinkles by itself and none like the other.

## 1. Before a new board goes into any port

The USB plug is soldered by hand, so check every board first:

1. The plug sits the right way round: its GND contact is on the same side as on a USB flash drive.
2. No solder bridge between the four contacts.
3. An ohmmeter shows about 20 kohm between USB 5 V and GND. Much less is a short circuit: do not plug it in.

## 2. Flash the boards

On the computer, once:

```sh
cd ze-beacon
python3 -m venv .venv && .venv/bin/pip install -e '.[all]'
sh firmware/fetch_deps.sh && make -C firmware
```

`make` needs the ARM compiler: from STM32CubeIDE in `/opt/st`, or `gcc-arm-none-eabi` with `libnewlib-arm-none-eabi`.

Plug in as many new boards as you have free ports. An empty chip starts its boot loader by itself, so the lamp stays dark.

```sh
.venv/bin/beacon flash --all
```

The program finds the boards, writes one after the other, reads each one back and prints a table. It refuses everything
that is not a Beacon, for example other boards with an ST boot loader.

**Then unplug each new board and plug it in again.** A new chip starts its firmware only after that.

The first start shows six colours, 0.4 s each: **tip red, green, blue, then side red, green, blue.** A missing colour is a
bad solder joint. This show comes once per firmware; `beacon selftest` repeats it.

## 3. Light them up

Plug the boards into chargers or powered hubs. After two seconds without a computer the garland begins.

| Finger on the touch key | What happens |
|---|---|
| tap | next scene |
| double tap | off, on again |
| hold | dimmer or brighter; let go where you like it, the next hold goes the other way |

The board remembers scene and brightness, also without power. A tap changes only the board you touch.

| Scene | Look |
|---|---|
| `garland` | warm white, soft sparkles, now and then red, green, blue, gold |
| `classic` | the eight programmes of the old light chain controller |
| `tree` | slow greens, one ornament lights up and fades |
| `snow` | cold white flakes fall from tip to side |
| `candle` | a quiet flame |
| `champagne` | gold bubbles rise |
| `fireworks` | dark, a rise, a burst, fading embers |
| `aurora` | green and violet, very slow |
| `custom` | your own pattern, if the board has one |

To give all boards the same start, while they are plugged into the computer:

```sh
.venv/bin/beacon scene snow       # try it
.venv/bin/beacon save             # this is now the look without a computer
.venv/bin/beacon config limit 30  # never brighter than 30 % of the full light; 50 is the factory value
```

### Blinking of your own

Write your own steps on the computer; the board keeps them and plays them by itself, on a charger or a power bank. One step is:
colour of the tip, colour of the side, time to fade there, time to stay, both in milliseconds. After the last step it begins again.

```sh
.venv/bin/beacon pattern 'red green 300 700; green red 300 700'          # try it
.venv/bin/beacon pattern 'red green 300 700; green red 300 700' --save   # keep it: this is now the look without a computer
.venv/bin/beacon pattern newyear --save                                  # a ready one; there are also: lights, glow
.venv/bin/beacon pattern --on NAME > my.txt                              # what one board holds, as a file to change
.venv/bin/beacon pattern my.txt --save
.venv/bin/beacon scene garland && .venv/bin/beacon save                  # back to the garland; the pattern stays on the board
```

Up to 20 steps. Colours are names (`red green blue gold warm white orange violet pink cyan dark`) or `RRGGBB`. With `--on NAME`
only one board gets them. A tap goes through all scenes, and the pattern is one of them, called `custom`. Whatever you write, the
board never flashes more than three times in a second.

While the board hangs on a running computer it shows the quiet `idle` look, unless you start a scene. That is on purpose; on a
charger the pattern begins after two seconds.

## 4. With a computer: one garland, and a countdown

Only if you like. All boards hang on one computer, over powered hubs.

```sh
.venv/bin/beacon list                 # are all of them there?
.venv/bin/beacon arrange              # touch them from left to right
.venv/bin/beacon scene chase          # light runs along the desk in that order
.venv/bin/beacon newyear --rehearse   # the whole night in one minute
```

For midnight itself, start this in the evening and leave the window open. The first words keep the computer awake; leave the
lid open as well:

```sh
systemd-inhibit --what=idle:sleep .venv/bin/beacon newyear --at 00:00
```

In the last hour the garland warms up slowly. In the last 15 seconds one board goes out each second. At midnight all burst into
fireworks for some minutes, then gold until the morning. Started late, up to six hours after midnight, the show begins with what
is due then. A board that is pulled out does not disturb the others. Ctrl-C ends the
show, and the boards go back to their own look.

Music and scripts do not take lamps from this show; a scene that you choose by hand does.

This was shown with 15 simulated boards, and the rehearsal with one real board. Do the rehearsal with your real ones before the guests come.

## 5. Power

- Full white takes about 32 mA a board without the brightness limit (measured on one board), 15 boards about 0.5 A.
- Every board asks for up to 100 mA, so a hub **without** its own supply is good for four. Use hubs with a supply, or chargers.
- Some hubs switch their ports off without a computer, and some power banks switch off after a minute or so when so
  little is drawn. A Beacon alone is a very small load. Test yours first; a mode for small devices, often two presses of the
  button, or several Beacons on one power bank can help.

## 6. When something is wrong

| What you see | What to do |
|---|---|
| dark after flashing | unplug it and plug it in again |
| dark on a hub that is connected to a sleeping computer | that is on purpose: a sleeping computer, a dark lamp |
| one colour is missing in the start show | check the solder joints of that LED |
| the lamp does not react to the finger | `beacon config touch_step 20` makes the key more sensitive (40 is the factory value) |
| nothing helps | hold the touch key, plug the board in, keep holding for 5 s: violet grows, two white blinks, dark. It is now in the boot loader: `beacon flash` |
