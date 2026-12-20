"""Compare keyword and meaning search on labeled study-note queries."""

import argparse
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image

from backend.app.services.library import Library
from backend.app.services.semantic import search_model


FIXTURE = Path(__file__).with_name("fixtures") / "search_benchmark.json"


def expected_rank(pages: list[dict[str, str]], title: str) -> int | None:
    return next((rank for rank, page in enumerate(pages, 1) if page["title"] == title), None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    scan = BytesIO()
    Image.new("L", (32, 32), 255).save(scan, format="PNG")

    with TemporaryDirectory(prefix="notelens-search-evaluation-") as directory:
        library = Library(Path(directory) / "library.sqlite3")
        for page in fixture["pages"]:
            library.save(uuid4(), page["title"], page["transcript"], scan.getvalue(), page["subject"])
        try:
            model = search_model()
        except (FileNotFoundError, ImportError) as error:
            parser.exit(1, f"{parser.prog}: {error}\n")

        pages = library.search("")
        results = []
        for query in fixture["queries"]:
            title, text = query["expected_title"], query["text"]
            results.append({
                **query,
                "keyword_rank": expected_rank(library.search(text), title),
                "meaning_rank": expected_rank(model.rank(text, pages), title),
            })

    scores = {}
    for mode in ("keyword", "meaning"):
        ranks = [row[f"{mode}_rank"] for row in results]
        scores[mode] = {
            "hits_at_1": ranks.count(1),
            "hits_at_3": sum(rank is not None and rank <= 3 for rank in ranks),
            "mean_reciprocal_rank": sum(1 / rank for rank in ranks if rank is not None) / len(ranks),
        }
    print(json.dumps({"pages": len(pages), "queries": len(results), "scores": scores, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
