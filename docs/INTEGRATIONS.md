# Integrations

All of this needs the daemon (`beacon daemon`, or `beacon autostart install` once). What it listens to and how that goes:
`beacon adapters`. Who reports which state: `beacon sources`.

Everything is set in one file, `~/.config/ze-beacon/config.toml`. The daemon reads it again when you save it; with a mistake in it the
old settings stay, and `beacon rules` says where the mistake is. `beacon rules --example` prints a file to begin with.

## Agents

Each session reports one state: `idle working waiting done error`. One lamp shows the most urgent one:
error and waiting for you, then messages, then working, then done, then idle. A tap says "I have seen it".

```toml
[agents]
layout = "session"    # one (default) = one lamp for all; session = a lamp for each; project = a lamp for each folder
on = "desk"           # only these lamps
```

### Claude Code

```sh
beacon hook install claude             # shows the change to ~/.claude/settings.json, keeps a copy, asks
beacon hook install claude --project . # only for this project
beacon hook uninstall claude
```

Or as a plugin, without any change to your settings: `claude --plugin-dir integrations/claude-code-plugin` (needs `beacon` on the PATH).

| Lamp | When |
|---|---|
| idle | the session has started |
| working, one more pulse on the side for each helper | you have sent something, a tool runs |
| waiting | a permission or an answer is needed |
| done | the answer is complete and nothing runs in the background |
| error | the turn ended with an error |

The hook takes 0.06 to 0.08 s, always succeeds, prints nothing and is silent without the daemon. It reads the kind of event, the session, the
folder and the helper's number, and leaves everything else in the event alone. After you press Esc the lamp says "working" until
the next event; the documentation knows no event for that moment that we have tested.

Tested: the real program with these hooks, start of a session, "working", and that a killed session leaves no state. Each other event was
tested with made-up input. Not tested: a whole conversation, the IDE extensions, the desktop app.

### Any other agent or tool

If it can run a command, it can light the lamp:

```sh
beacon run -- aider                                            # working, then done or error
beacon event --source codex --state waiting --ttl 600          # from a hook or a notification setting
```

We ship an adapter only for what we could test. Codex, Gemini CLI, Cursor and others have hooks or notification commands of their own;
put `beacon event` there. **Recipes for them are not tested.**

### Lamps for the agent itself (MCP)

`beacon mcp` gives an agent the tools `list_beacons`, `set_state`, `set_scene` and `notify`:

```sh
claude mcp add beacon -- beacon mcp
```

It cannot flash, save, rename or change settings.

## Rules

```toml
[[rule]]
when = { source = "notification", app = "Telegram" }
show = { scene = "pulse", color = "#2aabee", on = "desk", for = "20s" }

[[rule]]
when = { source = "claude", state = "waiting" }
show = { state = "waiting", on = "desk" }

[[rule]]
when = { source = "notification", app = "Slack", urgency = "low" }
show = { nothing = true }

[quiet]
from = "22:30"
to = "07:30"
level = 5          # brightness in percent, 0 = dark
```

The first rule that fits is taken. `beacon rules --watch` shows events as they come, so you learn their names;
`beacon rules --test source=notification app=Telegram` tells which rule fits.

- **when**: `source app name state urgency sender chat project`. A list means any of them, `*` and `?` stand for anything, capitals do not matter.
  `app` also fits a part of the name.
- **show**: a `scene` or a `state`, with `color color2 speed level n text`; `on` which lamps, `for` how long (20 s), or `nothing = true`.
- **always = true** next to them: also in quiet hours.

In quiet hours and with `beacon dnd 2h` messages are dropped, they do not come later. States of agents and servers still show, in quiet
hours at the low level. A show that you started yourself, the New Year one for example, keeps its light.

## Desktop notifications

Linux. Nothing to switch on: a rule with `source = "notification"` is enough. That covers nearly every messenger and mail program at once,
without a password. "Do not disturb" of GNOME counts (`[notifications] follow_desktop = false` ignores it).

