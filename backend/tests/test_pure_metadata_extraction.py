from __future__ import annotations

from io import BytesIO

from pypdf import PdfWriter

import pure_metadata


def _make_blank_pdf_bytes(page_count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=200, height=200)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_count_pdf_pages_from_bytes_counts_all_pages() -> None:
    pdf_bytes = _make_blank_pdf_bytes(4)
    assert pure_metadata._count_pdf_pages_from_pdf_bytes(pdf_bytes) == "4"


def test_extract_keywords_from_text_preserves_document_order() -> None:
    text = """
    Abstract
    ...
    Keywords: machine learning; graph neural networks; materials informatics; uncertainty quantification
    1. Introduction
    """
    assert pure_metadata._extract_keywords_from_text(text) == [
        "machine learning",
        "graph neural networks",
        "materials informatics",
        "uncertainty quantification",
    ]


def test_extract_corresponding_author_from_text_returns_name_and_email() -> None:
    text = """
    Author information
    Corresponding author: Alice Chan
    Email: alice.chan@ust.hk
    """
    result = pure_metadata._extract_corresponding_author_from_text(text)
    assert result["name"] == "Alice Chan"
    assert result["email"] == "alice.chan@ust.hk"


def test_detect_rgc_handles_grant_patterns_and_negation() -> None:
    positive = "Funding: This work was supported by the Research Grants Council under GRF 16212324."
    negative = "Funding statement: The authors received no external funding."

    assert pure_metadata._detect_rgc(positive) is True
    assert pure_metadata._detect_rgc(negative) is False


def test_build_pure_metadata_prefers_full_text_signals(monkeypatch) -> None:
    monkeypatch.setattr(pure_metadata, "ENABLE_PDF_PAGE_COUNT", True)
    monkeypatch.setattr(
        pure_metadata,
        "_extract_pdf_text",
        lambda doi=None, oa_url=None: (
            "Keywords: first keyword; second keyword; third keyword\n"
            "Acknowledgments: Supported by Research Grants Council (RGC) grant GRF 16212324.\n"
            "Corresponding author: Alice Chan\n"
            "alice.chan@ust.hk"
        ),
    )
    monkeypatch.setattr(pure_metadata, "_count_pdf_pages", lambda doi=None, oa_url=None: "9")

    oa_result = {
        "doi": "10.1234/abc",
        "title": "Sample title",
        "oa_url": "https://example.org/paper.pdf",
        "authors": [
            {"name": "Alice Chan", "corresponding": False, "is_hkust": True, "affiliations": []},
            {"name": "Bob Lee", "corresponding": False, "is_hkust": False, "affiliations": []},
        ],
        "keywords": ["api keyword"],
        "rgc_funded": None,
        "funding_text": "",
        "type": "journal-article",
        "language": "en",
    }

    metadata = pure_metadata.build_pure_metadata(
        doi="10.1234/abc",
        title="Sample title",
        oa_result=oa_result,
        scopus_result=None,
    )

    assert metadata["num_pages"] == "9"
    assert metadata["keywords"] == ["first keyword", "second keyword", "third keyword"]
    assert metadata["rgc_funded"] is True
    assert metadata["corresponding_author"] == "Alice Chan"
    assert metadata["corresponding_author_contact"] == "alice.chan@ust.hk"
