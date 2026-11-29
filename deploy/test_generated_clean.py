#!/usr/bin/env python3
"""Fail when the committed generated assets are not what the generators produce.

The pipeline rewrites src/main/resources and src/generated from the author sources. Nothing used to
check that those rewrites were committed, so a generator could grow a new rule and the tree would
ship the previous rule indefinitely: the gate run regenerated first, then validated the fresh files,
and every check passed on output that was never committed. In practice that showed up as a gate run
leaving a dozen files modified, which every author then had to revert by hand to keep a PR clean.

This gate runs last in the pipeline, when the producers have already written everything, and asserts
the working tree is unchanged. A failure means: run the pipeline (mcmodel gate), commit the files it
lists, and stop treating "regenerate then revert" as normal.

The comparison is content-level (git diff / ls-files), so a stat-only or line-ending-only difference
that git would not commit does not fail the gate; an actual CRLF churn still does, because that is a
generator writing bytes .gitattributes will refuse to keep.
"""
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
WATCHED = ("src/main/resources", "src/generated")


def git(*args: str) -> tuple[int, str]:
    result = subprocess.run(["git", *args], cwd=PROJECT, capture_output=True, text=True)
    return result.returncode, result.stdout.strip()


def main() -> None:
    code, _ = git("rev-parse", "--is-inside-work-tree")
    if code != 0:
        print("not a git work tree: nothing to compare against, skipping")
        return
    if not any((PROJECT / path).exists() for path in WATCHED):
        print("no generated tree in this checkout: skipping")
        return

    _, tracked = git("diff", "--name-only", "--", *WATCHED)
    _, untracked = git("ls-files", "--others", "--exclude-standard", "--", *WATCHED)
    changed = [line for line in tracked.splitlines() if line.strip()]
    changed += [line for line in untracked.splitlines() if line.strip()]
    if not changed:
        print("generated tree matches its generators: " + ", ".join(WATCHED))
        return

    shown = "\n".join("  " + path for path in changed[:12])
    more = f"\n  ... and {len(changed) - 12} more" if len(changed) > 12 else ""
    print(f"{len(changed)} generated file(s) differ from what the generators just wrote:\n{shown}{more}")
    print("commit the pipeline output; do not revert it to keep a PR tidy", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
