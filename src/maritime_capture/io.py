"""Portable result storage and fingerprints of optimization inputs."""

from __future__ import annotations

import gzip
import hashlib
import json
from importlib.resources import files
from pathlib import Path
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def input_fingerprint(case: dict) -> str:
    """Hash all solver inputs, including the vessel-to-voyage slot mapping.

    Narrative metadata and display identifiers do not change the mathematical
    problem. Voyage membership does and is therefore included explicitly.
    """
    payload = {key: value for key, value in case.items() if key not in ("id", "metadata")}
    metadata = case.get("metadata", {})
    payload["voyage_mapping"] = {
        "vessels": metadata.get("vessels", []),
        "trips": [{"vessel": trip["vessel"], "slots": trip["slots"]}
                  for trip in metadata.get("trips", [])],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def engine_fingerprint() -> str:
    digest = hashlib.sha256()
    for name in ("model.py", "linear.py", "validation.py"):
        digest.update(name.encode("ascii"))
        digest.update(files("maritime_capture").joinpath(name).read_bytes())
    return digest.hexdigest()


def read_results(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def reference_results() -> list[dict]:
    resource = files("maritime_capture").joinpath("data/reference_solutions.jsonl.gz")
    return [json.loads(line) for line in gzip.decompress(resource.read_bytes()).decode("utf-8").splitlines()]


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def write_results(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "wt", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(canonical_json(row) + "\n")
