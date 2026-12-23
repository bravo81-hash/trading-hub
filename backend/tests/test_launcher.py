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
@pytest.mark.parametrize("name", ["common.ps1", "hub-launcher.ps1", "open-hub.ps1"])
def test_the_scripts_parse(name):
    src = f"$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('{LAUNCHER / name}', [ref]$null, [ref]$e); $e.Count"
    r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", src], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "0", r.stdout + r.stderr


def test_the_button_and_the_launcher_both_start_staging():
    button, watcher = (LAUNCHER / "open-hub.ps1").read_text(), (LAUNCHER / "hub-launcher.ps1").read_text()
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
