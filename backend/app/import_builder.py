from __future__ import annotations

import json
import math
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_IMPORT_BUILDER_CONFIG = {
    "column_aliases": {
        "doi": [
            "doi",
            "digital object identifier",
            "doi url",
            "doi link",
            "document doi",
        ],
        "title": [
            "title",
            "publication title",
            "article title",
            "paper title",
        ],
        "year": [
            "year",
            "publication year",
            "pub year",
            "published year",
        ],
        "authors": [
            "authors",
            "author",
            "author list",
            "author names",
        ],
        "source": [
            "source",
            "journal",
            "journal title",
            "venue",
            "publication source",
        ],
    },
    "hkust_affiliation_variants": [
        "hong kong university of science and technology",
        "hkust",
        "hk ust",
        "hong kong univ sci & technol",
        "hong kong univ. sci. technol.",
        "hong kong univ of sci & technol",
        "hong kong univ science technol",
    ],
    "confidence": {
        "minimum_score": 85,
        "minimum_margin": 4,
        "title_enrichment_threshold": 85,
        "weights": {
            "title_similarity": 0.75,
            "year_agreement": 0.15,
            "first_author_agreement": 0.10,
        },
    },
    "rate_limit": {
        "requests_per_second": 2.0,
    },
    "retry": {
        "attempts": 3,
        "base_delay_seconds": 1.0,
        "max_delay_seconds": 8.0,
    },
}

RETRYABLE_VALUE_ERRORS = {"No matching records found for the provided title"}


@dataclass
class ImportBuilderJobState:
    job_id: str
    upload_path: Path
    status: str = "queued"
    progress: float = 0.0
    processed_records: int = 0
    total_records: int = 0
    message: str = "Queued"
    error: str | None = None
    result_path: Path | None = None
    ris_path: Path | None = None
    bibtex_path: Path | None = None
    review_path: Path | None = None
    enriched_count: int = 0
    low_confidence_count: int = 0
    not_found_count: int = 0
    selected_row_numbers: list[int] = field(default_factory=list)


class ImportBuilderJobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, ImportBuilderJobState] = {}
        self._lock = threading.Lock()

    def create(self, job: ImportBuilderJobState) -> None:
        with self._lock:
            self._jobs[job.job_id] = job

    def get(self, job_id: str) -> ImportBuilderJobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for key, value in fields.items():
                setattr(job, key, value)


class LookupRateLimiter:
    def __init__(self, requests_per_second: float) -> None:
        safe_rps = requests_per_second if requests_per_second > 0 else 1.0
        self._interval = 1.0 / safe_rps
        self._lock = threading.Lock()
        self._next_allowed_at = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next_allowed_at:
                time.sleep(self._next_allowed_at - now)
            self._next_allowed_at = time.monotonic() + self._interval


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").strip().lower())


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    return str(value).strip()


def _token_sort_ratio(value_a: str, value_b: str) -> int:
    try:
        from rapidfuzz import fuzz
    except ImportError:
        tokens_a = sorted(re.findall(r"\w+", value_a.lower()))
        tokens_b = sorted(re.findall(r"\w+", value_b.lower()))
        if not tokens_a and not tokens_b:
            return 100
        if not tokens_a or not tokens_b:
            return 0
        set_a = set(tokens_a)
        set_b = set(tokens_b)
        union_size = len(set_a | set_b)
        if union_size == 0:
            return 0
        return int((len(set_a & set_b) / union_size) * 100)
    return int(fuzz.token_sort_ratio(value_a, value_b))


def _load_import_builder_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        config_path.write_text(json.dumps(DEFAULT_IMPORT_BUILDER_CONFIG, indent=2), encoding="utf-8")
        return DEFAULT_IMPORT_BUILDER_CONFIG

    try:
        loaded = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid import builder config JSON: {exc}") from exc

    if not isinstance(loaded, dict):
        raise ValueError("Import builder config must be a JSON object")

    merged = dict(DEFAULT_IMPORT_BUILDER_CONFIG)
    for key in ["column_aliases", "hkust_affiliation_variants", "confidence", "rate_limit", "retry"]:
        if key in loaded:
            merged[key] = loaded[key]
    return merged


def detect_columns(columns: list[str], alias_map: dict[str, list[str]]) -> dict[str, str]:
    normalized_to_original = {_normalize_header(col): col for col in columns}
    detected: dict[str, str] = {}
    for field_name, aliases in alias_map.items():
        normalized_aliases = {_normalize_header(field_name)}
        normalized_aliases.update(_normalize_header(alias) for alias in aliases)
        for alias in normalized_aliases:
            original_col = normalized_to_original.get(alias)
            if original_col:
                detected[field_name] = original_col
                break
    return detected


