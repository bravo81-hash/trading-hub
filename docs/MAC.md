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
- The one opening that has no login of its own is port 17496 on the PC, which hands a connection to TWS as if it came from the PC. The rule below lets only the Mac use it, and is set before the port is opened. Close the port when it isn't needed.
- Never use `tailscale funnel` for the hub: that is the public internet.

### The Tailscale rule

Set this first, on two devices as on three: a device that joins later then gets nothing until it is named here. In the Tailscale admin page under Access controls. Rules there only allow, so the one that lets everything through (`"src": ["*"], "dst": ["*"], "ip": ["*"]`) has to go. These two take its place: the Mac reaches TWS on the PC, the PC reaches the hub on the Mac, and nothing else is open. Each computer has two addresses, so each has two names. Leave the other parts of the page as they are.

```json
"hosts": {"pc": "<PC's 100.x address>", "pc6": "<PC's fd7a: address>", "mac": "<Mac's 100.x address>", "mac6": "<Mac's fd7a: address>"},
"grants": [
  {"src": ["mac", "mac6"], "dst": ["pc", "pc6"], "ip": ["tcp:17496"]},
  {"src": ["pc", "pc6"], "dst": ["mac", "mac6"], "ip": ["tcp:443"]}
],
"tests": [
  {"src": "mac", "accept": ["pc:17496"], "deny": ["pc:7496", "pc:3389"]},
  {"src": "pc", "accept": ["mac:443"], "deny": ["mac:7496", "mac:8800", "mac:22"]}
]
```

Tailscale runs the tests each time the page is saved, and refuses a rule that fails them. A phone that should open the hub is added to `hosts` and to the `src` of the second rule only, with a test that denies it `pc:17496`.

Check it from the devices too, in PowerShell on the PC: `Test-NetConnection <mac>.<tailnet>.ts.net -Port 7496` must fail, and 443 must work once the hub is up. From a phone or any later device, the PC's port 17496 must not answer.

## Setting it up

Nothing on the PC changes until step 6.

