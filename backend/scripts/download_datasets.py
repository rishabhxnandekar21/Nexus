"""Download fresh real public investigative datasets from OpenSanctions.

Downloads:
  1. OpenSanctions Sanctions (`targets.simple.csv`) -> backend/data/opensanctions_sample.csv
  2. OpenSanctions PEPs (`targets.simple.csv`)       -> backend/data/opensanctions_peps.csv
"""

from __future__ import annotations

import csv
import io
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SOURCES = {
    "opensanctions_sample.csv": "https://data.opensanctions.org/datasets/latest/sanctions/targets.simple.csv",
    "opensanctions_peps.csv": "https://data.opensanctions.org/datasets/latest/peps/targets.simple.csv",
}


def download_csv(url: str, out_path: Path, limit: int = 300) -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "Nexus-Research/2.0"})
    rows = []
    with urllib.request.urlopen(req, timeout=30) as resp:
        text_stream = io.TextIOWrapper(resp, encoding="utf-8", errors="replace")
        reader = csv.DictReader(text_stream)
        fieldnames = reader.fieldnames or []
        for idx, row in enumerate(reader):
            if idx >= limit:
                break
            rows.append(row)

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Saved {len(rows)} records to {out_path}")
    return len(rows)


if __name__ == "__main__":
    for filename, url in SOURCES.items():
        try:
            download_csv(url, DATA_DIR / filename, limit=300)
        except Exception as exc:
            print(f"Warning: could not download {filename}: {exc}")
