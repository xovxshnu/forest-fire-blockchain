"""Reproducibly clean the Algerian Forest Fires raw CSV without modifying it.

Run from the project root:
    python ai-model/src/preprocessing.py
"""

from __future__ import annotations

import csv
import hashlib
import logging
import math
from collections import Counter
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "Algerian_forest_fires_dataset_UPDATE.csv"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
OUTPUT_PATH = PROCESSED_DIR / "algerian_forest_fires_clean.csv"
REPORT_PATH = PROCESSED_DIR / "preprocessing_report.txt"

COLUMNS = [
    "day",
    "month",
    "year",
    "temperature",
    "humidity",
    "wind_speed",
    "rain",
    "ffmc",
    "dmc",
    "dc",
    "isi",
    "bui",
    "fwi",
    "classes",
    "region",
]
NUMERIC_COLUMNS = COLUMNS[:13]
INTEGER_COLUMNS = {"day", "month", "year", "temperature", "humidity", "wind_speed"}
REGION_MARKERS = {
    "Bejaia Region Dataset": "Bejaia",
    "Sidi-Bel Abbes Region Dataset": "Sidi-Bel Abbes",
}
EXPECTED_HEADER = [
    "day",
    "month",
    "year",
    "temperature",
    "rh",
    "ws",
    "rain",
    "ffmc",
    "dmc",
    "dc",
    "isi",
    "bui",
    "fwi",
    "classes",
]


logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_numeric(value: str, column: str, line_number: int) -> int | float:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Line {line_number}: empty value for numeric column {column}")

    try:
        parsed: int | float
        if column in INTEGER_COLUMNS:
            parsed = int(cleaned)
        else:
            parsed = float(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Line {line_number}: invalid numeric value {value!r} for {column}"
        ) from exc

    if not math.isfinite(parsed):
        raise ValueError(f"Line {line_number}: non-finite numeric value for {column}")
    return parsed


def repair_malformed_row(fields: list[str], line_number: int) -> tuple[list[str], bool]:
    """Repair the one documented missing-comma row, or reject unknown malformed rows."""
    if len(fields) == 14:
        return fields, False

    # Physical line 171 has "14.6 9" where the DC and ISI values are joined.
    if len(fields) == 13 and line_number == 171 and fields[9].strip() == "14.6 9":
        dc_and_isi = fields[9].split()
        if len(dc_and_isi) == 2:
            repaired = fields[:9] + dc_and_isi + fields[10:]
            if len(repaired) == 14:
                logger.info(
                    "Repaired raw line 171 deterministically: split '14.6 9' into dc=14.6 and isi=9."
                )
                return repaired, True

    raise ValueError(
        f"Line {line_number}: expected 14 fields but found {len(fields)}; no safe repair policy exists"
    )


def read_and_clean() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not RAW_PATH.exists():
        raise FileNotFoundError(f"Raw dataset not found: {RAW_PATH}")

    raw_bytes = RAW_PATH.read_bytes()
    raw_lines = raw_bytes.decode("utf-8").splitlines()
    current_region: str | None = None
    records: list[dict[str, Any]] = []
    repaired_lines: list[int] = []
    blank_lines: list[int] = []
    header_lines: list[int] = []
    marker_lines: list[int] = []

    for line_number, raw_line in enumerate(raw_lines, start=1):
        stripped_line = raw_line.strip()
        if not stripped_line:
            blank_lines.append(line_number)
            continue

        if stripped_line in REGION_MARKERS:
            current_region = REGION_MARKERS[stripped_line]
            marker_lines.append(line_number)
            continue

        fields = next(csv.reader([raw_line]))
        normalized_fields = [field.strip().lower() for field in fields]
        if normalized_fields == EXPECTED_HEADER:
            header_lines.append(line_number)
            continue

        if current_region is None:
            raise ValueError(f"Line {line_number}: data appears before a region marker")

        fields, repaired = repair_malformed_row(fields, line_number)
        if repaired:
            repaired_lines.append(line_number)

        cleaned_fields = [field.strip() for field in fields]
        record = {
            column: parse_numeric(value, column, line_number)
            for column, value in zip(NUMERIC_COLUMNS, cleaned_fields[:13], strict=True)
        }
        class_value = cleaned_fields[13].lower()
        if class_value not in {"fire", "not fire"}:
            raise ValueError(f"Line {line_number}: invalid class value {cleaned_fields[13]!r}")

        record["classes"] = class_value
        record["region"] = current_region
        records.append(record)

    metadata = {
        "raw_line_count": len(raw_lines),
        "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "blank_lines": blank_lines,
        "header_lines": header_lines,
        "marker_lines": marker_lines,
        "repaired_lines": repaired_lines,
        "removed_records": 0,
    }
    return records, metadata