Only the name of the program and the urgency are used. The text travels over the same bus; it is not looked at, kept or logged.

Windows gives notifications only to packaged apps that the user has allowed (`UserNotificationListener`), macOS to nobody. We do no tricks
there; use a bot or the webhook.

## Music

```sh
beacon music                     # bass on the tip, treble on the side
beacon music --mode vu           # all lamps are one level meter
beacon music --mode spectrum     # low tones on the first lamp, high ones on the last
beacon music --mode wave         # the bass runs over the desk
```

It listens to what the computer plays, not to the microphone, and fits itself to the volume. After 8 s of silence the lamps go back to
their look. Linux with PulseAudio or PipeWire (`parec`). Elsewhere, pipe samples in:

```sh
ffmpeg -i song.flac -f s16le -ac 1 -ar 22050 - | beacon music --stdin
```

To let it always listen: `[[program]]` with `run = "music"`.

## Jobs and pipelines

| | |
|---|---|
| `beacon run -- make test` | working, then done or error; passes the exit code on |
| `beacon progress 42` | the tip goes from blue to green |
| `beacon celebrate` | fireworks for a release |
| `beacon timer 25m`, `beacon focus` | time that drains; focus also holds messages back |

GitHub Actions, with the login that `gh` has. A broken branch is red until it is repaired:

```toml
[github]
repos = ["owner/name"]
branch = "main"
```

## Servers and equipment

Anything that can be asked over the network, or by a command. Red until it is well again:

```toml
[[watch]]
name = "shop"
url = "https://example.org/health"      # any answer below 400 is good

[[watch]]
name = "printer"
tcp = "192.168.1.20:9100"
every = "30s"
on = "shelf"

[[watch]]
name = "backup"
command = "find /backup -mtime -1 | grep -q ."     # exit code 0 is good
every = "1h"
```

## This computer

```toml
[laptop]          # battery low and full, mains power in and out, too hot
low = 15
hot = 95

[onair]           # steady red while a program uses the camera or the microphone. Linux
on = "door"

[calendar]        # a soft light before a meeting. Daily and weekly series are understood
files = ["/home/me/work.ics"]
before = "5m"
```

## Chats and mail

Bots with their official interfaces. A bot has an account of its own and sees only what that account sees.

| | What it sees | Section |
|---|---|---|
| Telegram | messages to the bot and in its groups, **not your private chats** | `[telegram]` |
| Slack | channels the app is a member of (Socket Mode, app-level token) | `[slack]` |
| Discord | servers the bot was invited to, messages to the bot | `[discord]` |
| Matrix | rooms of the lamp's own account | `[matrix]`, `server = "https://..."` |
| Mail | one folder, opened for reading only (IMAP IDLE) | `[imap]`, `host user folder` |

```sh
beacon secret set telegram      # asks for the token, puts it into the keyring of the system
```

Without a keyring: the variable `BEACON_TELEGRAM_TOKEN` in the environment of the daemon, and so on. **A token in config.toml is refused.**
All five were tested against stand-in servers on one computer, none with a real account.

## Webhook

Off until you ask for it. Only on 127.0.0.1, with a token:

```toml
[webhook]
port = 8765
```

```sh
beacon secret set webhook --new
curl -H "Authorization: Bearer $TOKEN" -d '{"source": "grafana", "state": "error", "ttl": 600}' http://127.0.0.1:8765/event
```

The body is a state (`source state ttl on`), a scene (`scene color speed on`), or an event with the words that rules know (`{"source": "doorbell"}`). Other words
are not kept.

## MQTT, Home Assistant

```toml
[mqtt]
host = "192.168.1.5"
user = "beacon"       # password: beacon secret set mqtt
```

Each lamp appears in Home Assistant as a light with colour, brightness and effects. `ze-beacon/<serial>/touch` tells `tap double hold`,
`ze-beacon/event` takes the same bodies as the webhook. Tested against a stand-in broker, not with Home Assistant.
