"""Check the five fixed conversion labels in each first-parent Git diff."""

import json
from pathlib import Path
import warnings

from git import Repo

from check_lineage import CACHE, ROOT, definition
from run import checkout


def inspect(case, row, project):
    path, old_path = case["path"], case["old_path"]
    current, prior = case["name"], case["old_name"]
    with Repo(checkout(project, CACHE)) as repo:
        event = repo.commit(case["revision"])
        parent = event.parents[0]
        if event.hexsha != row["event"]:
            raise ValueError(f"Wrong revision for {current}")
        old = definition(parent, old_path, prior)
        new = definition(event, path, current)
        for commit, filename, name in [(event, old_path, prior), (parent, path, current)]:
            try:
                definition(commit, filename, name)
            except KeyError:
                continue
            raise ValueError(f"Expected a scope boundary at {filename} {name}")

        def location(commit, filename, node):
            return dict(commit=commit.hexsha, path=filename, line=node.lineno, end=node.end_lineno)

        result = dict(repo=case["repo"], name=current, prior_name=prior,
                      parent=location(parent, old_path, old), event=location(event, path, new),
                      outcome=row["outcome"], status=row["status"])
        if row["status"] != "partial":
            raise ValueError(f"Unsafe coverage at {current}")
        if (row["outcome"] != "hit" or row["observed_path"] != old_path or row["observed_name"] != prior
                or row.get("link") != "inferred_receiver_change" or not row.get("lineage_evidence")):
            raise ValueError(f"Unexpected link for {current}")
        if row.get("previous_commit") != parent.hexsha or row.get("previous_line") != old.lineno:
            raise ValueError(f"Missing first-parent location at {current}")
        result["evidence"] = row["lineage_evidence"]
        if row["earlier"]:
            repo.git.merge_base("--is-ancestor", row["earlier_commit"], parent.hexsha)
            result["earlier_commit"] = row["earlier_commit"]
        return result


def main():
    fixtures = json.loads(Path(__file__).with_name("lineage-heldout-dev14.json").read_bytes())
    fixed = ROOT / "outputs/benchmark/lineage-fixed-working.json"
    if not fixed.exists():
        raise FileNotFoundError("Run python benchmarks/check_lineage.py --fixed first")
    records = json.loads(fixed.read_bytes())
    cases = [c for c in fixtures["cases"] if c["group"] == "conversion"]
    if len(cases) != 5:
        raise ValueError("Expected five conversions")
    baseline = json.loads(Path(__file__).with_name("lineage-dev14.json").read_bytes())["after"]["cases"]
    results = []
    for case in cases:
        row, = (x for x in records["functions"]["cases"] if x["repo"] == case["repo"]
                and x["event"].startswith(case["revision"]) and x["name"] == case["name"])
        prior, = (x for x in baseline if x["repo"] == row["repo"] and x["event"] == row["event"]
                  and x["name"] == row["name"])
        if prior["outcome"] != "miss":
            raise ValueError(f"Unexpected baseline at {row['name']}")
        result = inspect(case, row, fixtures["projects"][case["repo"]])
        results.append(dict(dev14_status=prior["status"], **result))
    if sum(x["dev14_status"] == "complete" for x in results) != 4:
        raise ValueError("Expected four complete misses and one partial miss in dev14")
    output = fixed.with_name("lineage-parents-working.json")
    output.write_text(json.dumps(dict(version=records["version"], cases=results), indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    print(f"Verified {len(results)} pairs of definitions in {output}")


if __name__ == "__main__":
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        main()