def _extract_year(text_value: str) -> int | None:
    if not text_value:
        return None
    match = re.search(r"\b(19|20)\d{2}\b", text_value)
    if not match:
        return None
    return int(match.group(0))


def _parse_authors(author_text: str) -> list[str]:
    if not author_text:
        return []
    if ";" in author_text:
        return [part.strip() for part in author_text.split(";") if part.strip()]
    if "\n" in author_text:
        return [part.strip() for part in author_text.splitlines() if part.strip()]
    return [author_text.strip()]


def _normalize_author_name(author_name: str) -> str:
    normalized = re.sub(r"[^a-z0-9\s]+", " ", _as_text(author_name).lower())
    return " ".join(normalized.split())


def _extract_first_input_author(input_authors: str) -> str:
    authors = _parse_authors(input_authors)
    if not authors:
        return ""
    return authors[0]


def _compute_title_enrichment_confidence(
    *,
    input_title: str,
    resolved_title: str,
    input_year: str,
    resolved_year: str,
    input_authors: str,
    resolved_first_author: str,
    weights: dict[str, float],
) -> tuple[int, str]:
    title_ratio = _token_sort_ratio(input_title, resolved_title)
    title_weight = float(weights.get("title_similarity", 0.75))
    year_weight = float(weights.get("year_agreement", 0.15))
    author_weight = float(weights.get("first_author_agreement", 0.10))
    weight_total = title_weight + year_weight + author_weight
    if weight_total <= 0:
        title_weight, year_weight, author_weight = 0.75, 0.15, 0.10
        weight_total = 1.0
    title_weight /= weight_total
    year_weight /= weight_total
    author_weight /= weight_total

    input_year_value = _extract_year(input_year)
    resolved_year_value = _extract_year(resolved_year)
    if input_year_value and resolved_year_value:
        year_score = 100 if input_year_value == resolved_year_value else 0
        year_reason = (
            f"year match ({input_year_value})"
            if year_score == 100
            else f"year mismatch (input {input_year_value}, resolved {resolved_year_value})"
        )
    else:
        year_score = 50
        year_reason = "year unavailable"

    input_first_author = _normalize_author_name(_extract_first_input_author(input_authors))
    resolved_author_normalized = _normalize_author_name(resolved_first_author)
    if input_first_author and resolved_author_normalized:
        author_score = 100 if input_first_author == resolved_author_normalized else 0
        author_reason = (
            "first-author match"
            if author_score == 100
            else f"first-author mismatch (input '{_extract_first_input_author(input_authors)}', resolved '{resolved_first_author}')"
        )
    else:
        author_score = 50
        author_reason = "first-author unavailable"

    total_score = int(
        round(
            (title_ratio * title_weight)
            + (year_score * year_weight)
            + (author_score * author_weight)
        )
    )
    total_score = max(0, min(100, total_score))
    reason = (
        f"title similarity={title_ratio}; {year_reason}; {author_reason}"
    )
    return total_score, reason


def _classify_title_enrichment_confidence(
    *,
    input_title: str,
    resolved_title: str,
    input_year: str,
    resolved_year: str,
    input_authors: str,
    resolved_first_author: str,
    threshold: int,
    weights: dict[str, float],
) -> tuple[int, str, str]:
    score, confidence_reason = _compute_title_enrichment_confidence(
        input_title=input_title,
        resolved_title=resolved_title,
        input_year=input_year,
        resolved_year=resolved_year,
        input_authors=input_authors,
        resolved_first_author=resolved_first_author,
        weights=weights,
    )
    if score < threshold:
        return (
            score,
            "low_confidence",
            f"Confidence score {score} below threshold {threshold}; {confidence_reason}",
        )
    return score, "enriched", ""


def _normalize_publication_type(row: dict[str, Any]) -> str:
    type_candidates = [
        row.get("publication_type", ""),
        row.get("resolved_type", ""),
        row.get("item_type", ""),
    ]
    for candidate in type_candidates:
        normalized = re.sub(r"[^a-z0-9]+", " ", _as_text(candidate).lower()).strip()
        if normalized:
            return normalized
    return "journal article"


def _ris_type_for_row(row: dict[str, Any]) -> str:
    publication_type = _normalize_publication_type(row)
    if "conference" in publication_type:
        return "CPAPER"
    if "chapter" in publication_type:
        return "CHAP"
    return "JOUR"


