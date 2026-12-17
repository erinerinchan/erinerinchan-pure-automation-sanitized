from __future__ import annotations

from backend.app.import_builder import _build_selected_export_rows, _default_selected_row_numbers


def test_default_selected_row_numbers_only_include_enriched_rows() -> None:
    rows = [
        {"row_number": 1, "status": "enriched"},
        {"row_number": 2, "status": "low_confidence"},
        {"row_number": 3, "status": "not_found"},
        {"row_number": 4, "status": "enriched"},
    ]

    assert _default_selected_row_numbers(rows) == [1, 4]


def test_build_selected_export_rows_respects_selection_and_status() -> None:
    rows = [
        {"row_number": 1, "status": "enriched", "resolved_title": "A"},
        {"row_number": 2, "status": "low_confidence", "resolved_title": "B"},
        {"row_number": 3, "status": "enriched", "resolved_title": "C"},
    ]

    export_rows = _build_selected_export_rows(rows, [1, 2, 99])

    assert len(export_rows) == 1
    assert export_rows[0]["resolved_title"] == "A"
