"""Compare keyword and hybrid retrieval using the distributed demo policies."""

import json
import tempfile
from pathlib import Path

from supportdesk.database import Database
from supportdesk.retrieval import Retriever

TICKETS = Path(__file__).with_name("tickets.json")


def main():
    cases = json.loads(TICKETS.read_text(encoding="utf-8"))
    covered = sum(case["expected"] is not None for case in cases)
    uncovered = len(cases) - covered

    data = Path("data")
    data.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="retrieval-benchmark-", dir=data) as directory:
        database = Database(Path(directory) / "bench.sqlite3")
        database.initialize()
        retrievers = [Retriever(database, "keyword"), Retriever(database, "hybrid", model_cache=data / "models")]
        for retriever in retrievers:
            print(f"\n{retriever.mode.title()} search", flush=True)
            top_one = top_three = no_matches = 0
            for case in cases:
                ticket, expected = case["ticket"], case["expected"]
                results = retriever.search(ticket)
                sections = [[source.title, source.section] for source in results]
                rank = sections.index(expected) + 1 if expected in sections else None
                if expected is None:
                    no_matches += not sections
                    score = "uncovered, no results" if not sections else "uncovered, false positive"
                else:
                    top_one += rank == 1
                    top_three += rank is not None and rank <= 3
                    score = f"rank {rank}" if rank else "not retrieved"
                first = " / ".join(sections[0]) if sections else "none"
                print(f"  {ticket} [{score}; first: {first}]")
            print(f"  Correct first {top_one}/{covered}; correct top three {top_three}/{covered}; "
                  f"uncovered empty {no_matches}/{uncovered}")


if __name__ == "__main__":
    main()
