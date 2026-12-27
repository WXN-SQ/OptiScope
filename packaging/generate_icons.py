"""Reproducibly derive the lightweight runtime icons from the design master."""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MASTER = PROJECT_ROOT / "assets" / "design" / "optiscope_icon_master.png"
DEFAULT_PNG = PROJECT_ROOT / "assets" / "icons" / "optiscope_icon.png"
DEFAULT_ICO = PROJECT_ROOT / "assets" / "icons" / "optiscope_icon.ico"
ICON_SIZES = (16, 32, 48, 64, 128, 256)


def generate_icons(master_path: Path, png_path: Path, ico_path: Path) -> None:
    """Generate a 256 px RGBA PNG and six-frame PNG-compressed ICO."""

    with Image.open(master_path) as source:
        master = source.convert("RGBA")
    if master.size != (2000, 2000):
        raise ValueError(f"Expected a 2000x2000 master, found {master.size!r}")

    runtime = master.resize((256, 256), Image.Resampling.LANCZOS)
    # A deterministic palette reduction removes imperceptible resampling noise. Converting
    # back to RGBA preserves the runtime asset contract while keeping it compact.
    runtime = runtime.quantize(colors=32, method=Image.Quantize.FASTOCTREE).convert("RGBA")

    png_path.parent.mkdir(parents=True, exist_ok=True)
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    runtime.save(png_path, format="PNG", optimize=True, compress_level=9)
    runtime.save(
        ico_path,
        format="ICO",
        sizes=[(size, size) for size in ICON_SIZES],
        bitmap_format="png",
    )


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--png", type=Path, default=DEFAULT_PNG)
    parser.add_argument("--ico", type=Path, default=DEFAULT_ICO)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _argument_parser().parse_args(argv)
    generate_icons(args.master.resolve(), args.png.resolve(), args.ico.resolve())
    png_size = args.png.stat().st_size
    ico_size = args.ico.stat().st_size
    print(f"PNG: {args.png.resolve()} ({png_size} bytes)")
    print(f"ICO: {args.ico.resolve()} ({ico_size} bytes)")
    print(f"Total: {png_size + ico_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
