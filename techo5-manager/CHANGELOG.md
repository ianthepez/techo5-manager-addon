# Changelog

## 1.0.3

- Fix: device columns did not line up between sections. Every table now uses the same fixed column widths.

## 1.0.2

- Fix: offline devices showed as online. A device is online only when at least half of its entities are available.
- Offline devices now show `offline` in every cell, and apply-to-all skips them.

## 1.0.1

- Fix: the add-on stopped at start because it did not get the Supervisor token. It now starts through `with-contenv`.
- Add a start-up log line that says if the Supervisor token was found.

## 1.0.0

- First release. See and change the settings of all TECHO5 devices in one panel.
