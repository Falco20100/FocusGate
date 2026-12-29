// FocusGate Bridge: sends the active tab address and title to FocusGate on this PC.
// The server listens on 127.0.0.1 only. Nothing is stored by the extension.
const BRIDGE = "http://127.0.0.1:8765";
const TAB_URL = BRIDGE + "/tab";

async function reportActiveTab() {
  try {
    const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    const tab = tabs && tabs[0];
    if (!tab || !tab.url || !/^https?:\/\//i.test(tab.url)) return;
    await fetch(TAB_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: tab.url, title: tab.title || "" }),
    });
  } catch (error) {
    // FocusGate is not running, or the bridge is off in Privacy & System.
  }
}

let timer = null;
function scheduleReport() {
  clearTimeout(timer);
  timer = setTimeout(reportActiveTab, 250);
}

chrome.tabs.onActivated.addListener(scheduleReport);
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tab && tab.active && (changeInfo.url || changeInfo.title || changeInfo.status === "complete")) {
    scheduleReport();
  }
});
chrome.windows.onFocusChanged.addListener((windowId) => {
  if (windowId !== chrome.windows.WINDOW_ID_NONE) scheduleReport();
});
chrome.alarms.create("fg-report", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "fg-report") reportActiveTab();
});
chrome.runtime.onStartup.addListener(reportActiveTab);
chrome.runtime.onInstalled.addListener(reportActiveTab);
reportActiveTab();
