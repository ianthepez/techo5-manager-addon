# TECHO5 Manager

A small Home Assistant add-on that shows all your TECHO5 devices and their settings in one table.
It adds a **TECHO5 Manager** item to the Home Assistant sidebar.

Personal add-on: no support, no issues, no pull requests. See the repository README.

What it does:

- Shows every TECHO5 device (found from the ESPHome integration, manufacturer `TECHO5`) as a column.
- Settings are grouped as in TECHO5's own settings tool (Voice, Microphone, Sound, Light ring, Firmware & system, ...).
- Each setting can be changed in the table for one device.
- Turn on **Apply changes to all devices** and each change is copied to every other device that has that setting.
  Settings that belong to one device only (mute, screen, LED ring, Bluetooth, SSH, setup page, and others) never copy.
- **Copy to others** copies every copyable setting from one device to all the others.
- **Check all for updates** and **Update all** work on every device that has a firmware update.
- Settings that differ between devices are highlighted. **Differences only** hides the rest.
- Read-only values (IP address, Wi-Fi signal, last heard, temperature, and so on) are shown too.

It reads Home Assistant's device and entity lists and calls the normal Home Assistant services
(`switch`, `number`, `select`, `button`, `update`, ...). It uses the add-on's Supervisor token,
so you do not need to make a token yourself.

## Install from the repository (recommended)

1. In Home Assistant go to **Settings → Add-ons → Add-on store**.
2. Click the three dots (top right) → **Repositories**.
3. Paste `https://github.com/<your-username>/<repo-name>` and click **Add**.
4. Open **TECHO5 Manager** in the store, click **Install**, then **Start**.
5. On the add-on page, turn on **Show in sidebar** if it is not already on.
6. Click **TECHO5 Manager** in the sidebar.

The first start builds a small image, so it takes a minute or two. The add-on log shows how many
TECHO5 devices it found.

To ship a change: raise `version` in `config.yaml`, push, then click **Check for updates** in the
add-on store.

## Install from a local copy (alternative)

1. Copy the `techo5-manager` folder to `/addons/` on your Home Assistant machine (Samba share
   `addons`, or `scp -r techo5-manager root@<address>:/addons/` with the SSH add-on).
2. In Home Assistant go to **Settings → Add-ons → Add-on store**, click the three dots →
   **Check for updates**, then reload the page.
3. Under **Local add-ons** open **TECHO5 Manager**, click **Install**, then **Start**.

## Notes

- The device names and settings come from Home Assistant. A device added later shows up within a
  minute (or press **Refresh**).
- "Offline" means every entity of that device is `unavailable` in Home Assistant.
- Numbers and lists only copy to a device when the value is allowed there (in range, option exists).
  Skipped devices are named in the message at the bottom of the page.
- The settings list and copy rules come from TECHO5's `tools/ha/echo_settings.py` (MIT licence).
  See the repository `NOTICE`.
- The add-on does not store anything. It keeps only the device list in memory for 60 seconds.

## Test without Home Assistant

The backend can run on a PC for a quick look:

```bash
HA_URL=http://homeassistant.local:8123 HA_TOKEN=<long-lived token> PORT=8098 python3 app/server.py
```

Then open `http://127.0.0.1:8098/`.
