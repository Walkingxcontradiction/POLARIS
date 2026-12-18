"""Bake the validation report into artifacts/validation_report.json.

Run from the backend directory or the repository root:

    python backend/build_validation.py

Reads artifacts/validation_table.json (built by build_reference_data.py) and
runs the fixed-seed cross-validation in kangri_core.validation. The report is
deterministic for a given table and seed; /v1/validation serves it instantly.
""" 
from __future__ import annotations
import hashlib, json, sys, time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from kangri_core.validation import run_validation

def main() -> None:
    out = BACKEND / "artifacts"
    t0 = time.time()
    report = run_validation(out)
    if not report.get("available"):
        raise SystemExit(f"validation did not run: {report.get('reason')}")
    table = out / "validation_table.json"
    report["source_table_sha256_12"] = hashlib.sha256(table.read_bytes()).hexdigest()[:12]
    report["baked_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    report["bake_seconds"] = round(time.time() - t0, 1)
    target = out / "validation_report.json"
    target.write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    print("wrote", target.name, "in", report["bake_seconds"], "s;",
          "rows", report["dataset"]["n_rows"], "; headline", report["headline"])

if __name__ == "__main__":
    main()
