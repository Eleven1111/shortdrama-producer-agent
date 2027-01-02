"""Compile fixed benchmark scripts into real provider job files. Always offline."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import runs, compile_manifest, flow_batch
else:
    import runs, compile_manifest, flow_batch


def build(out, suite="all"):
    specs = json.loads((runs.BENCHMARK/"structured.json").read_bytes())
    tasks = []
    errors = []
    checked = 0
    for case in runs.cases(out, suite=suite):
        name = case["case"]
        project = dict(meta={"aspect_ratio":"9:16", "backend":"flow"},
                       assets={"plate": {"path": "../"+case["ref"]}},
                       shots=[dict(specs[name], id=case["shot"], duration=case["duration_s"])])
        folder = out / name
        manifest = compile_manifest.compile_structured(project, folder)
        checks = manifest["shots"][0]["prompt_checks"]
        for dialect, report in checks.items():
            errors.extend(f"{name}/{dialect}: {error}" for error in report["errors"])
        for path in ("h3_shots","omni_jobs","flow_manifest","seedance_jobs"):
            job, = json.loads((folder/(path+".json")).read_bytes())
            if [flow_batch._sha256_file(folder/ref) for ref in job.get("refs",[])] != case["refs_sha"]:
                errors.append(f"{name}/{path}: wrong references")
            else:
                checked += 1
            if path == "omni_jobs":
                tasks.append(dict(case, prompt=job["prompt"], strategy="structured"))
    if not errors:
        (out/"structured_jobs.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2))
    return dict(cases=len(tasks), dialects_checked=len(tasks)*3, verified_ref_lists=checked, errors=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--suite", choices=runs.VALID_SUITES, default="all")
    args = parser.parse_args()
    report = build(args.out, suite=args.suite)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(bool(report["errors"]))
