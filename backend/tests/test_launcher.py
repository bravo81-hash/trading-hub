"""The launcher's watch on the hub and the staging process (BUG-69, 24 Dec 2026). Runs its own PowerShell functions with the web
calls and the starts replaced, so nothing is started. GitHub's runners have PowerShell; without it only the text checks run."""
import json
import logging
import os
import shutil
import subprocess
import sys

import pytest

from trading_hub import config

LAUNCHER = config.root() / "launcher"
PWSH = os.environ.get("PWSH") or shutil.which("pwsh") or shutil.which("powershell")

MOCKS = """
$backend = '/b'; $url = 'http://127.0.0.1:1/'
. '%s'
$script:started = @()
$script:hub = $true; $script:status = @{ enabled = $true; process = @{ alive = $true } }
function Test-Hub { $script:hub }
function Get-HubPython { 'pythonw' }
function Start-Module([string]$py, [string]$module) { $script:started += $module; if ($module -eq 'trading_hub serve') { $script:hub = $true } }
function Start-Sleep { }
function Invoke-RestMethod { if ($script:status -eq $null) { throw 'no answer' }; [pscustomobject]$script:status }
function Look([int]$n) { $script:started = @(); for ($i = 0; $i -lt $n; $i++) { Watch-Hub }; ,$script:started }
"""


def looks(script: str, folder) -> dict:
    src = MOCKS % (LAUNCHER / "common.ps1") + "$out = @{}\n" + script + "\n$out | ConvertTo-Json -Depth 4 -Compress"
    (folder / "look.ps1").write_text(src, encoding="utf-8")
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(folder / "look.ps1")], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(PWSH is None, reason="no PowerShell here")
def test_the_launcher_brings_back_what_has_stopped(tmp_path):
    out = looks("""
$out.fine = Look 3
$script:status = @{ enabled = $true; process = @{ alive = $false } }; $out.staging = Look 1
$script:status = @{ enabled = $false; process = @{ alive = $false } }; $out.off = Look 3
$script:status = $null; $out.silent = Look 3
$script:hub = $false; $out.once = Look 1
$out.twice = Look 1
$script:hub = $false; $null = Look 1; $script:hub = $true; $null = Look 1; $script:hub = $false; $out.reset = Look 1
""", tmp_path)
    assert out == {"fine": [], "staging": ["trading_hub.staging"], "off": [], "silent": [], "once": [],     # one missed look is a busy hub
                   "twice": ["trading_hub serve", "trading_hub.staging"], "reset": []}


@pytest.mark.skipif(PWSH is None, reason="no PowerShell here")
def test_a_program_that_keeps_stopping_is_tried_less_and_less(tmp_path):
    """Muse F11: it was started every 30 seconds for ever. Waits of 1, 2, 4 and 8 minutes, then 15; a start that holds sets them back."""
    out = looks("""
$script:clock = [datetime]'2026-12-24T10:00:00'
function Get-Date { param([string]$Format) if ($Format) { $script:clock.ToString($Format) } else { $script:clock } }
$script:status = @{ enabled = $true; process = @{ alive = $false } }
$out.hour = (Look 1).Count
$n = 0; for ($m = 0; $m -lt 60; $m++) { $script:clock = $script:clock.AddMinutes(1); $n += (Look 1).Count }; $out.after = $n
$script:clock = $script:clock.AddMinutes(20)
$script:status = @{ enabled = $true; process = @{ alive = $true } }; $null = Look 1
$script:status = @{ enabled = $true; process = @{ alive = $false } }; $out.healthy = (Look 1).Count
$script:clock = $script:clock.AddMinutes(1); $out.soon = (Look 1).Count
""", tmp_path)
    assert out == {"hour": 1, "after": 7, "healthy": 1, "soon": 1}


