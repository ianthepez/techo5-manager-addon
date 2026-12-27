# Personal TECHO5 Add-ons

A Home Assistant add-on repository I keep for my own Echo Dots. I do not offer support, and I do not
accept issues or pull requests. Issues are turned off. If you find this useful, you are welcome to
read it or copy it under its licence, but please do not expect changes or answers from me.

## Add-ons

- **TECHO5 Manager** (`techo5-manager/`): shows all my TECHO5 devices and their settings in one table
  and changes settings on several devices at once. See [techo5-manager/README.md](techo5-manager/README.md).

## Install from this repository

1. In Home Assistant go to **Settings → Add-ons → Add-on store**.
2. Click the three dots (top right) → **Repositories**.
3. Paste `https://github.com/<your-username>/<repo-name>` and click **Add**.
4. Open **TECHO5 Manager** in the store, click **Install**, then **Start**.
5. On the add-on page, turn on **Show in sidebar** if it is not already on.

To update after a change: raise `version` in `techo5-manager/config.yaml`, push, then click
**Check for updates** in the add-on store.

## Credit

The settings list and copy rules in `techo5-manager/app/catalog.py` come from TECHO5
(<https://github.com/HuskerMinion/techo5>), file `tools/ha/echo_settings.py`, MIT licence,
Copyright (c) 2026 TECHO5 contributors. TECHO5 Manager is unofficial and is not made or endorsed by
the TECHO5 project. See [NOTICE](NOTICE).

## Licence

MIT. See [LICENSE](LICENSE). The included TECHO5 code is also MIT; see [NOTICE](NOTICE).
