// FocusGate Bridge: sends the active tab address and title to FocusGate on this PC.
// The server listens on 127.0.0.1 only. Nothing is stored by the extension.
// FocusGate answers with action "block" for blocked sites and cooling-off blocks:
// the tab then shows a local FocusGate block page. Study tabs are not touched.
// Works in Chrome/Edge (chrome API) and Firefox (browser API).
const api = globalThis.browser || globalThis.chrome;
const BRIDGE = "http://127.0.0.1:8765";
const TAB_URL = BRIDGE + "/tab";
let blocking = false;

function blockPageUrl(reason, site, untilS) {
  const params = new URLSearchParams();
  params.set("reason", reason || "This site is blocked by FocusGate.");
  if (site) params.set("site", site);
  const minutes = untilS ? Math.max(1, Math.ceil(Number(untilS) / 60)) : 0;
  if (minutes) params.set("minutes", String(minutes));
  return api.runtime.getURL("block.html") + "?" + params.toString();
}

async function reportActiveTab() {
  try {
    const tabs = await api.tabs.query({ active: true, lastFocusedWindow: true });
    const tab = tabs && tabs[0];
    if (!tab || !tab.url || !/^https?:\/\//i.test(tab.url)) return;
    const response = await fetch(TAB_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: tab.url, title: tab.title || "" }),
    });
    if (!response.ok) return;
    const verdict = await response.json();
    if (verdict && verdict.action === "block" && !blocking) {
      blocking = true;
      try {
        await api.tabs.update(tab.id, {
          url: blockPageUrl(verdict.reason, verdict.site, verdict.until_s),
        });
      } finally {
        blocking = false;
      }
    }
  } catch (error) {
    // FocusGate is not running, or the bridge is off in Privacy & System.
  }
}

let timer = null;
function scheduleReport() {
  clearTimeout(timer);
  timer = setTimeout(reportActiveTab, 250);
}

api.tabs.onActivated.addListener(scheduleReport);
api.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tab && tab.active && (changeInfo.url || changeInfo.title || changeInfo.status === "complete")) {
    scheduleReport();
  }
});
api.windows.onFocusChanged.addListener((windowId) => {
  if (windowId !== api.windows.WINDOW_ID_NONE) scheduleReport();
});
api.alarms.create("fg-report", { periodInMinutes: 0.5 });
api.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "fg-report") reportActiveTab();
});
api.runtime.onStartup.addListener(reportActiveTab);
api.runtime.onInstalled.addListener(reportActiveTab);
reportActiveTab();
