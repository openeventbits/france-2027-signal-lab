"""Build small dashboard portraits from the original PNGs with ImageMagick 7.

Run manually after adding or replacing a portrait. Commit the outputs. Existing
deployments and publication workflows do not need an image-processing runtime.
"""
from pathlib import Path
import subprocess

from candidate_portraits import load_candidate_portraits

ROOT = Path(__file__).resolve().parent


def main():
    files = sorted(set(load_candidate_portraits(ROOT / "index.html").values()))
    for path in files:
        source = ROOT / path.lstrip("/")
        for size in (96, 192):
            output = source.parent / "thumbs" / f"{source.stem}-{size}.webp"
            output.parent.mkdir(exist_ok=True)
            data = subprocess.check_output([
                "magick", str(source), "-auto-orient", "-colorspace", "sRGB",
                "-strip", "-resize", f"{size}x{size}>", "-quality", "82", "webp:-",
            ])
            if not output.exists() or data != output.read_bytes():
                output.write_bytes(data)
    print(f"Built {len(files)} portrait pairs")


if __name__ == "__main__":
    main()
