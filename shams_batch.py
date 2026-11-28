"""Submit or collect one Shams JSONL batch by filename. Reuses jobs by input hash."""

import argparse
import fcntl
import hashlib
import json
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / "pilot-output/citations/shams"
JOBS = SHAMS / "jobs"


def write(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def run(client, path, submit):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    state = JOBS / (path.stem + ".json")
    if state.exists():
        old = json.loads(state.read_bytes())
        if old["sha256"] != digest:
            raise ValueError(f"Batch input changed for {path.name}")
        b = client.batches.retrieve(old["id"])
    else:
        if not submit:
            raise ValueError(f"No recorded submission for {path.name}")
        b = next(
            (
                b
                for b in client.batches.list(limit=100)
                if (b.metadata or {}).get("ganjoor_input") == digest
            ),
            None,
        )
        if b is None:
            with path.open("rb") as stream:
                upload = client.files.create(file=stream, purpose="batch")
            b = client.batches.create(
                input_file_id=upload.id,
                endpoint="/v1/chat/completions",
                completion_window="24h",
                metadata={"ganjoor_input": digest, "stage": path.stem},
            )
    record = dict(
        id=b.id,
        sha256=digest,
        input_file_id=b.input_file_id,
        status=b.status,
        counts=b.request_counts.model_dump() if b.request_counts else None,
        errors=b.errors.model_dump() if b.errors else None,
    )
    write(state, json.dumps(record, indent=2).encode())
    for kind, file_id in [("output", b.output_file_id), ("errors", b.error_file_id)]:
        dest = JOBS / (path.stem + "." + kind + ".jsonl")
        if file_id and not dest.exists():
            write(dest, client.files.content(file_id).content)
    print(json.dumps(record))
    return b.status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("filename", type=Path)
    parser.add_argument("--submit", action="store_true")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    JOBS.mkdir(exist_ok=True)
    with (JOBS / ".lock").open("a") as lock, OpenAI(timeout=120) as client:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run(client, args.filename, args.submit)
