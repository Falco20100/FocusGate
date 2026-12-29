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

## Install in Firefox

Firefox does not run the Chrome service-worker background, so use the Firefox
package. Build it once from the repository root:

```
python scripts/build_extension.py
```

This writes `dist/extensions/browser-extension-firefox/`,
`dist/extensions/FocusGate-Bridge-1.1.2-firefox.xpi` and a `.zip` with the same
content, using a Firefox manifest (`background.scripts` and an add-on id). The
extension scripts use `browser.*` in Firefox and `chrome.*` in Chrome/Edge.

From a GitHub release, download `FocusGate-Bridge-1.1.2-firefox.zip` (not the
`.xpi` link). Firefox blocks a direct click on an unsigned `.xpi`: it shows
"Firefox has prevented this site from installing an unverified add-on". If you
already downloaded the `.xpi` another way (right-click the link -> **Save Link
As...**), it works the same after you unzip it or select it directly in step 4.

1. Start FocusGate.
2. Unzip the Firefox package to a folder (for example `FocusGate-Bridge`).
3. Open `about:debugging#/runtime/this-firefox` in Firefox.
4. Press **Load Temporary Add-on...** and choose `manifest.json` inside that
   folder (or the saved `.xpi` file).
5. Open a test page. Blocked sites and cooling-off blocks show the FocusGate
   block page in that tab.

A temporary add-on stays loaded until Firefox closes. A permanent Firefox install
needs the package signed on addons.mozilla.org.

If the bridge port 8765 is already used by another app, change the port in
`config.json` (`system.browser_bridge_port`), then update `BRIDGE` in
`background.js` and the `host_permissions` entry in `manifest.json` to match.

## Files

- `manifest.json`: extension permissions (tabs, alarms, localhost bridge).
- `background.js`: sends the active tab on tab switch, page change, window focus,
  every 30 seconds, and at browser start.
- `popup.html`, `popup.js`: connection check and "Send current tab now".
- `block.html`, `block.js`: local block page for blocked sites and cooling-off blocks.
- `scripts/build_extension.py`: builds the Chromium copy and zip, and the Firefox folder + `.xpi` + `.zip`.
- `icons/`: toolbar icons.
