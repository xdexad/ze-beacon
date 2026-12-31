# Changelog

## 0.3.0

- `beacon pattern`: blinking of your own, up to 20 steps, stored on the board and played without a computer. Three are ready:
  `newyear`, `lights`, `glow`. Needs firmware 0.3.0; settings of older boards are kept.
- The New Year show keeps its lamps when music or a script starts, and a late start joins in.
- Brightness survives flashing during quiet hours, adapters recover from faults, a hanging Lua script ends.

## 0.2.0

- Daemon: many boards at once, plugged and unplugged at any time; groups, order by touch, waves over all boards, the New Year show.
- Agents: Claude Code hooks with an installer and as a plugin, an MCP server, `run timer event progress celebrate focus`.
- Rules, quiet hours, do not disturb, desktop notifications.
- `beacon ui`, the terminal app.
- `beacon music`, `beacon play` for scripts in Python and Lua, nine examples.
- Servers, GitHub Actions, battery, on air, calendar, Telegram, Slack, Discord, Matrix, mail, webhook, MQTT.
- Firmware: the processor clock follows the USB trim, so boards stay in step.

## 0.1.0

First version: the garland.

- Firmware: eight festive scenes and thirteen others, seven states, touch gestures, settings in flash, flash limiter, thermal
  protection, three ways back to the boot loader, text protocol version 1.
- `beacon` for the command line: `list set scene state save name identify config flash sim` and more.
- Simulator that runs the firmware's own code.
