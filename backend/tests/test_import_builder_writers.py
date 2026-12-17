from __future__ import annotations

from backend.app.import_builder import _build_bibtex, _build_ris


def _row(
    *,
    publication_type: str,
    title: str,
    journal: str,
    year: str = "2024",
    doi: str = "10.1000/example",
    authors: str = "Author One;Author Two",
) -> dict[str, str]:
    return {
        "publication_type": publication_type,
        "resolved_title": title,
        "resolved_journal": journal,
        "resolved_year": year,
        "resolved_doi": doi,
        "input_authors": authors,
    }


def test_ris_writer_supports_journal_conference_and_book_chapter_types() -> None:
    rows = [
        _row(publication_type="journal article", title="Journal Title", journal="Nature"),
        _row(publication_type="conference paper", title="Conference Title", journal="ICML Proceedings"),
        _row(publication_type="book chapter", title="Chapter Title", journal="Handbook of AI"),
    ]

    ris = _build_ris(rows)

    assert "TY  - JOUR" in ris
    assert "TY  - CPAPER" in ris
    assert "TY  - CHAP" in ris


def test_bibtex_writer_supports_journal_conference_and_book_chapter_types() -> None:
    rows = [
        _row(publication_type="journal article", title="Journal Title", journal="Nature"),
        _row(publication_type="conference paper", title="Conference Title", journal="ICML Proceedings"),
        _row(publication_type="book chapter", title="Chapter Title", journal="Handbook of AI"),
    ]

    bibtex = _build_bibtex(rows)

    assert "@article{" in bibtex
    assert "@inproceedings{" in bibtex
    assert "@incollection{" in bibtex
    assert "booktitle = {Handbook of AI}" in bibtex


def test_writers_handle_missing_doi_without_empty_doi_fields() -> None:
    rows = [_row(publication_type="journal article", title="No DOI", journal="Journal X", doi="")]

    ris = _build_ris(rows)
    bibtex = _build_bibtex(rows)

    assert "DO  -" not in ris
    assert "doi =" not in bibtex


def test_writers_preserve_non_ascii_author_names() -> None:
    rows = [
        _row(
            publication_type="journal article",
            title="Unicode Names",
            journal="Unicode Journal",
            authors="José Álvarez;李小龍;Zoë Faßbinder",
        )
    ]

    ris = _build_ris(rows)
    bibtex = _build_bibtex(rows)

    assert "AU  - José Álvarez" in ris
    assert "AU  - 李小龍" in ris
    assert "author = {José Álvarez and 李小龍 and Zoë Faßbinder}" in bibtex


def test_writers_handle_more_than_one_hundred_authors() -> None:
    author_names = [f"Author {idx:03d}" for idx in range(1, 102)]
    authors = ";".join(author_names)
    rows = [_row(publication_type="journal article", title="Many Authors", journal="Big Journal", authors=authors)]

    ris = _build_ris(rows)
    bibtex = _build_bibtex(rows)

    assert ris.count("AU  - ") == 101
    assert bibtex.count(" and ") == 100
    assert "Author 101" in bibtex


def test_bibtex_escapes_braces_and_backslashes_in_title() -> None:
    rows = [
        _row(
            publication_type="journal article",
            title=r"Curly {Braces} & Backslash \ in Title",
            journal="Escaping Journal",
        )
    ]

    bibtex = _build_bibtex(rows)

    assert r"title = {Curly \{Braces\} & Backslash \\ in Title}" in bibtex
