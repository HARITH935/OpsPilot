"""The two real runs of 11.3, stored as the first data (pilot): the numbers must equal ADR 0034 addendum 2."""

from pathlib import Path

from opspilot_evals.metrics import aggregate
from opspilot_evals.runs import load_all

RESULTS = Path(__file__).resolve().parent.parent / "results"


def test_the_stored_pilot_runs_give_the_numbers_11_3_reported():
    runs = load_all(RESULTS)
    assert {r.run_id for r in runs} >= {"51033116582", "51033212265"}
    pilot = aggregate([r for r in runs if r.kind == "pilot"])["pilot"]
    on, off = pilot["memory-on"], pilot["memory-off"]
    assert (on["agent"]["correct"]["k"], on["agent"]["correct"]["n"]) == (3, 12)  # 3 of 12 with memory
    assert (off["agent"]["correct"]["k"], off["agent"]["correct"]["n"]) == (3, 12)  # and without
    assert on["agent"]["right_service"]["k"] == 10 and off["agent"]["right_service"]["k"] == 9
    assert on["cost"]["tokens"] == 2_483_431 and off["cost"]["tokens"] == 1_811_163
    assert on["cost"]["incidents"] == 21 and off["cost"]["incidents"] == 18
    assert on["detector"]["ml"]["k"] == 12 and off["detector"]["ml"]["k"] == 11
    assert on["detector"]["rules"]["k"] == 3 and off["detector"]["rules"]["k"] == 2
    assert on["commits"] == off["commits"] == ["f8c0564881baa0902f637674b95b3acf0a160f39"]
