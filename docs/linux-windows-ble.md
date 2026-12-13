# Linux, Raspberry Pi & Windows BLE Setup (Experimental)

Offbeat is developed and primarily verified on **macOS** (CoreBluetooth), but `bleak` is cross-platform and Offbeat supports **Linux (BlueZ)** and **Windows (WinRT)** experimentally.

> [!NOTE]
> Linux and Windows BLE support is experimental and less tested than macOS. Please share firmware/OS reports in GitHub Discussions or Issues.

## Default Database Paths

| Platform | Default `offbeat.db` path | Override |
|---|---|---|
| **macOS** | `~/Library/Application Support/offbeat/offbeat.db` | `--db` or `OFFBEAT_DB` |
| **Linux** | `$XDG_DATA_HOME/offbeat/offbeat.db` (default `~/.local/share/offbeat/offbeat.db`) | `--db` or `OFFBEAT_DB` |
| **Windows** | `%LOCALAPPDATA%\offbeat\offbeat.db` | `--db` or `OFFBEAT_DB` |

## Linux & Raspberry Pi (BlueZ)

### Prerequisites

- Linux with **BlueZ 5.55+** (`bluetoothctl --version`) and D-Bus running (`systemctl status bluetooth`).
- Python 3.10+ and [`uv`](https://docs.astral.sh/uv/getting-started/installation/).
- Your user in the `bluetooth` group so `bleak` can talk to BlueZ over D-Bus without `sudo`:

```bash
sudo usermod -aG bluetooth "$USER"
# log out and back in, then verify:
offbeat doctor
```

### Pairing the Strap with `bluetoothctl`

BlueZ does not always trigger an automatic pairing dialog on GATT subscribe the way macOS does. Pair the strap once via `bluetoothctl`:

1. Turn off Bluetooth on your phone (or quit the WHOOP app).
2. Take the strap off, wait for the green LEDs to turn off, and put it on its charger until it flashes **blue**.
3. Pair and trust it:

```bash
bluetoothctl
> power on
> agent on
> default-agent
> scan on
# wait for WHOOP <ID> (MAC address XX:XX:XX:XX:XX:XX)
> pair XX:XX:XX:XX:XX:XX
> trust XX:XX:XX:XX:XX:XX
> scan off
> quit
```

4. Confirm with Offbeat:

```bash
offbeat status
offbeat sync
```

### Headless Raspberry Pi Auto-Sync

On a Raspberry Pi always-on sync hub, run `offbeat sync --skip-if-locked` on a `systemd` user timer or cron job (e.g. every 30–60 minutes):

```cron
0 * * * * /home/pi/.local/bin/offbeat sync --max-minutes 10 --skip-if-locked >> /home/pi/.local/share/offbeat/sync.log 2>&1
```

## Windows 10 / 11 (WinRT)

### Prerequisites

- Windows 10 (1903+) or Windows 11 with a Bluetooth 4.0+ LE adapter.
- Python 3.10+ and [`uv`](https://docs.astral.sh/uv/getting-started/installation/).

### Pairing the Strap

1. Turn off Bluetooth on your phone (or quit the WHOOP app).
2. Put the strap on its charger until it flashes **blue**.
3. Open **Settings → Bluetooth & devices → Add device → Bluetooth** and pair the WHOOP strap.
4. Run `offbeat doctor` and `offbeat status` in PowerShell or Windows Terminal.

## Troubleshooting

- **`Insufficient Authentication` / `org.bluez.Error.NotAuthorized` / `Access is denied (0x80070005)`**: The strap requires an encrypted (bonded) BLE link. Remove/forget the strap from OS Bluetooth settings (or `bluetoothctl remove <MAC>` on Linux), put it on the charger until it flashes blue, and re-pair.
- **No strap found**: WHOOP 5.0 / MG talks to one device at a time. Ensure Bluetooth is off on your phone and no other process holds the link.
- **`offbeat doctor` shows `platform: warn`**: Expected on Linux and Windows to flag experimental BLE status; it does not block use (exit code remains `0`).
