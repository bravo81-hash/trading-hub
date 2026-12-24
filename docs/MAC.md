# One hub on the Mac Mini, opened from the trading PC

Bhavik's choice, 24 Dec 2026. One hub and one database, on the Mac, running all the time. The trading PC opens it in the browser. There is one IBKR login, so only one TWS is logged in at a time, and the hub uses that one.

| | Trading PC is on | Trading PC is off |
|---|---|---|
| TWS is logged in on | the PC | the Mac |
| The hub runs on | the Mac | the Mac |
| The hub reads from, and stages into | TWS on the PC | TWS on the Mac |
| He looks at it | in the PC's browser | through remote access, or on the phone |

When he logs in on the PC, IBKR ends the Mac's login. The hub notices and moves over by itself, within about two minutes. After trading he logs the Mac's TWS in again. Orders staged but not transmitted stay in the TWS they were sent to, and TWS removes them when the hub moves, so transmit or cancel them before you change computers.

## What protects it

- The hub listens on 127.0.0.1 only, on the Mac as on the PC. Nothing on the home network or the internet can reach it.
- Tailscale (a private link between his own devices) passes requests on, and says whose device asked. The hub answers only for the login in `app.private_users`.
- TWS on the PC keeps "Allow connections from localhost only". Tailscale hands the Mac's connection over on the PC itself.
- Never use `tailscale funnel` for the hub: that is the public internet.

## Setting it up

Nothing on the PC changes until step 6.

1. **Both computers:** install [Tailscale](https://tailscale.com/download) and log in with the same account. In its admin page under DNS, switch on MagicDNS and HTTPS certificates.
2. **Mac:** install TWS, Python 3.12 and Node.js (LTS). In TWS: API → Settings → Enable ActiveX and Socket Clients, port 7496, "Read-Only API" off if you stage from it.
3. **Mac:** `git clone https://github.com/bravo81-hash/trading-hub ~/trading-hub`. Not in Downloads, Documents or Desktop: macOS keeps background programs out of those.
4. **PC:** `python -m trading_hub move out hub.move`, and carry the file to the Mac. **Mac:** after `launcher/mac/install.sh --no-start`, in `backend`: `.venv/bin/python -m trading_hub move in <file>`. Delete the file on both. It lists settings that still name a Windows folder.
5. **Mac:** add to `settings.local.yaml`, then run `launcher/mac/install.sh`:

   ```yaml
   app:
     private_names: [<mac>.<tailnet>.ts.net]
     private_users: [<the Tailscale login>]
   tws:
     places:                       # best first
       - {name: Trading PC, host: <pc>.<tailnet>.ts.net, port: 17496, mode: live}
       - {name: Mac, host: 127.0.0.1, port: 7496}
   ```

   Then `tailscale serve --bg 8800`.
6. **PC, on the day he moves:** switch the phone copy off in System → Phone (only one hub may send it), close the PC's hub and staging, run `tailscale serve --bg --tcp 17496 tcp://127.0.0.1:7496` (with `localhost` TWS asked him to accept each connection), check that 127.0.0.1 is under Trusted IPs in TWS's API settings, and put `https://<mac>.<tailnet>.ts.net` in `launcher/mac-hub.txt`. The desktop button and the launcher now open the Mac's hub, and each new ONE report in Downloads or Documents is sent to it within a minute.

**Going back:** delete `launcher/mac-hub.txt` on the PC and stop the Mac's hub with `launcher/mac/uninstall.sh`. The PC's own hub is still there, with its data from the day of the move. Two hubs never run on the same TWS: both use client IDs 50 and 77, and TWS refuses the second.

## Keeping it going

- `git pull` and `launcher/mac/install.sh` bring it up to date. `launcher/mac/restart.sh hub` restarts the hub alone and leaves staged orders in TWS.
- The hub starts when the Mac logs in: in System Settings, set the Mac to log in by itself and to start up after a power failure.
- TWS restarts itself every day and asks for a login about once a week.
- Logs: `data/hub.log`, `data/staging.log`.

## Checked and not checked

The tests and the installer run on a real Mac in the automatic checks. Tried on his own computers on 24 Dec 2026 with an empty hub and staging off: the page opened on the PC over the private link, and other logins, made-up names and a faked login were refused; the hub read the PC's TWS, followed his login to the Mac and back by itself, and read all positions each time. It was without TWS for 2:45 and 2:08 minutes, part of it BUG-87, fixed since. TWS said only error 1100 when its login went.

Not checked until the move: staging into the PC's TWS from the Mac, ONE's report sent by the launcher, and the move of the real data.
