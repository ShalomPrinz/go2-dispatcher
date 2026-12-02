"""Download the YOLO weights file (services/vision/docs/vision.md), only if missing.

    python -m services.vision.fetch_weights <absolute weights path>

Exit 0: the file exists or was downloaded. Exit 1: failed, one line on stderr. Exit 2: bad arguments."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

EXIT_FAILED = 1
EXIT_USAGE = 2


def fetch(path: Path) -> str:
    """Return a one-line status; raise RuntimeError with a one-line message on failure."""
    if path.is_file():
        return f"weights already present: {path}"
    try:
        from ultralytics.utils.downloads import GITHUB_ASSETS_NAMES, attempt_download_asset
    except ImportError:
        raise RuntimeError("ultralytics is not installed (uv sync --extra robot --extra vision)") from None
    if path.name not in GITHUB_ASSETS_NAMES:
        raise RuntimeError(f"unknown model name {path.name!r}: not an official ultralytics release asset")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Download beside the target under the real name, then rename: no partial file ever sits at ``path``.
    tmp_dir = Path(tempfile.mkdtemp(dir=path.parent, prefix=".fetch-"))
    try:
        try:
            attempt_download_asset(tmp_dir / path.name)
        except Exception as e:
            raise RuntimeError(f"download of {path.name} failed: {type(e).__name__}: {e}") from None
        if not (tmp_dir / path.name).is_file():
            raise RuntimeError(f"download of {path.name} produced no file")
        (tmp_dir / path.name).replace(path)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return f"weights downloaded: {path}"


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_absolute():
        print("usage: python -m services.vision.fetch_weights <absolute weights path>", file=sys.stderr)
        return EXIT_USAGE
    try:
        print(fetch(Path(argv[0])))
    except RuntimeError as e:
        print(f"fetch-weights: {e}", file=sys.stderr)
        return EXIT_FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
