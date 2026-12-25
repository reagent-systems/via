#!/usr/bin/env python3
"""diffcomment: every board a branch changed, as 1 Markdown file a workflow can put on the pull request.

    python3 tools/ci/diffcomment.py --base origin/main --out diff.md [--repo .] [--pictures DIR]

The boards are the committed `.kicad_pcb` files that differ between the working tree and the point where
the branch left `--base`; each is compared by tools/boarddiff.py, as `workcenter diff` does. This posts
nothing and opens no connection: the workflow sends the file or does not. Its first line is MARKER, by
which a workflow finds its own comment again and rewrites it. Exit 0 written, 2 the base cannot be read
or a board cannot (the file names it).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import boarddiff  # noqa: E402
import hostos  # noqa: E402

MARKER = "<!-- workcenter diff -->"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="diffcomment", description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=".", help="the board repository (default: this folder)")
    ap.add_argument("--base", required=True, help="the branch the pull request goes to, as origin/main")
    ap.add_argument("--out", required=True, help="the Markdown file to write")
    ap.add_argument("--pictures", help="also write each board's picture here, as <board's path>.svg")
    args = ap.parse_args(argv)
    top = boarddiff.git(Path(args.repo), "rev-parse", "--show-toplevel")
    base = boarddiff.commit_of(Path(args.repo), args.base)
    fork = boarddiff.git(Path(args.repo), "merge-base", base, "HEAD") if base else None
    if not top or not fork:
        print(
            f"diffcomment: {args.base} and the checked out commit share no history here; check out with "
            "fetch-depth: 0",
            file=sys.stderr,
        )
        return 2
    repo, sha = Path(top.decode().strip()), fork.decode().strip()
    listed = boarddiff.git(repo, "diff", "--name-only", "--no-renames", "-z", sha, "--", "*.kicad_pcb") or b""
    code, said = 0, []
    for name in sorted(n for n in listed.decode("utf-8", "replace").split("\0") if n):
        pcb = repo / name
        head = f"### Board diff: {boarddiff.code(name)}, "
        there = boarddiff.git(repo, "cat-file", "-e", f"{sha}:{name}") is not None
        try:
            if not pcb.is_file():
                said.append(head + "removed\n")
            elif not there:
                parts = len(boarddiff.read_board(boarddiff.board_text(pcb.read_bytes())).parts)
                said.append(head + f"new board, {boarddiff.plural(parts, 'part')}\n")
            else:
                report, svg = boarddiff.make(pcb, sha)
                report["before"]["as"], report["after"]["board"] = args.base, name
                said.append(boarddiff.markdown(report))
                if args.pictures:
                    to = Path(args.pictures) / f"{name}.svg"
                    to.parent.mkdir(parents=True, exist_ok=True)
                    hostos.write_text(to, svg)
        except boarddiff.Unreadable as exc:
            said.append(head + f"not compared: {boarddiff.code(str(exc))}\n")
            print(f"diffcomment: {name}: {exc}", file=sys.stderr)
            code = 2
    if not said:
        said.append("No board changed.\n")
    hostos.write_text(args.out, MARKER + "\n" + "\n".join(said))
    return code


if __name__ == "__main__":
    sys.exit(main())
