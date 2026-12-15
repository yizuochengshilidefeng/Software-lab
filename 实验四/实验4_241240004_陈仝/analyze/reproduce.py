"""Reproduce the paired analysis in a NEW directory. Never patch the project."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "project"
ORDER = Path("meal_app/orders.py")
SAMPLES = json.loads((HERE / "samples.json").read_text("utf-8"))


def sources(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in sorted(folder.rglob("*")) if p.suffix in (".py", ".sql")}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(folder):
    files = {k: digest(v) for k, v in sources(folder).items()}
    return digest(json.dumps(files, sort_keys=True).encode())


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare(work):
    # Only write under a fresh directory. Refuse nesting inside the application.
    if PROJECT.resolve() in (work, *work.parents):
        raise ValueError("Choose a directory outside project")
    work.mkdir(parents=True, exist_ok=False)
    files = sources(PROJECT)
    for name in ("control", "injected"):
        for rel, data in files.items():
            target = work / name / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    path = work / "injected" / ORDER
    text = path.read_text("utf-8")
    locations = {}
    for sample in SAMPLES:
        lines = []
        for old, new in sample["edits"]:
            if text.count(old) != 1:
                raise ValueError(f"Ambiguous mutation: {old}")
            lines.append(text.count("\n", 0, text.index(old)) + 1)
            text = text.replace(old, new, 1)
        locations[sample["id"]] = lines
    path.write_bytes(text.encode())
    if len(locations) != 5 or sources(PROJECT) != sources(work / "control"):
        raise RuntimeError("Invalid sample or control")
    write(work / "manifest.json", {
        "file": ORDER.as_posix(), "locations": locations,
        "versions": {name: {"source_sha256": fingerprint(work / name),
                            "orders_sha256": digest((work / name / ORDER).read_bytes())}
                     for name in ("control", "injected")}})


def analyze(work):
    manifest = json.loads((work / "manifest.json").read_text("utf-8"))
    for name, hashes in manifest["versions"].items():
        folder = work / name
        for tool, args in [
            ("Pylint", ["-m", "pylint", "--persistent=n", "--reports=n", "--score=n",
                        "--disable=C,R", "--output-format=json", "run.py", "meal_app"]),
            ("Z3", [str(HERE / "Z3" / "verify.py")]),
            ("checks", [str(HERE / "check_cases.py")]),
        ]:
            if fingerprint(folder) != hashes["source_sha256"]:
                raise RuntimeError("Input changed")
            process = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *args],
                                     cwd=folder, capture_output=True, encoding="utf-8")
            if process.returncode and (tool != "Pylint" or process.returncode & ~6):
                raise RuntimeError(process.stderr + process.stdout)
            output = json.loads(process.stdout)
            write(work / f"{name}-{tool}.json", output)
            print(name, tool, len(output), hashes["orders_sha256"][:12])
        if fingerprint(folder) != hashes["source_sha256"]:
            raise RuntimeError("Input changed")
    if sources(PROJECT) != sources(work / "control"):
        raise RuntimeError("Project changed")
    # Replay the same solver witnesses against both variants in separate processes.
    for name in manifest["versions"]:
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "check_cases.py"),
               str(work / "injected-Z3.json")]
        replay = json.loads(subprocess.check_output(cmd, cwd=work / name, encoding="utf-8"))
        write(work / f"{name}-replay.json", replay)
        for case in ("checks", "replay"):
            observed = json.loads((work / f"{name}-{case}.json").read_text("utf-8"))
            for key in manifest["locations"]:
                if observed[key]["passed"] != (name == "control"):
                    raise AssertionError((name, case, key, observed[key]))
    print(work)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        directory = Path(sys.argv[1]).resolve()
    else:
        directory = Path(tempfile.mkdtemp(prefix="meal-analysis-")) / "pair"
    prepare(directory)
    analyze(directory)
