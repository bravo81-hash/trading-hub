# Checks of outside strategy ideas (28 Dec 2026)

Findings: `docs/research/OUTSIDE_IDEAS.md`. Research only, nothing here is read by the hub.

    export DATA=/tmp/outside
    python get.py
    python vol_managed.py; python trend6.py; python trend6_days.py; python puts_macro.py
    python dips_cash.py; python bounce_adjusted.py; python csp_vol.py
    DESK_DB=/path/desk.db python a14_forward.py SPX 45      # also RUT 60, and a third number for the cost multiple

Output of the 28 Dec run: `results.txt`. Columns are a year %, swing %, Sharpe over T-bills, worst fall %.
