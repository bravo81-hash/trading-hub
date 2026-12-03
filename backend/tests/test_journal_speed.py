"""Seen live: the journal re-read each index's full history for every trade (~55 s for the tab badges)."""
from trading_hub.review import demo as DM
from trading_hub.review import journal as JR


def test_history_loaded_once_per_symbol_per_build():
    calls = []
    raw = DM.series_loader()

    def load(sym):
        calls.append(sym)
        return raw(sym)
    J = JR.build(DM.db(), report=DM.report_path(), detail=DM.report_path(), load=load, hub_settings=DM.SETTINGS,
                 nav=DM.nav_lookup)
    assert J and len(calls) == len(set(calls))  # each symbol read once, however many trades
