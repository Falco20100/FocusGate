// Local block page. Reads the reason from the address and closes only this tab on request.
(function () {
  const params = new URLSearchParams(window.location.search);
  const site = params.get("site") || "";
  const reason = params.get("reason") || "This site is blocked by FocusGate.";
  const minutes = Number(params.get("minutes") || "0");
  document.getElementById("site").textContent = site;
  document.getElementById("reason").textContent = reason;
  if (minutes > 0) {
    document.getElementById("until").textContent =
      "Cooling-off block: about " + minutes + " minute" + (minutes === 1 ? "" : "s") + " left. Each new visit is blocked again.";
  }
  document.getElementById("closeTab").addEventListener("click", () => window.close());
})();
