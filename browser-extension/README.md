# FocusGate Bridge (browser extension)

This small extension tells FocusGate on your PC the address and title of the active
tab. FocusGate then matches blocked title words against the real address too, and the
AI prompt gets a line `Active browser page: ...`.

New in 1.1.0: FocusGate answers each report. If the site is on your blocked sites
list, or it is in a cooling-off block (friction ladder), the extension shows a local
block page in that tab only. Your other tabs stay open. The block page has a
"Close this tab" button.

- It works in Chrome, Edge and other Chromium browsers (Manifest V3).
- It talks only to `http://127.0.0.1:8765` (your own PC). Nothing goes to the internet.
- It stores nothing. FocusGate keeps only the newest report in memory.

## Install (Chrome or Edge)

1. Start FocusGate (the bridge is on by default; check **Privacy & System**).
2. Open `chrome://extensions` (Chrome) or `edge://extensions` (Edge).
3. Turn on **Developer mode**.
4. Press **Load unpacked** and select this `browser-extension` folder.
5. Pin **FocusGate Bridge** to the toolbar. Open its popup to see the connection status.

If the bridge port 8765 is already used by another app, change the port in
`config.json` (`system.browser_bridge_port`), then update `BRIDGE` in
`background.js` and the `host_permissions` entry in `manifest.json` to match.

## Files

- `manifest.json`: extension permissions (tabs, alarms, localhost bridge).
- `background.js`: sends the active tab on tab switch, page change, window focus,
  every 30 seconds, and at browser start.
- `popup.html`, `popup.js`: connection check and "Send current tab now".
- `block.html`, `block.js`: local block page for blocked sites and cooling-off blocks.
- `icons/`: toolbar icons.
