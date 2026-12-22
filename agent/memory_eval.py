"""The runbook search on recorded evidence (step 11.2, ADR 0034).

    uv run python memory_eval.py --model <folder with bge-base-en-v1.5> --run results/chaos-2026-12-18 --out out/memory
    uv run python memory_eval.py --fake --run results/chaos-2026-12-18    # the fake embedder: only checks the plumbing

--run: a graded run's folder (repeatable). --model: the embedding model's folder (what the agent's image has in
/opt/model). Writes retrieval.md to --out and prints it. A wrong answer is a result, not a failure.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.embedding import BgeEmbedder, Embedder, FakeEmbedder
from app.memory import LocalVectors, Memory, chunks_of
from app.memory_eval import EvalError, cases_of, evaluate, table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, action="append", required=True, help="a graded run's folder")
    parser.add_argument("--model", type=Path, help="the embedding model's folder")
    parser.add_argument("--fake", action="store_true", help="the fake embedder instead of the model")
    parser.add_argument("--runbooks", type=Path, default=Path(__file__).parents[1] / "docs" / "runbooks")
    parser.add_argument("--out", type=Path, help="folder for retrieval.md")
    args = parser.parse_args(argv)
    if bool(args.model) == args.fake:
        parser.error("give exactly one of --model and --fake")
    embedder: Embedder = FakeEmbedder() if args.fake else BgeEmbedder(str(args.model))
    memory = Memory(embedder, LocalVectors())
    chunks = chunks_of(args.runbooks)
    memory.index_runbooks(chunks)
    parts = [f"{len(chunks)} runbook sections from {args.runbooks}"]
    try:
        for run in args.run:
            parts.append(table(run.name, evaluate(memory, cases_of(run))))
    except EvalError as e:
        print(f"cannot evaluate: {e}", file=sys.stderr)
        return 1
    text = "\n\n".join(parts)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "retrieval.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
