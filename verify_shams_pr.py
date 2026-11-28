"""Verify every changed upstream JSON field and report counts and Batch token costs."""

import csv, json, subprocess, collections
from shams_batch import SHAMS, JOBS, write
from review_shams import sources, key
from enrich_shams import ayah, load_edition
from quran_retrieval import AR


def main():
    corpus = sources()
    arabic_edition = load_edition(AR)
    up = SHAMS / "upstream"
    original = {key(r): r for r in csv.DictReader((SHAMS / "enriched.csv").open())}
    rows = {key(r): r for r in csv.DictReader((SHAMS / "reviewed.csv").open())}
    assert list(rows) == list(original)
    stats = collections.Counter()
    extras = 0
    for k, r in rows.items():
        old = original[k]
        assert (
            r["original_meaning"] == old["original_meaning"]
            and r["human_meaning"] == old["human_meaning"]
        )
        if r["verification_status"] == "supported":
            ref = r["reference"]
            surah, number = map(int, ref.split(":"))
            name, text = ayah(arabic_edition, surah, number)
            assert (r["surah_name"], r["ayah_number"], r["arabic"]) == (
                name,
                str(number),
                text,
            )
            assert r["arabic"] == corpus[ref][2] and r["fooladvand"] == corpus[ref][1]
            assert any(r["verified_span"] in h for h in json.loads(r["hemistichs"]))
            # the appended meaning quotes every ayah the couplet takes up, in Quran order
            refs = sorted({ref, *filter(None, r.get("extra_references", "").split(";"))},
                          key=lambda x: tuple(map(int, x.split(":"))))
            block = ""
            for x in refs:
                s_, n_ = map(int, x.split(":"))
                nm, tx = ayah(arabic_edition, s_, n_)
                assert tx == corpus[x][2]
                num = str(n_).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
                block += f"\n\nسورهٔ {nm}، آیهٔ {num}\n«{tx}»\nترجمهٔ فولادوند: «{corpus[x][1]}»"
            assert r["meaning"] == r["original_meaning"] + block
            extras += len(refs) - 1
        else:
            assert not r["reference"] and not r.get("extra_references") and r["meaning"] == r["original_meaning"]
        stats[r["verification_status"]] += 1
    checks = json.loads((SHAMS / "patch-checks.json").read_bytes())
    expected = {
        k: r
        for k, r in rows.items()
        if r["verification_status"] == "supported" and k not in checks["skipped"]
    }
    with (SHAMS / "shams-citations.csv").open(encoding="utf-8", newline="") as f:
        exported = list(csv.DictReader(f))
    assert [key(r) for r in exported] == list(expected)
    for r in exported:
        assert all(expected[key(r)][field] == value for field, value in r.items())
    base = checks["upstream"]
    files = subprocess.check_output(
        ["git", "diff", "--name-only", base, "--"], cwd=up, text=True
    ).splitlines()
    seen = set()
    for filename in files:
        assert filename.startswith("poets/moulavi/shams/") and filename.endswith(
            ".json"
        )
        old = json.loads(
            subprocess.check_output(["git", "show", f"{base}:{filename}"], cwd=up)
        )
        now = json.loads((up / filename).read_bytes())
        for a, b in zip(old["Verses"], now["Verses"], strict=True):
            if a != b:
                k = f"{old['Id']}:{a['CoupletIndex']}"
                assert k not in seen
                r = expected[k]
                assert (
                    not r["human_meaning"]
                    and a["CoupletSummary"] == "هوش مصنوعی: " + r["original_meaning"]
                )
                assert b["CoupletSummary"] == "هوش مصنوعی: " + r["meaning"]
                seen.add(k)
                a["CoupletSummary"] = b["CoupletSummary"]
        assert old == now
    assert (
        seen == expected.keys()
        and len(seen) == checks["appended"]
        and len(files) == checks["files"]
    )
    usage = collections.Counter()
    for p in JOBS.glob("*.output.jsonl"):
        for line in p.read_text().splitlines():
            resp = json.loads(line).get("response") or {}
            u = (resp.get("body") or {}).get("usage") or {}
            usage["input"] += u.get("prompt_tokens", 0)
            usage["output"] += u.get("completion_tokens", 0)
            usage["cached"] += (u.get("prompt_tokens_details") or {}).get(
                "cached_tokens", 0
            )
    cost = (
        (usage["input"] - usage["cached"]) * 1.25
        + usage["cached"] * 0.125
        + usage["output"] * 7.5
    ) / 1e6
    audit = {
        json.loads(l)["custom_id"]
        for l in (SHAMS / "batch-audit.jsonl").read_text().splitlines()
    }
    audit_counts = collections.Counter(
        (original[k]["enrichment_status"], rows[k]["verification_status"])
        for k in audit
    )
    report = {
        "status_counts": stats,
        "extra_ayahs": extras,
        "expected_edits": len(expected),
        "verified_edits": len(seen),
        "files": len(files),
        "audit_outcomes": {"/".join(k): v for k, v in audit_counts.items()},
        "batch_tokens": usage,
        "estimated_batch_usd": round(cost, 4),
    }
    write(SHAMS / "verification-report.json", json.dumps(report, indent=2).encode())
    print(report)


if __name__ == "__main__":
    main()
