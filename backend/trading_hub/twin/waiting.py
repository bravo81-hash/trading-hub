"""The page of the computer that waits, on the hub's own port, so his button and bookmarks work on either computer."""
from __future__ import annotations

import json

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from trading_hub import config
from trading_hub.core import security

from . import link
from .waiter import Waiter

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Trading Hub</title><style>
:root{color-scheme:light dark;--bg:#efece6;--card:#faf8f4;--line:#d8d3c8;--text:#26241f;--dim:#6b665b;--blue:#2a62b8;--amber:#8a5a00}
@media(prefers-color-scheme:dark){:root{--bg:#0f1319;--card:#171d26;--line:#2a3341;--text:#e6eaf0;--dim:#93a0b2;--blue:#6ea8fe;--amber:#e0a94a}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--text);font:15px/1.5 Inter,"Segoe UI",system-ui,sans-serif;padding:20px}
main{width:min(560px,100%);background:var(--card);border:1px solid var(--line);border-radius:12px;padding:26px 28px}
.two{display:flex;align-items:center;gap:12px;margin-bottom:18px}.pc{flex:1;border:1px solid var(--line);border-radius:10px;padding:12px 14px}.pc.on{border-color:var(--blue);box-shadow:0 0 0 1px var(--blue)}
.pc b{display:block}.pc span{color:var(--dim);font-size:13px}.pc.on span{color:var(--blue)}.arrow{color:var(--dim);font-size:20px}
h1{font-size:19px;margin:0 0 6px}p{margin:0 0 10px}.dim{color:var(--dim);font-size:13.5px}.warn{color:var(--amber)}
.row{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0 4px}button,a.b{font:inherit;padding:9px 14px;border-radius:8px;border:1px solid var(--line);background:transparent;color:inherit;cursor:pointer;text-decoration:none}
.main{background:var(--blue)!important;color:var(--card)!important;border-color:var(--blue)!important}button:disabled{opacity:.5;cursor:default}[hidden]{display:none!important}
</style></head><body><main>
<div class="two"><div class="pc on"><b id="hub"></b><span>runs the hub</span></div><div class="arrow" aria-hidden="true">→</div><div class="pc"><b id="me"></b><span id="copy"></span></div></div>
<h1 id="head"></h1><p id="say" role="status"></p><p id="err" class="warn" hidden></p>
<div class="row"><a class="b main" id="open" hidden>Open it</a><button id="take"></button><button id="anyway" hidden></button></div>
<p class="dim" id="note"></p>
</main><script>
const TOKEN=__TOKEN__,$=(i)=>document.getElementById(i),show=(e,on)=>{e.hidden=!on};
let last=null,went=false;
const the=(n)=>/^(mac|pc|laptop|desktop)$/i.test(n)?"the "+n:n;
const when=(t)=>t?new Date(t).toLocaleString([], {weekday:"short",hour:"numeric",minute:"2-digit"}):null;
const post=(anyway)=>{went=true;$("take").disabled=$("anyway").disabled=true;fetch("/api/twin/take",{method:"POST",headers:{"Content-Type":"application/json","X-Hub-Token":TOKEN},body:JSON.stringify({anyway})})
 .then(async(r)=>{if(!r.ok)throw new Error((await r.json()).detail)}).catch((e)=>{$("err").textContent=e.message;show($("err"),true);went=false}).finally(look)};
$("take").onclick=()=>{if(confirm("Move the hub to this computer? Orders you staged but have not transmitted are removed by TWS: transmit or cancel them first."))post(false)};
$("anyway").onclick=()=>{if(confirm("Start the hub here without waiting for the other computer? Only do this when that one is really off. What you did there after this copy was made is not in it."))post(true)};
function draw(d){last=d;const hub=d.hub?the(d.hub):"the other computer",me=the(d.name);
 $("hub").textContent=d.hub||"The other computer";$("me").textContent=d.name;$("copy").textContent=d.had?"had the hub last":d.copy?"has a copy of "+when(d.copy):"has no copy yet";
 $("head").textContent=d.taking?"Starting the hub on "+me:d.error?"Can't ask where the hub runs":"The hub runs on "+hub;
 $("say").textContent=d.taking?"This page opens it by itself.":d.error?"GitHub doesn't answer, so this computer waits. It takes over by itself once it knows "+hub+" is off.":d.asked?d.say[0].toUpperCase()+d.say.slice(1)+". This page opens the hub by itself.":"This computer keeps a copy and takes over by itself about "+d.after+" minutes after "+hub+" goes off.";
 const e=d.error||d.problem;show($("err"),!!e);if(e)$("err").textContent=e;
 const o=$("open");show(o,!!d.peer&&!d.taking);if(d.peer){o.href=d.peer+"today";o.textContent="Open it on "+hub}
 const t=$("take"),a=$("anyway");t.textContent="Use it on "+me+" instead";t.disabled=d.taking||d.asked||went||!d.copy;show(t,!d.error&&!d.taking);
 a.textContent="Start it here anyway";a.disabled=went&&!d.slow&&!d.error;show(a,!d.taking&&(d.slow||!!d.error)&&d.can);
 $("note").textContent=d.taking?"":"The hub runs on one computer at a time, so your orders and plans can never be in two places."}
function look(){fetch("/api/twin").then(async(r)=>{const d=await r.json();if(d.waiting)draw(d);else location.href="/today"}).catch(()=>{if(last)$("say").textContent="One moment, the hub is starting. This page opens it by itself."})}
look();setInterval(look,3000);
</script></body></html>"""


def make(w: Waiter) -> FastAPI:
    app = FastAPI(title="trading-hub, waiting", docs_url=None, redoc_url=None, openapi_url=None)
    security.allow_private(config.load_settings())

    @app.middleware("http")
    async def mine_only(request: Request, call_next):
        if not security.request_ok(request):
            return JSONResponse({"detail": "host not allowed"}, status_code=403)
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "app": "trading-hub", "waiting": True}

    @app.get("/api/twin")
    def view() -> dict:
        return w.view()

    @app.post("/api/twin/take", dependencies=[Depends(security.require_token)])
    def take(body: dict) -> dict:
        try:
            if body.get("anyway"):
                w.anyway.set()
                w.wake.set()
            else:
                w.ask()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, link.why(e)) from e
        return w.view()

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    def elsewhere(rest: str) -> JSONResponse:
        return JSONResponse({"detail": "The hub isn't running on this computer now", "waiting": True}, status_code=503)

    @app.get("/{rest:path}")
    def page(rest: str) -> HTMLResponse:
        return HTMLResponse(PAGE.replace("__TOKEN__", json.dumps(security.TOKEN)), headers={"Cache-Control": "no-store"})
    return app