def _bibtex_type_for_row(row: dict[str, Any]) -> str:
    publication_type = _normalize_publication_type(row)
    if "conference" in publication_type:
        return "inproceedings"
    if "chapter" in publication_type:
        return "incollection"
    return "article"


def _make_bibtex_key(title: str, year: str, fallback_index: int) -> str:
    seed = re.sub(r"[^a-zA-Z0-9]+", "", title.lower())
    seed = seed[:24] if seed else f"record{fallback_index}"
    year_token = year if year.isdigit() else "nd"
    return f"{seed}{year_token}"


def _escape_bibtex(value: str) -> str:
    return value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _resolve_hkust_flag(authors_text: str, source_text: str, hkust_variants: list[str]) -> bool:
    combined = f"{authors_text} {source_text}".lower()
    return any(variant.lower() in combined for variant in hkust_variants if variant)


def _lookup_with_retry(
    *,
    query: str,
    query_type: str,
    limiter: LookupRateLimiter,
    retry_config: dict[str, Any],
) -> dict[str, Any]:
    from .lookup_service import lookup_record

    attempts = int(retry_config.get("attempts", 3))
    base_delay = float(retry_config.get("base_delay_seconds", 1.0))
    max_delay = float(retry_config.get("max_delay_seconds", 8.0))
    last_exc: Exception | None = None

    for attempt in range(1, max(attempts, 1) + 1):
        limiter.wait()
        try:
            return lookup_record(query=query, query_type=query_type, env_only=True)
        except ValueError as exc:
            if str(exc) not in RETRYABLE_VALUE_ERRORS:
                raise
            last_exc = exc
        except Exception as exc:  # noqa: BLE001
            last_exc = exc

        if attempt < attempts:
            sleep_seconds = min(max_delay, base_delay * (2 ** (attempt - 1)))
            time.sleep(sleep_seconds)

    if last_exc is None:
        raise RuntimeError("Lookup failed")
    raise last_exc