1. **Both computers:** install [Tailscale](https://tailscale.com/download) and log in with the same account. In its admin page under DNS, switch on MagicDNS and HTTPS certificates. Under Access controls, set the rule above and save it: the steps below open the links it guards.
2. **Mac:** install TWS, Python 3.12 and Node.js (LTS). In TWS: API → Settings → Enable ActiveX and Socket Clients, port 7496, "Allow connections from localhost only" on, "Read-Only API" off if you stage from it. If ONE runs in a Windows machine on this Mac, "localhost only" must be off: put 127.0.0.1 and that machine's address under Trusted IPs instead, and nothing else.
3. **Mac:** `git clone https://github.com/bravo81-hash/trading-hub ~/trading-hub`. Not in Downloads, Documents or Desktop: macOS keeps background programs out of those.
4. **PC:** `python -m trading_hub move out hub.move` (press Enter at the passphrase for a made-up one, and note it), and carry the file to the Mac. **Mac:** after `launcher/mac/install.sh --no-start`, in `backend`: `.venv/bin/python -m trading_hub move in <file>`. Delete the file on both. ONE's newest reports go along. It lists settings that still name a Windows folder: `pnl.seed_od_db` and `pnl.seed_tm_nav_history` can go, both were read once and are in the database.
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
6. **PC, on the day he moves:** switch the phone copy off in System → Phone (only one hub may send it), close the PC's hub and staging, check that the Tailscale rule above is saved (never open this port without it), run `tailscale serve --bg --tcp 17496 tcp://127.0.0.1:7496` (with `localhost` TWS asked him to accept each connection), check that 127.0.0.1 is under Trusted IPs in TWS's API settings, and put `https://<mac>.<tailnet>.ts.net` in `launcher/mac-hub.txt`. The desktop button and the launcher now open the Mac's hub, and each new ONE report in Downloads or Documents is sent to it within a minute.

**Going back:** delete `launcher/mac-hub.txt` on the PC and close its port with `tailscale serve --tcp=17496 off`. On the Mac, `launcher/mac/uninstall.sh` stops the hub, closes its link and says what is still open. `tailscale serve status` must then be empty on both. The PC's own hub is still there, with its data from the day of the move. Two hubs never run on the same TWS: both use client IDs 50 and 77, and TWS refuses the second.

## On either computer (N21)

He asked on 30 Dec 2026 for the hub to work on the PC or the Mac, at home or away, with either one off. One of them runs the hub, the other waits with a copy. Until the two are linked, everything above stays as it is.

**Linking them**, once, with both on, the same version on both and the hub running on the Mac:

1. Mac: System → Computers → "Turn it on" (name: Mac). The first copy goes out within a minute.
2. PC, in `backend`, hub and staging closed: `.venv\Scripts\python -m trading_hub twin join https://<mac>.<tailnet>.ts.net --name PC`. It fetches the key over the private link.
3. PC: press the Trading Hub button. It opens the Mac's hub, and the PC's own program waits in the background.
4. Try it outside market hours: "Move it to the PC", look, and move it back.

What the PC held from before the link is kept in `data/left-behind`.

| | What happens |
|---|---|
| Both on | The Mac runs the hub, the PC opens it and keeps a copy: what he typed within about 15 seconds, the rest within 5 minutes |
| The Mac goes off | The PC takes over by itself after about 4 minutes. "Use it on the PC instead" on its page is faster while the Mac is still on |
| The PC was off, the Mac goes off, then the PC comes on away from home | The PC fetches the Mac's last copy from GitHub and takes over by itself, within about a minute. It needs internet, not the Mac |
| The PC has the hub and goes off, or loses its internet | The Mac takes over by itself after about half an hour, so a bad connection on the road does not take the hub away in the middle of a session. "Use it on the Mac instead" is quicker |
| The Mac comes back | It fetches the newest copy and waits. "Move it to the Mac" gives it the hub |
| No internet | The running hub keeps running, but sends no new orders once the other one may have started: after 2.5 minutes on the Mac, 25 on the PC. Stage says so and has a button for when the other one is off. That button counts for two hours, then it asks again. One that starts without internet tries for a minute, and starts by itself only if it had the hub until just before. The waiting one doesn't guess: "Start it here anyway" is his word that the other is off |
| ONE's import files | Saved in Downloads → "ONE imports" on the computer that runs the hub. While the Mac has it, the PC fetches them into its own folder within a minute or two |
| Staging | Runs beside the hub, on either computer. It ends within seconds when the hub moves, so two never send orders. A computer that can't ask GitHub stops sending before the other one starts |

**What can't be promised**

- A sudden power cut or a lost connection: what was typed in the last moments may not have gone out. It stays on that computer in `data/left-behind`, and System → Computers names it when that computer is back. It is not merged by itself.
- TWS removes staged orders that were not transmitted when the hub moves. A ticket on its way is marked failed, never sent again by itself.
- The last stock scan and its price bars go along since 31 Dec 2026 (N22), about three minutes after the scan (53 MB). A move in those minutes, or a slow line, leaves it behind: the ideas then show their older time, and Find ideas makes them again. System > Computers says which scan the other computer has.
- The Mac needs its password after a restart, and ONE's trade details come from the PC.

**Undoing it:** first move the hub to the Mac. Close the PC's waiting program and delete `data/twin.json` there, then delete it on the Mac and run `launcher/mac/restart.sh hub`. The other way round the Mac would start a second hub by itself.

## Keeping it going

- **The button:** `launcher/mac/button.sh --dock` makes "Trading Hub" in your own Applications folder and puts it in the Dock (`install.sh` makes it too, without the Dock). It opens the hub's page on the Mac, and starts the hub and staging first if they are off. What already runs is left alone, so staged orders stay in TWS. If the hub hangs, it offers to restart the hub alone.
- `git pull` and `launcher/mac/install.sh` bring it up to date. `launcher/mac/restart.sh hub` restarts the hub alone and leaves staged orders in TWS.
- The hub starts when the Mac logs in: in System Settings, set the Mac to log in by itself and to start up after a power failure.
- A device's Tailscale login runs out after some months, and the link then stops until he logs in again: on Tailscale's Machines page, "Disable key expiry" stops that. The price: a stolen computer keeps its place on the network until he removes it on that page. For the Mac, which has to run without him, that is worth it; leave the PC as it is.
- TWS restarts itself every day and asks for a login about once a week.
- The hub reads everything by itself before his last hour (N22), ready by an hour before the close. For that TWS has to be logged in on the Mac while he sleeps. If it wasn't, the hub and the phone say so, and it starts as soon as TWS is there.
- Logs: `data/hub.log`, `data/staging.log`.

## Checked and not checked

The tests and the installer run on a real Mac in the automatic checks. Tried on his own computers on 24 Dec 2026 with an empty hub and staging off: the page opened on the PC over the private link, and other logins, made-up names and a faked login were refused; the hub read the PC's TWS, followed his login to the Mac and back by itself, and read all positions each time. It was without TWS for 2:45 and 2:08 minutes, part of it BUG-87, fixed since. TWS said only error 1100 when its login went.

Rehearsed on 29 Dec 2026 with a copy of his real data in a folder of its own (`TRADING_HUB_ROOT`), staging and phone copy off: the data arrived whole, the hub was connected to the PC's TWS through the narrow rule in 7 seconds and read every position; BUG-195 came out of it.

Moved on 30 Dec 2026: the live hub and staging run on the Mac. Checked that morning: the PC's button opens the Mac's page, the launcher sends ONE's report by itself, every trade is priced, the phone copy goes out, IBKR statements are fetched, and a test order staged on the Mac reached the PC's TWS in about 9 seconds, not transmitted; deleting it in TWS cancelled the ticket. An update that leaves `backend/trading_hub/staging/` alone needs only `launcher/mac/install.sh --no-start` and then `launcher/mac/restart.sh hub`, so staging keeps running and staged orders stay in TWS.

Not checked yet: staging into the Mac's own TWS, and a day with the PC off.
