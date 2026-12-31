# Third-party components

Nothing of this is copied into the repository. `firmware/fetch_deps.sh` downloads the firmware parts with fixed checksums; `pip`
installs the Python parts.

## In the firmware image

| Component | Version | Licence |
|---|---|---|
| [TinyUSB](https://github.com/hathach/tinyusb) | 0.21.0 | MIT |
| [cmsis-device-c0](https://github.com/STMicroelectronics/cmsis-device-c0), ST device headers and start-up code | 1.4.1 | Apache-2.0 |
| [cmsis-core](https://github.com/STMicroelectronics/cmsis-core), Arm CMSIS core headers | 5.9.0 | Apache-2.0 |
| newlib-nano and libgcc of the Arm GNU toolchain | of the compiler | BSD-style; GPL-3.0 with the GCC runtime library exception |

## On the computer

| Component | Used for | Licence |
|---|---|---|
| [pyserial](https://github.com/pyserial/pyserial) | serial ports | BSD-3-Clause |
| [tomli](https://github.com/hukkin/tomli) (Python 3.10 only) | configuration | MIT |
| [textual](https://github.com/Textualize/textual), optional | `beacon ui` | MIT |
| [jeepney](https://gitlab.com/takluyver/jeepney), optional | desktop notifications | MIT |
| [paho-mqtt](https://github.com/eclipse-paho/paho.mqtt.python), optional | MQTT | EPL-2.0 or EDL-1.0 (BSD-3-Clause) |
| [lupa](https://github.com/scoder/lupa) with Lua, optional | Lua scripts | MIT |
| [numpy](https://github.com/numpy/numpy), optional | `beacon music` | BSD-3-Clause |
| [keyring](https://github.com/jaraco/keyring), optional | tokens in the keyring of the system | MIT |
| [websockets](https://github.com/python-websockets/websockets), optional | Slack, Discord | BSD-3-Clause |
| [dfu-util](https://dfu-util.sourceforge.net/), a separate program | flashing | GPL-2.0 |
