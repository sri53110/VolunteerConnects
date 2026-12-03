/* Live updates by polling /live/shifts/ every 4 seconds.
   - Sends the last seen version; server answers "unchanged" cheaply.
   - On change, swaps in server-rendered HTML (all permission checks stay on the server).
   - After 2 failed polls the page shows a visible "Disconnected - showing data from HH:MM:SS" state. */
(function () {
  var region = document.getElementById("live-region");
  if (!region) return;
  var pill = document.getElementById("live-status");
  var label = document.getElementById("live-label");
  var lastEl = document.getElementById("last-update");
  var version = region.dataset.version;
  var failures = 0;
  var INTERVAL = 4000;

  function stamp(date) {
    return date.toLocaleTimeString([], { hour12: false });
  }

  function setState(state) {
    pill.classList.toggle("live", state === "live");
    pill.classList.toggle("stale", state === "stale");
    label.textContent = state === "live" ? "Live" : "Disconnected – showing last data";
  }

  function poll() {
    var params = new URLSearchParams(window.location.search);
    params.set("since", version);
    fetch(region.dataset.url + "?" + params.toString(), {
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
    })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json(); // a login redirect returns HTML and throws here -> stale state
      })
      .then(function (data) {
        if (data.changed) {
          version = String(data.version);
          region.innerHTML = data.html;
          region.classList.remove("flash");
          void region.offsetWidth;
          region.classList.add("flash");
        }
        failures = 0;
        lastEl.textContent = data.server_time || stamp(new Date());
        setState("live");
      })
      .catch(function () {
        failures += 1;
        if (failures >= 2) setState("stale");
      });
  }

  setInterval(poll, INTERVAL);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) poll();
  });
})();