@pytest.mark.skipif(PWSH is None, reason="no PowerShell here")
@pytest.mark.parametrize("name", ["common.ps1", "hub-launcher.ps1", "open-hub.ps1"])
def test_the_scripts_parse(name):
    src = f"$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('{LAUNCHER / name}', [ref]$null, [ref]$e); $e.Count"
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", src], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "0", r.stdout + r.stderr


def test_the_button_and_the_launcher_both_start_staging():
    button, watcher = (LAUNCHER / "open-hub.ps1").read_text(encoding="utf-8"), (LAUNCHER / "hub-launcher.ps1").read_text(encoding="utf-8")
    assert "\nStart-Staging" in button and "Watch-Hub" in watcher and "Start-Staging" in watcher
    assert all("common.ps1" in s for s in (button, watcher))


def test_staging_without_a_console_keeps_a_log(monkeypatch, tmp_path):
    from trading_hub.staging import __main__ as M
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(config, "root", lambda: tmp_path)
    monkeypatch.setattr(sys, "stderr", None)
    root = logging.getLogger()
    kept, level, ib = root.handlers[:], root.level, logging.getLogger("ib_async").level
    root.handlers[:] = []

    async def run():
        raise RuntimeError("boom")
    monkeypatch.setattr(M, "run", run)
    try:
        with pytest.raises(RuntimeError):
            M.main()
        text = (tmp_path / "data" / "staging.log").read_text(encoding="utf-8")
    finally:
        for h in root.handlers:
            h.close()
        root.handlers[:] = kept
        root.setLevel(level)
        logging.getLogger("ib_async").setLevel(ib)
    assert "staging started" in text and "staging ended" in text and "boom" in text


MAC = """
$HOME_ = '%s'
. '%s'
$script:asked = @(); $script:up = $true
function Get-OneReport { $f = Get-ChildItem $HOME_ -Filter '*.csv' | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1; $f }
function Invoke-RestMethod { param($Uri, $Method, $InFile, $ContentType, $Headers, $TimeoutSec)
    if (-not $script:up) { throw 'no answer' }
    if ($Uri -like '*api/shell') { return [pscustomobject]@{ token = 't1' } }
    $script:asked += "$Method $Uri $($Headers['X-Hub-Token']) $(Split-Path $InFile -Leaf)" }
"""


@pytest.mark.skipif(PWSH is None, reason="no PowerShell here")
def test_the_pc_sends_each_new_one_report_to_the_mac_once(tmp_path):
    here, down = tmp_path / "launcher", tmp_path / "down"
    here.mkdir()
    down.mkdir()
    shutil.copy(LAUNCHER / "common.ps1", here)
    f = down / "24 Dec ONESummaryReport.csv"
    f.write_text("x")
    os.utime(f, (1_700_000_000, 1_700_000_000))
    src = MAC % (down, here / "common.ps1") + """
$out = @{}; $file = '%s'
$out.none = Get-MacHub
foreach ($k in 'http://mac.tail1.ts.net', 'https://evil.example', 'https://mac.tail1.ts.net/ ') { Set-Content $file $k; $out[$k.Trim()] = Get-MacHub }
$hub = Get-MacHub
$script:up = $false; $out.down = Send-OneReport $hub
$script:up = $true; $out.first = Send-OneReport $hub; $out.again = Send-OneReport $hub
(Get-Item '%s').LastWriteTimeUtc = [datetime]'2026-12-24T01:00:00Z'; $out.changed = Send-OneReport $hub
$out.asked = $script:asked
$out | ConvertTo-Json -Depth 4 -Compress""" % (here / "mac-hub.txt", f)
    (tmp_path / "t.ps1").write_text(src, encoding="utf-8")
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "t.ps1")], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["none"] is None and out["http://mac.tail1.ts.net"] is None and out["https://evil.example"] is None
    assert out["https://mac.tail1.ts.net/"] == "https://mac.tail1.ts.net/"
    assert (out["down"], out["first"], out["again"], out["changed"]) == (False, True, False, True)
    assert out["asked"][0] == ("Post https://mac.tail1.ts.net/api/positions/one-report?name=24%20Dec%20ONESummaryReport.csv"
                               "&modified=1700000000 t1 24 Dec ONESummaryReport.csv") and len(out["asked"]) == 2


