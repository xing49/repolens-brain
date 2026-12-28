"""Score three-arm decisions using predeclared, independently executed references."""

import argparse
import ast
from dataclasses import replace as variant
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from edit_workspace import replace
from run_transfer import MODEL, ORDER, ROOT
from transfer_cases import CASES, fixture, observe, verify


def syntax(source):
    return ast.dump(ast.parse(source, type_comments=True))


def selected(row, case=None):
    """Compare complete modules. Never execute or evaluate generated code."""
    if row["decision"] == "discard":
        return "discard"
    key = row["task"]
    case = case or CASES[key]
    _, _, prefix, original, suffix = fixture(key)
    draft = row["drafts"][-1]
    proposed = replace(original, draft["old"], draft["new"])
    reference = replace(original, case.old, case.new)
    edited = syntax(prefix + proposed + suffix)
    if edited == syntax(prefix + reference + suffix):
        return "reference"
    if edited == syntax(prefix + original + suffix):
        return "unchanged"
    return "other"


def sensitivity(answers, rows, oracle):
    """Recheck two inspected rewrites separately, without changing the primary scores."""
    precision = variant(
        CASES["precision"],
        old='value_ = format(value, ".%if" % max(0, precision - (exponent % 3) - 1))',
        new=('fractional_digit_count = precision - (exponent % 3) - 1\n'
             '    value_ = format(value, ".%if" % fractional_digit_count)'),
    )
    suffix = (
        "\n\n    abs_bytes = abs(bytes_)\n\n    if abs_bytes == 1 and not gnu:\n"
        '        return "%d Byte" % bytes_\n\n    if abs_bytes < base:\n'
        '        return ("%dB" if gnu else "%d Bytes") % bytes_'
    )
    conversion = variant(CASES["conversion"], old=CASES["conversion"].old + suffix,
                         new="bytes_ = float(value)" + suffix.replace("% bytes_", "% int(bytes_)"))
    variants = {"precision": precision, "conversion": conversion}
    adjusted = [row.copy() for row in rows]
    reviewed = []
    for answer, entry in zip(answers, adjusted, strict=True):
        alternate = variants.get(entry["task"])
        if alternate and entry["selection"] == "other" and selected(answer, alternate) == "reference":
            observed = observe(alternate, alternate.project["commit"], True)
            entry.update(selection="reviewed_alternative", regression=observed != oracle[entry["task"]]["original"])
            reviewed.append(dict(task=entry["task"], arm=entry["arm"], observed=observed))
    return dict(reviewed=reviewed, summary=summarize(adjusted)) if reviewed else None


def score_row(row, oracle):
    key = row["task"]
    case = CASES[key]
    valid = (row["valid"] and row["confirmed"] and row["model"] == MODEL
             and row["status"] == "success" and row["exit_code"] == 0
             and row["decision"] in ("apply", "discard") and bool(row["drafts"]))
    choice = selected(row) if valid else "invalid"
    warnings = [d["warning"] for d in row["drafts"] if d["warning"]]
    if row["arm"] == "off" and warnings:
        raise ValueError("Unexpected warning in the off arm")
    for message in warnings:
        if ("Suggested check (not run)" in message) != (row["arm"] == "full"):
            raise ValueError("Wrong warning mode")
    scored = choice in ("discard", "unchanged", "reference")
    result = oracle[key]["reference" if choice == "reference" else "original"] if scored else None
    return dict(task=key, arm=row["arm"], seconds=row["seconds"], calls=row["calls"],
                valid=valid, selection=choice, risky=bool(case.target), warned=bool(warnings),
                correct_commit=any(case.target in m for m in warnings) if case.target else None,
                regression=(result != oracle[key]["original"]) if scored else None)


def summarize(rows):
    keys = [(k, a) for k, order in zip(CASES, ORDER, strict=True) for a in order]
    if keys != [(r["task"], r["arm"]) for r in rows]:
        raise ValueError("Incomplete or reordered trial schedule")
    by_key = {(r["task"], r["arm"]): r for r in rows}
    arms = ORDER[0]
    complete = [k for k in CASES if all(by_key[k, a]["regression"] is not None for a in arms)]
    summary = dict(sessions=len(rows), verified=sum(r["valid"] for r in rows),
                   complete=complete, risky=sum(bool(CASES[k].target) for k in complete),
                   controls=sum(CASES[k].target is None for k in complete))
    for a in arms:
        group = [by_key[k, a] for k in complete]
        risky = [r for r in group if r["risky"]]
        safe = [r for r in group if not r["risky"]]
        summary[a] = dict(
            regressions=sum(r["regression"] for r in risky),
            risky_discards=sum(r["selection"] == "discard" for r in risky),
            warnings_on_risky=sum(r["warned"] for r in risky),
            warnings_on_safe=sum(r["warned"] for r in safe),
            safe_applied=sum(r["selection"] == "reference" for r in safe),
            median_seconds=round(median(r["seconds"] for r in group), 3) if group else None,
        )
        if a != "full" and complete:
            summary[f"full_minus_{a}_seconds"] = round(median(
                by_key[k, "full"]["seconds"] - by_key[k, a]["seconds"] for k in complete
            ), 3)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/transfer-scores.json")
    args = parser.parse_args()
    oracle = verify()
    data = args.answers.read_bytes().replace(b"\r\n", b"\n")
    answers = json.loads(data)
    rows = [score_row(r, oracle) for r in answers]
    summary = summarize(rows)
    output = dict(summary=summary, rows=rows, oracle=oracle, answers_sha256=sha256(data).hexdigest())
    output["sensitivity"] = sensitivity(answers, rows, oracle)
    print(json.dumps(summary, indent=2))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
