"""Missing experiment selections must not be drawn as zero outcomes."""

from maritime_capture.figures import generate


def test_partial_collection_omits_figures_requiring_missing_comparisons(tmp_path):
    tables = tmp_path / "tables"
    tables.mkdir()
    (tables / "figure3_allocations.csv").write_text(
        "corner,beta,voyage_id,capture_tco2\nSC,0,I1,1\nSV,0,I1,2\n", encoding="utf-8")
    (tables / "heat_calendar.csv").write_text(
        "phase_hours,hour,end_hour,opened\n12,0,0.25,1\n", encoding="utf-8")
    paths = generate(tables, tmp_path / "figures", formats=("svg",))
    assert [path.name for path in paths] == ["figure01_solvent_cycle.svg"]
