"""Create and check a Git patch from reviewed Shams results against a clean upstream checkout."""

import copy
import csv
import difflib
import json
import re
import subprocess
from collections import defaultdict, Counter
from pathlib import Path
from urllib.parse import urlparse

from shams_batch import SHAMS, write

AI = "هوش مصنوعی: "
FIELD = re.compile(r'(?m)^[ \t]*"CoupletSummary": ("(?:[^"\\]|\\.)*")')
UPSTREAM = SHAMS / "upstream"


def update_poem(raw, rows):
    original = json.loads(raw)
    verses = original["Verses"]
    expected = copy.deepcopy(original)
    positions = [i for i, v in enumerate(verses) if "CoupletSummary" in v]
    matches = list(FIELD.finditer(raw))
    if len(matches) != len(positions) or any(
        json.loads(m[1]) != verses[i]["CoupletSummary"]
        for m, i in zip(matches, positions)
    ):
        raise ValueError("Unrecognized upstream JSON formatting")
    fields = dict(zip(positions, matches))
    additions = {}
    skipped = {}
    for r in rows:
        k = f"{r['poem_id']}:{r['couplet_index']}"
        if (
            original["Id"] != int(r["poem_id"])
            or original["FullUrl"] != urlparse(r["url"]).path
        ):
            skipped[k] = "upstream_poem_changed"
            continue
        indices = [
            i
            for i, v in enumerate(verses)
            if v.get("CoupletIndex") == int(r["couplet_index"])
        ]
        summary = [i for i in indices if i in fields]
        if r["human_meaning"] or any(
            not (verses[i]["CoupletSummary"] or "").startswith(AI) for i in summary
        ):
            skipped[k] = "human_or_unmarked_summary"
            continue
        if [verses[i]["Text"] for i in indices] != json.loads(r["hemistichs"]):
            skipped[k] = "verse_text_changed"
            continue
        if (
            len(summary) != 1
            or verses[summary[0]]["CoupletSummary"] != AI + r["original_meaning"]
        ):
            skipped[k] = "missing_or_changed_summary"
            continue
        if (
            not r["meaning"].startswith(r["original_meaning"] + "\n\n")
            or not r["arabic"]
            or not r["fooladvand"]
        ):
            raise ValueError(f"Invalid append for {k}")
        i = summary[0]
        if i in additions:
            raise ValueError(f"Duplicate key {k}")
        suffix = r["meaning"][len(r["original_meaning"]) :]
        additions[i] = json.dumps(suffix, ensure_ascii=False)[1:-1]
        expected["Verses"][i]["CoupletSummary"] += suffix
    out = raw
    for i in sorted(additions, reverse=True):
        at = fields[i].end(1) - 1
        out = out[:at] + additions[i] + out[at:]
    if json.loads(out) != expected:
        raise ValueError("Unexpected field change")
    return out, skipped


def main():
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=UPSTREAM).strip():
        raise ValueError("Generate the patch against a clean upstream checkout")
    base = subprocess.check_output(
        ["git", "rev-parse", "origin/main"], cwd=UPSTREAM, text=True
    ).strip()
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=UPSTREAM, text=True
        ).strip()
        != base
    ):
        raise ValueError("Generate the patch from the upstream base revision")
    with (SHAMS / "reviewed.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["verification_status"] == "supported"]
    by_file = defaultdict(list)
    for row in rows:
        url = urlparse(row["url"])
        if (
            url.netloc != "ganjoor.net"
            or not url.path.startswith("/moulavi/shams/")
            or ".." in Path(url.path).parts
        ):
            raise ValueError("Invalid Shams URL")
        by_file["poets" + url.path + ".json"].append(row)
    changes = []
    skipped = {}
    count = 0
    for name, group in sorted(by_file.items()):
        path = UPSTREAM / name
        if not path.exists():
            skipped.update(
                {f"{r['poem_id']}:{r['couplet_index']}": "missing_file" for r in group}
            )
            continue
        old = path.read_bytes().decode()
        new, rejected = update_poem(old, group)
        skipped.update(rejected)
        if new != old:
            count += 1
            changes.extend(
                difflib.unified_diff(
                    old.splitlines(True), new.splitlines(True), "a/" + name, "b/" + name
                )
            )
    patch = SHAMS / "shams-ganjoor-data.patch"
    write(patch, "".join(changes).encode())
    if changes:
        subprocess.run(
            ["git", "apply", "--check", str(patch)], cwd=UPSTREAM, check=True
        )
    output = SHAMS / "shams-citations.csv"
    tmp = output.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "poem_id",
                "couplet_index",
                "url",
                "hemistichs",
                "verified_span",
                "reference",
                "extra_references",
                "surah_name",
                "ayah_number",
                "arabic",
                "fooladvand",
                "original_meaning",
                "meaning",
                "source_url",
            ],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(
            row
            for row in rows
            if f"{row['poem_id']}:{row['couplet_index']}" not in skipped
        )
    tmp.replace(output)
    result = {
        "upstream": base,
        "supported": len(rows),
        "appended": len(rows) - len(skipped),
        "files": count,
        "skipped": skipped,
    }
    write(SHAMS / "patch-checks.json", json.dumps(result, indent=2).encode())
    print(
        {k: v for k, v in result.items() if k != "skipped"}, Counter(skipped.values())
    )


if __name__ == "__main__":
    main()
