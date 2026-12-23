#!/usr/bin/env python3
"""Check a local integration range without modifying Git. Emit a TSV in acceptance order."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

ISSUE = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]*-[1-9][0-9]*(?![A-Za-z0-9_])")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Git checkout, including a subdirectory")
    parser.add_argument("--base", required=True, help="commit immediately before this batch")
    parser.add_argument("--head", default="HEAD", help="end of the local integration range")
    parser.add_argument(
        "--scope", action="append", default=[], help="allowed repo-relative path (repeatable)"
    )
    parser.add_argument("issues", nargs="+", help="expected issue IDs, in acceptance order")
    args = parser.parse_args()
    if len(set(args.issues)) != len(args.issues) or any(not ISSUE.fullmatch(i) for i in args.issues):
        parser.error("provide distinct issue IDs, for example DEMO-11 DEMO-12")
    scopes = [PurePosixPath(p) for p in args.scope]
    if any(not p.parts or p.is_absolute() or ".." in p.parts for p in scopes):
        parser.error("--scope must name a repo-relative path without '..'")

    def git(*params):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", args.repo, *params],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
        return os.fsdecode(result.stdout)

    def resolve(rev):
        return git("rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()

    base, head = resolve(args.base), resolve(args.head)
    if git("merge-base", base, head).strip() != base:
        raise ValueError("base is not an ancestor of head")
    commits = git("rev-list", "--reverse", base + ".." + head).splitlines()
    problems, rows = [], {}
    for sha in commits:
        parents, _, title = git("show", "-s", "--format=%P%n%s", sha).rstrip("\n").partition("\n")
        if len(parents.split()) != 1:
            problems.append(f"{sha[:11]}: unexpected merge or root commit")
            continue
        if title.startswith(("fixup!", "squash!", "amend!")):
            problems.append(f"{sha[:11]}: unfinished fixup")
        keys = ISSUE.findall(title)
        if len(keys) != 1 or keys[0] not in args.issues:
            problems.append(f"{sha[:11]}: expected one in-scope issue in {title!r}")
        elif keys[0] in rows:
            problems.append(f"{sha[:11]}: duplicate {keys[0]} (also {rows[keys[0]][0][:11]})")
        else:
            rows[keys[0]] = (sha, title)
        files = git(
            "diff-tree", "-r", "-z", "--no-commit-id", "--name-only",
            "--no-renames", "--no-relative", parents, sha, "--",
        ).split("\0")
        if not any(files):
            problems.append(f"{sha[:11]}: empty commit")
        for name in filter(None, files):
            path = PurePosixPath(name)
            if scopes and not any(s == path or s in path.parents for s in scopes):
                problems.append(f"{sha[:11]}: out of scope {name!r}")
    problems.extend(f"missing {issue}" for issue in args.issues if issue not in rows)
    if problems:
        raise ValueError("\n".join(problems))
    print("issue\tcommit\ttitle")
    for issue in args.issues:
        sha, title = rows[issue]
        print(issue, sha, title.replace("\t", " "), sep="\t")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(os.fsdecode(error.stderr).strip() or "Git could not inspect the selected history")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