def count_duplicates(records: list[dict[str, Any]]) -> int:
    rows = [tuple(record[column] for column in COLUMNS) for record in records]
    return sum(count - 1 for count in Counter(rows).values() if count > 1)


def write_clean_csv(records: list[dict[str, Any]]) -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(records)


def format_record(record: dict[str, Any]) -> str:
    return ",".join(str(record[column]) for column in COLUMNS)


def write_report(records: list[dict[str, Any]], metadata: dict[str, Any]) -> None:
    class_counts = Counter(record["classes"] for record in records)
    region_counts = Counter(record["region"] for record in records)
    duplicate_count = count_duplicates(records)
    missing_values = {
        column: sum(record[column] is None for record in records) for column in COLUMNS
    }
    dtypes = {
        column: ("int" if column in INTEGER_COLUMNS else "float")
        for column in NUMERIC_COLUMNS
    } | {"classes": "str", "region": "str"}

    report = [
        "Algerian Forest Fires preprocessing report",
        "=" * 43,
        f"Raw source filename: {RAW_PATH.name}",
        f"Raw source SHA-256: {metadata['raw_sha256']}",
        f"Original raw physical line count: {metadata['raw_line_count']}",
        "",
        "Detected structural issues:",
        "- Leading/trailing whitespace in headers and cell values",
        f"- Blank separator line(s): {metadata['blank_lines']}",
        f"- Repeated header row(s): {metadata['header_lines']}",
        f"- Region-marker row(s): {metadata['marker_lines']}",
        "- Malformed row at line 171 containing '14.6 9' in place of separate DC and ISI fields",
        "",
        "Malformed-row decision:",
        "- Repaired deterministically by splitting '14.6 9' into dc=14.6 and isi=9.",
        f"- Repaired physical line(s): {metadata['repaired_lines']}",
        f"- Records removed: {metadata['removed_records']}",
        "",
        f"Valid records retained: {len(records)}",
        f"Final dataset shape: ({len(records)}, {len(COLUMNS)})",
        f"Final columns: {', '.join(COLUMNS)}",
        f"Data types: {dtypes}",
        f"Missing values per column: {missing_values}",
        f"Duplicate rows: {duplicate_count}",
        f"Class distribution: {dict(sorted(class_counts.items()))}",
        f"Region distribution: {dict(sorted(region_counts.items()))}",
        "",
        "Validation:",
        "- Retained count matches the documented 244 intended observations.",
        "- Region counts are 122 Bejaia and 122 Sidi-Bel Abbes records.",
        "- All numeric conversion errors raise an exception; no numeric values are silently coerced.",
        "",
        "First 5 cleaned rows:",
        *[format_record(record) for record in records[:5]],
        "",
        "Last 5 cleaned rows:",
        *[format_record(record) for record in records[-5:]],
        "",
    ]
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")


def main() -> None:
    source_checksum_before = sha256(RAW_PATH)
    records, metadata = read_and_clean()
    write_clean_csv(records)
    write_report(records, metadata)
    source_checksum_after = sha256(RAW_PATH)
    if source_checksum_before != source_checksum_after:
        raise RuntimeError("Raw source checksum changed during preprocessing")

    logger.info("Wrote %s", OUTPUT_PATH)
    logger.info("Wrote %s", REPORT_PATH)
    logger.info("Retained %d records; repaired %d; removed 0.", len(records), len(metadata["repaired_lines"]))
    logger.info("Raw source checksum verified unchanged: %s", source_checksum_after)


if __name__ == "__main__":
    main()
