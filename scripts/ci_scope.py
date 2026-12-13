"""Only skip paid calls and Render releases for known non-runtime changes."""
import os
import subprocess
from pathlib import PurePosixPath


def runtime_change(paths):
    for name in paths:
        p = PurePosixPath(name)
        if name in {"README.md", "journey_eval.py", "data/journey-holdout.json",
                    "data/journey-evaluation-cases.md", "scripts/compare_holdout.py",
                    "scripts/ci_scope.py", ".github/workflows/platform.yml"}:
            continue
        if p.parts[:1] in {("tests",), ("reports",), ("docs",)} or p.parts[:2] == ("ops", "cloud"):
            continue
        return True
    return False


if __name__ == "__main__":
    base = os.environ.get("DIFF_BASE", "")
    if not base or not base.strip("0"):
        print("runtime=true")
    else:
        # PR checkout is the merge commit. Compare its tree to the base tree.
        diff = subprocess.check_output(["git", "diff", "--no-renames", "--name-only",
                                        "-z", base, "HEAD", "--"])
        paths = [os.fsdecode(p) for p in diff.split(b"\0") if p]
        print("runtime=" + str(runtime_change(paths)).lower())
