// Runs before the Desk page's own code when the page is shown inside Hub Phone. The page asks the hub for
// /api/... (VIX gates, daily bars, IV, open trades); here those answers come from the phone's last copy of the hub,
// because the PC may be off. Twelve Data and other outside feeds still go to the internet as usual (live).
(function () {
  var parentData = function () {
    try { return window.parent !== window && window.parent.__hubDesk ? window.parent.__hubDesk() : null; } catch (e) { return null; }
  };
  var reply = function (status, body) {
    return Promise.resolve(new Response(JSON.stringify(body), { status: status, headers: { "Content-Type": "application/json" } }));
  };
  var hubLike = function (u) {
    return u.pathname.indexOf("/api/") === 0 && (u.origin === location.origin || /^(127\.0\.0\.1|localhost)$/.test(u.hostname));
  };
  var lookup = function (d, u) {
    var key = u.pathname + u.search;
    if (key in d) return d[key];
    if (u.pathname === "/api/market/ohlcv") {
      var sym = (u.searchParams.get("symbol") || "").toUpperCase(), n = +(u.searchParams.get("count") || 0);
      var hit = Object.keys(d).filter(function (k) { return k.indexOf("/api/market/ohlcv?symbol=" + sym + "&") === 0; })[0];
      if (!hit) return undefined;
      var v = JSON.parse(JSON.stringify(d[hit]));
      if (n > 0 && v.bars) Object.keys(v.bars).forEach(function (k) { if (Array.isArray(v.bars[k])) v.bars[k] = v.bars[k].slice(-n); });
      return v;
    }
    if (u.pathname === "/api/stocks/iv" && u.searchParams.get("ticker")) {
      return d["/api/stocks/iv?ticker=" + u.searchParams.get("ticker").toUpperCase()];
    }
    return undefined;
  };
  var realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var u;
    try { u = new URL(typeof input === "string" ? input : input.url, location.href); } catch (e) { return realFetch(input, init); }
    if (!hubLike(u)) return realFetch(input, init);
    var d = parentData();
    if (!d) return reply(503, { missing: "Open the Desk from Hub Phone to use the PC's copy." });
    var v = lookup(d, u);
    return v === undefined ? reply(404, { missing: "Not in the phone copy of the hub" }) : reply(200, v);
  };
  // Links to the PC's other hub pages don't exist on the phone.
  document.addEventListener("DOMContentLoaded", function () {
    var s = document.createElement("style");
    s.textContent = ".hub-ws-nav{display:none!important}";
    document.head.appendChild(s);
    var hub = document.getElementById("pl-hub-url");
    if (hub) { hub.value = ""; hub.title = "On the phone the hub's answers come from its last copy"; }
  });
})();
