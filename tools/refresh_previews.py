"""Apply the same preview renderer as the builders without republishing data."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from social_preview import catalog, with_preview, semantic_head, PREFIX, verified

def main():
    registry = json.loads((ROOT / "route_registry.json").read_text("utf8"))
    updated = 0
    for route in registry["routes"]:
        card = catalog().get(route["path"])
        if not card:
            continue
        path = ROOT / route["source_file"]
        source = path.read_text("utf8")
        # Refresh only registered metadata. Never migrate an unreviewed title.
        rendered = with_preview(semantic_head(source) if PREFIX in source else source)
        if card["title"] != route["title"]:
            raise SystemExit("Regenerate stale preview for " + route["path"])
        url = verified(card["file"], card["sha256"])
        if rendered.count('content="' + url + '"') != 2:
            raise SystemExit("Preview mismatch for " + route["path"])
        if source != rendered:
            path.write_text(rendered, "utf8", newline="\n")
            updated += 1
    print("Updated", updated, "route previews")

if __name__ == "__main__":
    main()
