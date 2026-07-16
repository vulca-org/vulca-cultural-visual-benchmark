#!/usr/bin/env python3
"""Validate the VULCA-Bench public release against its machine manifest."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path, PureWindowsPath
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
IMAGE_SUFFIXES = {
    ".avif",
    ".bmp",
    ".gif",
    ".heic",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}
REQUIRED_FIELDS = {
    "pair_id",
    "ulid",
    "culture",
    "image_path",
    "image_hash_group_id",
    "artist",
    "title",
    "critique_zh",
    "critique_en",
    "covered_dimensions",
    "art_form",
    "quality_score",
}
OPTIONAL_DESCRIPTIVE_FIELDS = ("medium", "art_style", "art_genre")
CORE_STRING_FIELDS = (
    "pair_id",
    "ulid",
    "culture",
    "image_path",
    "critique_zh",
    "critique_en",
    "art_form",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                raise ValueError(f"{path}: blank line at {line_number}")
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            rows.append(row)
    return rows


def is_safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    posix_path = Path(value)
    windows_path = PureWindowsPath(value)
    return (
        not posix_path.is_absolute()
        and not windows_path.is_absolute()
        and ".." not in posix_path.parts
        and ".." not in windows_path.parts
    )


def validate_release(root: Path = ROOT) -> dict[str, Any]:
    manifest_path = root / "release" / "v2.1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = manifest["expected"]
    rights_expected = manifest["rights"]
    errors: list[str] = []

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(message)

    for relative_path, expected_hash in manifest["artifacts"].items():
        path = root / relative_path
        require(path.is_file(), f"missing artifact: {relative_path}")
        if path.is_file():
            require(
                sha256(path) == expected_hash,
                f"SHA-256 mismatch: {relative_path}",
            )

    canonical_path = root / "data" / "vulca_bench.jsonl"
    rows = load_jsonl(canonical_path)
    pair_ids = [row.get("pair_id") for row in rows]
    ulids = [row.get("ulid") for row in rows]
    cultures = Counter(row.get("culture") for row in rows)
    canonical_image_path_by_pair_id = {
        row.get("pair_id"): row.get("image_path") for row in rows
    }
    optional_missing_keys = {
        field: sum(field not in row for row in rows)
        for field in OPTIONAL_DESCRIPTIVE_FIELDS
    }
    dimensions: set[str] = set()

    require(len(rows) == expected["records"], "canonical record count mismatch")
    require(len(set(pair_ids)) == expected["unique_pair_ids"], "pair_id uniqueness mismatch")
    require(len(set(ulids)) == expected["unique_ulids"], "ulid uniqueness mismatch")
    require(None not in pair_ids and "" not in pair_ids, "empty pair_id found")
    require(None not in ulids and "" not in ulids, "empty ulid found")
    require(dict(sorted(cultures.items())) == expected["culture_counts"], "culture counts mismatch")

    for index, row in enumerate(rows, start=1):
        missing = REQUIRED_FIELDS.difference(row)
        require(not missing, f"row {index}: missing fields {sorted(missing)}")
        for field in CORE_STRING_FIELDS:
            require(
                isinstance(row.get(field), str) and bool(row[field].strip()),
                f"row {index}: {field} is not a non-empty string",
            )
        covered = row.get("covered_dimensions")
        require(isinstance(covered, list), f"row {index}: covered_dimensions is not a list")
        if isinstance(covered, list):
            require(bool(covered), f"row {index}: covered_dimensions is empty")
            require(
                all(isinstance(item, str) and item for item in covered),
                f"row {index}: invalid covered dimension",
            )
            dimensions.update(item for item in covered if isinstance(item, str) and item)
        require(
            is_safe_relative_path(row.get("image_path")),
            f"row {index}: unsafe or non-relative image_path",
        )
        quality_score = row.get("quality_score")
        require(
            isinstance(quality_score, (int, float))
            and not isinstance(quality_score, bool)
            and 0 <= quality_score <= 100,
            f"row {index}: quality_score is not numeric within 0-100",
        )

    require(
        len(dimensions) == expected["unique_covered_dimensions"],
        "covered dimension count mismatch",
    )

    canonical_by_culture = {
        culture: {row["pair_id"] for row in rows if row.get("culture") == culture}
        for culture in expected["culture_counts"]
    }
    subset_pair_ids: set[str] = set()
    for culture, expected_count in expected["culture_counts"].items():
        subset_path = root / "data" / "culture_subsets" / f"{culture}.jsonl"
        subset_rows = load_jsonl(subset_path)
        subset_ids = [row.get("pair_id") for row in subset_rows]
        require(len(subset_rows) == expected_count, f"{culture} subset count mismatch")
        require(
            all(row.get("culture") == culture for row in subset_rows),
            f"{culture} subset contains another culture",
        )
        require(len(set(subset_ids)) == len(subset_ids), f"{culture} subset has duplicate pair_id")
        require(
            set(subset_ids) == canonical_by_culture[culture],
            f"{culture} subset is not the canonical partition",
        )
        overlap = subset_pair_ids.intersection(subset_ids)
        require(not overlap, f"{culture} subset overlaps another subset")
        subset_pair_ids.update(subset_ids)
    require(subset_pair_ids == set(pair_ids), "culture subsets do not exactly partition canonical rows")

    rights_path = root / "data" / "license_rights_manifest_v2_1.csv"
    with rights_path.open(encoding="utf-8-sig", newline="") as handle:
        rights_rows = list(csv.DictReader(handle))
    rights_pair_ids = [row.get("pair_id") for row in rights_rows]
    require(len(rights_rows) == rights_expected["manifest_rows"], "rights row count mismatch")
    require(len(set(rights_pair_ids)) == len(rights_pair_ids), "rights manifest has duplicate pair_id")
    require(set(rights_pair_ids) == set(pair_ids), "rights manifest pair_id set mismatch")

    for index, row in enumerate(rights_rows, start=1):
        require(
            is_safe_relative_path(row.get("local_image_path")),
            f"rights row {index}: unsafe or non-relative local_image_path",
        )
        require(
            row.get("local_image_path")
            == canonical_image_path_by_pair_id.get(row.get("pair_id")),
            f"rights row {index}: local_image_path differs from canonical image_path",
        )
        for field in (
            "can_redistribute_image",
            "source_side_retrieval_required",
            "embedded_review_only",
        ):
            require(
                row.get(field) in {"true", "false"},
                f"rights row {index}: {field} is not true or false",
            )
        require(
            row.get("can_redistribute_image") == "false",
            f"rights row {index}: image redistribution is not disabled",
        )
        require(
            (row.get("source_side_retrieval_required") == "true")
            != (row.get("embedded_review_only") == "true"),
            f"rights row {index}: expected exactly one image handling mode",
        )

    require(
        sum(row.get("can_redistribute_image") == "true" for row in rights_rows)
        == rights_expected["can_redistribute_image_true"],
        "image redistribution flag count mismatch",
    )
    require(
        sum(row.get("source_side_retrieval_required") == "true" for row in rights_rows)
        == rights_expected["source_side_retrieval_required_true"],
        "source-side retrieval flag count mismatch",
    )
    require(
        sum(row.get("embedded_review_only") == "true" for row in rights_rows)
        == rights_expected["embedded_review_only_true"],
        "embedded-review-only flag count mismatch",
    )
    require(
        sum(bool(row.get("source_url", "").strip()) for row in rights_rows)
        == rights_expected["public_source_url_rows"],
        "public source_url count mismatch",
    )
    require(
        sum(bool(row.get("image_url", "").strip()) for row in rights_rows)
        == rights_expected["public_image_url_rows"],
        "public image_url count mismatch",
    )
    require(
        {row.get("license_label") for row in rights_rows}
        == {rights_expected["image_license_label"]},
        "image license label mismatch",
    )
    require(
        {row.get("metadata_license") for row in rights_rows}
        == {rights_expected["metadata_license"]},
        "metadata license mismatch",
    )
    require(
        {row.get("critique_license") for row in rights_rows}
        == {rights_expected["critique_license"]},
        "critique license mismatch",
    )

    image_files = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and ".git" not in path.parts
        and path.suffix.lower() in IMAGE_SUFFIXES
    ]
    require(
        len(image_files) == rights_expected["redistributed_image_files"],
        "repository contains redistributed image files",
    )

    stats = {
        "release": manifest["release"],
        "records": len(rows),
        "unique_pair_ids": len(set(pair_ids)),
        "unique_ulids": len(set(ulids)),
        "unique_covered_dimensions": len(dimensions),
        "culture_counts": dict(sorted(cultures.items())),
        "optional_descriptive_field_missing_keys": optional_missing_keys,
        "rights_rows": len(rights_rows),
        "redistributed_image_files": len(image_files),
    }
    if errors:
        raise ValueError("\n".join(f"- {message}" for message in errors))
    return stats


def main() -> None:
    stats = validate_release()
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
    print("PASS: VULCA-Bench v2.1 release integrity verified")


if __name__ == "__main__":
    main()