@pytest.mark.skipif(os.name == "nt", reason="bash scripts")
def test_the_mac_scripts_parse_and_refuse_another_system(tmp_path):
    for f in sorted((LAUNCHER / "mac").glob("*.sh")):
        assert subprocess.run(["bash", "-n", str(f)], capture_output=True).returncode == 0, f.name
        assert os.access(f, os.X_OK), f.name
    if sys.platform != "darwin":
        r = subprocess.run(["bash", str(LAUNCHER / "mac" / "install.sh")], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path)})
        assert r.returncode == 1 and "for a Mac" in r.stderr and not (tmp_path / "Library").exists()


@pytest.mark.skipif(os.name == "nt", reason="bash scripts")
@pytest.mark.parametrize("obeys", [True, False])
def test_stopping_the_macs_hub_closes_its_link_or_says_loudly_that_it_is_open(tmp_path, obeys):
    """Stand-ins for launchctl and tailscale come first on the PATH, so nothing real is touched."""
    tools, link, asked = tmp_path / "bin", tmp_path / "link", tmp_path / "asked"
    tools.mkdir()
    link.write_text("|-- / proxy http://127.0.0.1:8800\n")
    (tools / "launchctl").write_text("#!/bin/bash\n")
    (tools / "tailscale").write_text(f"""#!/bin/bash
echo "$*" >> '{asked}'
if [ "$2" = status ]; then cat '{link}'; elif [ {int(obeys)} = 1 ]; then : > '{link}'; fi
""")
    for f in tools.iterdir():
        f.chmod(0o755)
    r = subprocess.run(["bash", str(LAUNCHER / "mac" / "uninstall.sh")], capture_output=True, text=True,
                       env={**os.environ, "HOME": str(tmp_path), "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 0 and "serve --https=443 off" in asked.read_text(encoding="utf-8") and "STILL OPEN on the trading PC" in r.stdout
    assert ("is closed" in r.stdout and not r.stderr) if obeys else ("WARNING" in r.stderr and "127.0.0.1:8800" in r.stderr)


@pytest.mark.skipif(os.name == "nt", reason="bash scripts")
@pytest.mark.parametrize("on, answers, wants", [
    (["hub", "staging"], True, []),                              # all runs: only the page opens
    (["hub"], True, ["bootstrap staging"]),                      # staging is off (BUG-69)
    ([], True, ["bootstrap hub", "bootstrap staging"]),
    (["hub", "staging"], False, ["bootout hub", "bootstrap hub"]),   # it hangs: the hub alone is restarted, never staging
])
def test_the_macs_button_starts_what_is_off_and_leaves_the_rest(tmp_path, on, answers, wants):
    """Stand-ins for launchctl, curl, osascript and open: nothing real is started. The hub answers once it was started again."""
    tools, agents, state = tmp_path / "bin", tmp_path / "Library" / "LaunchAgents", tmp_path / "on"
    for d in (tools, agents, state):
        d.mkdir(parents=True)
    for n in ("hub", "staging"):
        (agents / f"com.tradinghub.{n}.plist").write_text("")
    for n in on:
        (state / n).write_text("ok" if answers else "hangs")
    (tools / "launchctl").write_text(f"""#!/bin/bash
n="${{@: -1}}"; n="${{n%.plist}}"; n="${{n##*.}}"
[ "$1" = print ] || echo "$1 $n" >> '{tmp_path}/did'
case "$1" in print) [ -f '{state}'/$n ] ;; bootout) rm -f '{state}'/$n ;; bootstrap) echo ok > '{state}'/$n ;; esac
""")
    (tools / "curl").write_text(f"#!/bin/bash\ngrep -qs ok '{state}/hub'\n")
    (tools / "osascript").write_text("#!/bin/bash\n")          # he presses "Restart the hub"
    (tools / "open").write_text(f"#!/bin/bash\necho \"$1\" >> '{tmp_path}/opened'\n")
    for f in tools.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "HUB_WAIT": "1"}
    env.pop("HUB_PORT", None)
    r = subprocess.run(["bash", str(LAUNCHER / "mac" / "open-hub.sh")], capture_output=True, text=True, env=env)
    did = (tmp_path / "did").read_text().splitlines() if (tmp_path / "did").exists() else []
    assert r.returncode == 0 and did == wants, r.stderr
    assert (tmp_path / "opened").read_text() == "http://127.0.0.1:8800/today\n"


@pytest.mark.skipif(os.name == "nt", reason="bash scripts")
def test_the_macs_button_says_so_when_the_hub_was_never_set_up(tmp_path):
    (tmp_path / "osascript").write_text(f"#!/bin/bash\necho \"${{@: -1}}\" >> '{tmp_path}/said'\n")
    (tmp_path / "osascript").chmod(0o755)
    r = subprocess.run(["bash", str(LAUNCHER / "mac" / "open-hub.sh")], capture_output=True, text=True,
                       env={**os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 1 and "isn't set up" in (tmp_path / "said").read_text()


# One hub, two computers (N21): what each computer answers decides which page opens. `$script:is` = {address: hub | waiting | none}
TWO = """
$backend = '%s'; $url = 'http://127.0.0.1:8800/'
. '%s'
$here = $url; $mac = 'https://mac.tail1.ts.net/'
$script:is = @{}
function Invoke-RestMethod { param($Uri, $TimeoutSec)
    switch ($script:is[$Uri.Replace('api/health', '')]) { 'hub' { [pscustomobject]@{ ok = $true; app = 'trading-hub' } } 'waiting' { [pscustomobject]@{ ok = $true; app = 'trading-hub'; waiting = $true } }
        'other' { [pscustomobject]@{ ok = $true; app = 'something else' } } default { throw 'no answer' } } }
$out = @{ linked = (Test-Linked) }
foreach ($c in 'hub none', 'waiting hub', 'waiting none', 'none hub', 'waiting waiting', 'none none', 'other hub') {
    $h, $m = $c.Split(' '); $script:is = @{ $here = $h; $mac = $m }; $out[$c] = Get-OpenPage $here $mac }
$script:is = @{ $here = 'hub' }; $out.alone = Get-OpenPage $here $null
$out | ConvertTo-Json -Compress"""


@pytest.mark.skipif(PWSH is None, reason="no PowerShell here")
@pytest.mark.parametrize("linked", [True, False])
def test_the_button_opens_the_hub_where_it_runs(tmp_path, linked):
    (tmp_path / "backend").mkdir()
    (tmp_path / "data").mkdir()
    if linked:
        (tmp_path / "data" / "twin.json").write_text("{}")
    (tmp_path / "t.ps1").write_text(TWO % (tmp_path / "backend", LAUNCHER / "common.ps1"), encoding="utf-8")
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "t.ps1")], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stderr
    here, mac = "http://127.0.0.1:8800/", "https://mac.tail1.ts.net/"
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {
        "linked": linked, "hub none": f"{here}today", "waiting hub": f"{mac}today", "none hub": f"{mac}today", "other hub": f"{mac}today",
        "waiting none": here, "waiting waiting": here, "none none": here, "alone": f"{here}today"}


def test_the_linked_pc_keeps_its_own_program_running_and_nothing_else_changes():
    """Without the link the launcher does what it did: a PC with the hub on the Mac starts nothing here."""
    text = (LAUNCHER / "hub-launcher.ps1").read_text(encoding="utf-8")
    assert "if (-not $mac -and -not $linked -and" in text and "if ($mac -and -not $linked -and" in text
    assert "if ($linked -and ((Get-Date)" in text and "Start-Hub" not in text.split("elseif ($mac) { Start-Process $openUrl")[1].splitlines()[0]
