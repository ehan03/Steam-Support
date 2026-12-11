import json
import re
import sys
from pathlib import Path

import requests
from fake_useragent import UserAgent

URL = "https://store.steampowered.com/charts/support"

ROOT = Path(__file__).resolve().parents[2]
DATA_FILE = ROOT / "data" / "data.jsonl"
LATEST_FILE = ROOT / "data" / "latest_snapshot.txt"


def fetch() -> dict:
    """Fetch and parse the current Steam support snapshot."""
    headers = {"User-Agent": UserAgent(platforms="desktop").random}

    r = requests.get(URL, headers=headers, timeout=30)
    r.raise_for_status()

    m = re.search(
        r'<script[^>]*id="valve-ssr-data"[^>]*>(.*?)</script>',
        r.text,
        re.DOTALL,
    )

    if not m:
        raise ValueError(
            "valve-ssr-data script not found "
            f"(page layout changed?) UA={headers['User-Agent']}"
        )

    for item in json.loads(m.group(1))["loaderData"]:
        d = json.loads(item) if isinstance(item, str) else item

        if isinstance(d, dict) and "rtLastUpdated" in d and "history" in d:
            return d

    raise ValueError("rtLastUpdated not found in loaderData")


def read_last_timestamp() -> int | None:
    """Read rtLastUpdated from the final non-empty JSONL record."""
    if not DATA_FILE.exists() or DATA_FILE.stat().st_size == 0:
        return None

    with DATA_FILE.open("rb") as f:
        f.seek(0, 2)
        position = f.tell() - 1

        # Skip trailing newlines or whitespace.
        while position >= 0:
            f.seek(position)
            if f.read(1) not in (b"\n", b"\r", b" ", b"\t"):
                break
            position -= 1

        if position < 0:
            return None

        # Find the beginning of the final line.
        while position >= 0:
            f.seek(position)
            if f.read(1) == b"\n":
                position += 1
                break
            position -= 1

        f.seek(position)
        line = f.readline().decode("utf-8").strip()

    if not line:
        return None

    return json.loads(line)["rtLastUpdated"]


def get_latest_timestamp() -> int | None:
    """
    Read the sidecar timestamp.

    If the sidecar doesn't exist, initialize it from the existing JSONL file.
    Also check the last JSONL record to recover if a previous run appended
    a snapshot but stopped before updating the sidecar.
    """
    latest = None

    if LATEST_FILE.exists():
        content = LATEST_FILE.read_text(encoding="utf-8").strip()
        if content:
            latest = int(content)

    if latest is None and DATA_FILE.exists():
        # One-time initialization for an existing backfill.
        timestamps = (
            json.loads(line)["rtLastUpdated"]
            for line in DATA_FILE.open(encoding="utf-8")
            if line.strip()
        )
        latest = max(timestamps, default=None)

    last_record = read_last_timestamp()

    if last_record is not None:
        latest = max(latest, last_record) if latest is not None else last_record

    if latest is not None:
        save_latest_timestamp(latest)

    return latest


def save_latest_timestamp(timestamp: int) -> None:
    """Atomically update the timestamp sidecar."""
    tmp = LATEST_FILE.with_suffix(".tmp")
    tmp.write_text(str(timestamp), encoding="utf-8")
    tmp.replace(LATEST_FILE)


def main() -> int:
    d = fetch()
    timestamp = d["rtLastUpdated"]

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

    latest = get_latest_timestamp()

    if latest is not None and timestamp <= latest:
        print(f"already have snapshot: {timestamp}")
        return 0

    # Append the original Steam object without additional fields.
    with DATA_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(d, separators=(",", ":"), ensure_ascii=False) + "\n")

    save_latest_timestamp(timestamp)

    print(f"added snapshot: {timestamp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
