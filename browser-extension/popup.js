// FocusGate Bridge popup: connection check and a manual "send now" button.
const api = globalThis.browser || globalThis.chrome;
const statusBox = document.getElementById("status");

async function checkBridge() {
  statusBox.className = "";
  statusBox.textContent = "Checking FocusGate...";
  try {
    const response = await fetch("http://127.0.0.1:8765/ping");
    const data = await response.json();
    if (data && data.ok) {
      statusBox.className = "ok";
      statusBox.textContent = "Connected to FocusGate on this PC.";
      return;
    }
    throw new Error("bad reply");
  } catch (error) {
    statusBox.className = "bad";
    statusBox.textContent =
      "FocusGate is not reachable. Start FocusGate, and check that the browser bridge is on in Privacy & System.";
  }
}

async function sendNow() {
  try {
    const tabs = await api.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    if (!tab || !tab.url || !/^https?:\/\//i.test(tab.url)) {
      statusBox.className = "";
      statusBox.textContent = "This tab has no web address to send.";
      return;
    }
    await fetch("http://127.0.0.1:8765/tab", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: tab.url, title: tab.title || "" }),
    });
    statusBox.className = "ok";
    statusBox.textContent = "Sent: " + tab.url.slice(0, 90);
  } catch (error) {
    statusBox.className = "bad";
    statusBox.textContent = "Could not send. Is FocusGate running with the bridge on?";
  }
}

document.getElementById("send").addEventListener("click", sendNow);
checkBridge();