def _build_ris(rows: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for row in rows:
        lines = [
            f"TY  - {_ris_type_for_row(row)}",
            f"TI  - {row.get('resolved_title', '')}",
            f"JO  - {row.get('resolved_journal', '')}",
            f"PY  - {row.get('resolved_year', '')}",
        ]
        if _as_text(row.get("resolved_doi", "")):
            lines.append(f"DO  - {row.get('resolved_doi', '')}")
        for author in _parse_authors(row.get("input_authors", "")):
            lines.append(f"AU  - {author}")
        lines.append("ER  -")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _build_bibtex(rows: list[dict[str, Any]]) -> str:
    entries: list[str] = []
    for index, row in enumerate(rows, start=1):
        key = _make_bibtex_key(
            title=row.get("resolved_title", ""),
            year=row.get("resolved_year", ""),
            fallback_index=index,
        )
        authors = _parse_authors(row.get("input_authors", ""))
        author_value = " and ".join(authors)
        bibtex_type = _bibtex_type_for_row(row)
        entry = [
            f"@{bibtex_type}{{{key},",
            f"  title = {{{_escape_bibtex(row.get('resolved_title', ''))}}},",
            f"  author = {{{_escape_bibtex(author_value)}}},",
        ]
        if bibtex_type == "incollection":
            entry.append(f"  booktitle = {{{_escape_bibtex(row.get('resolved_journal', ''))}}},")
        else:
            entry.append(f"  journal = {{{_escape_bibtex(row.get('resolved_journal', ''))}}},")
        entry.append(f"  year = {{{_escape_bibtex(row.get('resolved_year', ''))}}}")
        if _as_text(row.get("resolved_doi", "")):
            entry[-1] = f"{entry[-1]},"
            entry.append(f"  doi = {{{_escape_bibtex(row.get('resolved_doi', ''))}}}")
        entry.append("}")
        entries.append("\n".join(entry))
    return "\n\n".join(entries) + ("\n" if entries else "")


def _default_selected_row_numbers(rows: list[dict[str, Any]]) -> list[int]:
    selected: list[int] = []
    for row in rows:
        if row.get("status") != "enriched":
            continue
        row_number = row.get("row_number")
        if isinstance(row_number, int):
            selected.append(row_number)
    return selected


def _build_selected_export_rows(rows: list[dict[str, Any]], selected_row_numbers: list[int]) -> list[dict[str, Any]]:
    selected_set = set(selected_row_numbers)
    export_rows: list[dict[str, Any]] = []
    for row in rows:
        row_number = row.get("row_number")
        if not isinstance(row_number, int):
            continue
        if row_number not in selected_set:
            continue
        if row.get("status") != "enriched":
            continue
        export_rows.append(row)
    return export_rows


def run_import_builder_job(
    *,
    job_id: str,
    upload_path: Path,
    registry: ImportBuilderJobRegistry,
    jobs_dir: Path,
    config_path: Path,
) -> None:
    try:
        import pandas as pd
    except ImportError as exc:
        raise RuntimeError("pandas is required to run import builder jobs") from exc

    registry.update(job_id, status="running", progress=0.05, message="Reading uploaded file")
    config = _load_import_builder_config(config_path)
    alias_map = config.get("column_aliases", {})
    if not isinstance(alias_map, dict):
        raise ValueError("Config field 'column_aliases' must be an object")

    if upload_path.suffix.lower() == ".csv":
        dataframe = pd.read_csv(upload_path)
    else:
        dataframe = pd.read_excel(upload_path)

    detected = detect_columns(list(dataframe.columns), alias_map)
    title_col = detected.get("title")
    doi_col = detected.get("doi")
    year_col = detected.get("year")
    authors_col = detected.get("authors")
    source_col = detected.get("source")

    if not title_col and not doi_col:
        raise ValueError("Could not detect DOI or title column from uploaded file")

    total_records = len(dataframe)
    registry.update(job_id, total_records=total_records, message="Enriching records", progress=0.1)

    confidence_config = config.get("confidence", {})
    minimum_score = int(confidence_config.get("minimum_score", 85))
    minimum_margin = int(confidence_config.get("minimum_margin", 4))
    title_enrichment_threshold = int(confidence_config.get("title_enrichment_threshold", minimum_score))
    title_confidence_weights = confidence_config.get("weights", {}) or {}

    limiter = LookupRateLimiter(float((config.get("rate_limit", {}) or {}).get("requests_per_second", 2.0)))
    retry_config = config.get("retry", {}) or {}
    hkust_variants = config.get("hkust_affiliation_variants", []) or []

    enriched_rows: list[dict[str, Any]] = []

    for index, source_row in enumerate(dataframe.to_dict(orient="records"), start=1):
        raw_title = _as_text(source_row.get(title_col, "")) if title_col else ""
        raw_doi = _as_text(source_row.get(doi_col, "")) if doi_col else ""
        raw_year = _as_text(source_row.get(year_col, "")) if year_col else ""
        raw_authors = _as_text(source_row.get(authors_col, "")) if authors_col else ""
        raw_source = _as_text(source_row.get(source_col, "")) if source_col else ""

        row_out: dict[str, Any] = {
            "row_number": index,
            "input_title": raw_title,
            "input_doi": raw_doi,
            "input_year": raw_year,
            "input_authors": raw_authors,
            "input_source": raw_source,
            "status": "not_found",
            "reason": "",
            "confidence_score": 0,
            "resolved_title": "",
            "resolved_doi": "",
            "resolved_journal": "",
            "resolved_year": "",
            "resolved_first_author": "",
            "lookup_query_type": "",
            "hkust_author_flag": _resolve_hkust_flag(raw_authors, raw_source, hkust_variants),
        }

        lookup_payload: dict[str, Any] | None = None
        query_error: str | None = None

        if raw_doi:
            row_out["lookup_query_type"] = "doi"
            try:
                lookup_payload = _lookup_with_retry(
                    query=raw_doi,
                    query_type="doi",
                    limiter=limiter,
                    retry_config=retry_config,
                )
            except Exception as exc:  # noqa: BLE001
                query_error = str(exc)

        if lookup_payload is None and raw_title:
            row_out["lookup_query_type"] = "title"
            try:
                lookup_payload = _lookup_with_retry(
                    query=raw_title,
                    query_type="title",
                    limiter=limiter,
                    retry_config=retry_config,
                )
            except Exception as exc:  # noqa: BLE001
                query_error = str(exc)

        if lookup_payload is None:
            row_out["status"] = "not_found"
            row_out["reason"] = query_error or "Lookup returned no record"
            enriched_rows.append(row_out)
            registry.update(
                job_id,
                processed_records=index,
                progress=0.1 + (0.75 * (index / max(total_records, 1))),
                message=f"Processed {index}/{total_records} rows",
            )
            continue

        if lookup_payload.get("requires_confirmation"):
            candidates = lookup_payload.get("candidates", [])
            top = int(candidates[0].get("score", 0)) if candidates else 0
            second = int(candidates[1].get("score", 0)) if len(candidates) > 1 else -1
            row_out["status"] = "low_confidence"
            row_out["confidence_score"] = top
            row_out["reason"] = "Multiple close title matches require confirmation"
            if second >= 0 and (top - second) <= minimum_margin:
                row_out["reason"] = "Top title matches are too close"
            enriched_rows.append(row_out)
            registry.update(
                job_id,
                processed_records=index,
                progress=0.1 + (0.75 * (index / max(total_records, 1))),
                message=f"Processed {index}/{total_records} rows",
            )
            continue

        resolved = lookup_payload.get("resolved", {})
        resolved_title = _as_text(resolved.get("title", ""))
        resolved_doi = _as_text(resolved.get("doi", ""))
        resolved_journal = _as_text(resolved.get("journal", ""))
        resolved_year = _as_text(resolved.get("year", ""))
        resolved_first_author = _as_text(resolved.get("first_author", ""))

        row_out["resolved_title"] = resolved_title
        row_out["resolved_doi"] = resolved_doi
        row_out["resolved_journal"] = resolved_journal
        row_out["resolved_year"] = resolved_year
        row_out["resolved_first_author"] = resolved_first_author

        if not resolved_title or not resolved_doi:
            row_out["status"] = "not_found"
            row_out["reason"] = "Resolved record missing title or DOI"
            enriched_rows.append(row_out)
            registry.update(
                job_id,
                processed_records=index,
                progress=0.1 + (0.75 * (index / max(total_records, 1))),
                message=f"Processed {index}/{total_records} rows",
            )
            continue

        if row_out["lookup_query_type"] == "doi":
            row_out["confidence_score"] = 100
            row_out["reason"] = ""
        else:
            score, status, reason = _classify_title_enrichment_confidence(
                input_title=raw_title,
                resolved_title=resolved_title,
                input_year=raw_year,
                resolved_year=resolved_year,
                input_authors=raw_authors,
                resolved_first_author=resolved_first_author,
                threshold=title_enrichment_threshold,
                weights=title_confidence_weights,
            )
            row_out["confidence_score"] = score
            row_out["status"] = status
            row_out["reason"] = reason

        if row_out["status"] != "low_confidence":
            row_out["status"] = "enriched"

        enriched_rows.append(row_out)
        registry.update(
            job_id,
            processed_records=index,
            progress=0.1 + (0.75 * (index / max(total_records, 1))),
            message=f"Processed {index}/{total_records} rows",
        )

    enriched_only = [row for row in enriched_rows if row["status"] == "enriched"]
    review_rows = [row for row in enriched_rows if row["status"] in {"low_confidence", "not_found"}]

    registry.update(job_id, progress=0.9, message="Writing output files")
    job_output_dir = jobs_dir / job_id
    job_output_dir.mkdir(parents=True, exist_ok=True)

    result_path = job_output_dir / "results.json"
    ris_path = job_output_dir / "pure_import.ris"
    bibtex_path = job_output_dir / "pure_import.bib"
    review_path = job_output_dir / "pure_import_review.xlsx"

    result_payload = {
        "job_id": job_id,
        "column_mapping": detected,
        "total_records": total_records,
        "enriched_count": len(enriched_only),
        "low_confidence_count": sum(1 for row in enriched_rows if row["status"] == "low_confidence"),
        "not_found_count": sum(1 for row in enriched_rows if row["status"] == "not_found"),
        "rows": enriched_rows,
    }

    result_path.write_text(json.dumps(result_payload, indent=2, ensure_ascii=True), encoding="utf-8")
    ris_path.write_text(_build_ris(enriched_only), encoding="utf-8")
    bibtex_path.write_text(_build_bibtex(enriched_only), encoding="utf-8")
    pd.DataFrame(review_rows).to_excel(review_path, index=False)

    registry.update(
        job_id,
        status="completed",
        progress=1.0,
        message="Completed",
        result_path=result_path,
        ris_path=ris_path,
        bibtex_path=bibtex_path,
        review_path=review_path,
        processed_records=total_records,
        total_records=total_records,
        enriched_count=len(enriched_only),
        low_confidence_count=sum(1 for row in enriched_rows if row["status"] == "low_confidence"),
        not_found_count=sum(1 for row in enriched_rows if row["status"] == "not_found"),
        selected_row_numbers=_default_selected_row_numbers(enriched_rows),
    )

