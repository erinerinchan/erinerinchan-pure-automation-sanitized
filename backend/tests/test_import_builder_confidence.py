from __future__ import annotations

from backend.app.import_builder import _classify_title_enrichment_confidence, _compute_title_enrichment_confidence


def test_title_confidence_is_high_when_title_year_and_first_author_match() -> None:
    score, reason = _compute_title_enrichment_confidence(
        input_title="Deep Learning for Materials Discovery",
        resolved_title="Deep Learning for Materials Discovery",
        input_year="2024",
        resolved_year="2024",
        input_authors="Alice Chan;Bob Lee",
        resolved_first_author="Alice Chan",
        weights={
            "title_similarity": 0.75,
            "year_agreement": 0.15,
            "first_author_agreement": 0.10,
        },
    )

    assert score == 100
    assert "title similarity=100" in reason
    assert "year match (2024)" in reason
    assert "first-author match" in reason


def test_title_confidence_drops_for_year_and_first_author_mismatch() -> None:
    score, reason = _compute_title_enrichment_confidence(
        input_title="Deep Learning for Materials Discovery",
        resolved_title="Deep Learning for Materials Discovery",
        input_year="2024",
        resolved_year="2018",
        input_authors="Alice Chan;Bob Lee",
        resolved_first_author="Carol Ng",
        weights={
            "title_similarity": 0.75,
            "year_agreement": 0.15,
            "first_author_agreement": 0.10,
        },
    )

    assert score == 75
    assert "year mismatch (input 2024, resolved 2018)" in reason
    assert "first-author mismatch" in reason


def test_title_confidence_handles_missing_year_and_author_information() -> None:
    score, reason = _compute_title_enrichment_confidence(
        input_title="Learning from Sparse Data",
        resolved_title="Learning from Sparse Data",
        input_year="",
        resolved_year="Not available",
        input_authors="",
        resolved_first_author="Not available",
        weights={
            "title_similarity": 0.75,
            "year_agreement": 0.15,
            "first_author_agreement": 0.10,
        },
    )

    assert 80 <= score <= 90
    assert "year unavailable" in reason
    assert "first-author unavailable" in reason


def test_title_confidence_below_threshold_routes_to_low_confidence_with_reason() -> None:
    score, status, reason = _classify_title_enrichment_confidence(
        input_title="Deep Learning for Materials Discovery",
        resolved_title="Deep Learning for Materials Discovery",
        input_year="2024",
        resolved_year="2018",
        input_authors="Alice Chan;Bob Lee",
        resolved_first_author="Carol Ng",
        threshold=85,
        weights={
            "title_similarity": 0.75,
            "year_agreement": 0.15,
            "first_author_agreement": 0.10,
        },
    )

    assert score == 75
    assert status == "low_confidence"
    assert reason.startswith("Confidence score 75 below threshold 85;")
