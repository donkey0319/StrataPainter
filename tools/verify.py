#!/usr/bin/env python3
"""One-command verification gate for agents and CI.

Static checks (always run, stdlib only, nothing in the repo is imported):
  1. syntax        - every Python source compiles
  2. boundaries    - ImGui is imported only by strata/app/ and strata/ui/
                     (docs/README.md invariant: engine/rendering never import ImGui)
  3. doc links     - relative Markdown links in README/AGENTS/docs resolve
  4. format version- projectio.VERSION matches what README and docs/README claim
  5. ai docs       - every doc named in strata/ai/tools.py DOCS exists
  6. code map      - modules named in docs/README.md exist under strata/
  7. dependencies  - every runtime requirement is upper-bounded or pinned,
                     dev tools are pinned, and the Python version stated in
                     README/docs matches the CI matrix; every runtime
                     requirement is pinned in packaging/constraints.txt
  8. blender files - every strata module that imports bpy is shipped as data
                     by both PyInstaller specs and listed in the self-check
  9. os portability - OS tests, OS-only APIs and hardcoded OS paths appear only
                     in strata/core/system.py (and the listed platform backends)

The ui lane runs the tracked verification/ui scenarios. If tests/qualify.py exists (it is git-ignored and stays local),
it is run with the requested lanes in --development mode. The documented
feature_check.py low-flow baseline failure is expected there; see
docs/TESTING.md. Use --static to skip the local suite (CI does this).

Usage:
  python tools/verify.py                 # static checks + local cpu lane
  python tools/verify.py --static        # static checks only
  python tools/verify.py --lanes gpu ui  # static + those local lanes
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILURES: list[str] = []


def report(name: str, problems: list[str]) -> None:
    if problems:
        FAILURES.extend(f"{name}: {p}" for p in problems)
        print(f"FAIL {name}")
        for problem in problems:
            print(f"     {problem}")
    else:
        print(f"PASS {name}")


def python_sources() -> list[Path]:
    sources = sorted((ROOT / "strata").rglob("*.py"))
    sources += sorted((ROOT / "examples").glob("*.py"))
    sources += sorted((ROOT / "tools").glob("*.py"))
    sources += [ROOT / "run.py", ROOT / "run_batch.py"]
    return [p for p in sources if p.exists()]


def check_syntax(sources: list[Path]) -> None:
    problems = []
    for path in sources:
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError as error:
            problems.append(f"{path.relative_to(ROOT)}: {error}")
    report("syntax", problems)


def check_boundaries(sources: list[Path]) -> None:
    problems = []
    for path in sources:
        rel = path.relative_to(ROOT)
        if rel.parts[:2] in (("strata", "app"), ("strata", "ui")):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name.split(".")[0] == "imgui_bundle" for name in names):
                problems.append(f"{rel} imports imgui_bundle outside app/ui")
    report("import boundaries", problems)


def check_doc_links() -> None:
    problems = []
    docs = [ROOT / "README.md", ROOT / "AGENTS.md", *sorted((ROOT / "docs").rglob("*.md"))]
    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
            url = match.group(1).strip().split("#")[0]
            if not url or "://" in url or url.startswith("mailto:"):
                continue
            if not (doc.parent / url).exists():
                problems.append(f"{doc.relative_to(ROOT)} -> {url}")
    report("doc links", problems)


def check_format_version() -> None:
    problems = []
    projectio = (ROOT / "strata/project/projectio.py").read_text(encoding="utf-8")
    match = re.search(r"^VERSION\s*=\s*(\d+)", projectio, re.M)
    if not match:
        report("format version", ["VERSION not found in strata/project/projectio.py"])
        return
    version = int(match.group(1))
    for doc in (ROOT / "README.md", ROOT / "docs/README.md"):
        text = doc.read_text(encoding="utf-8", errors="replace")
        for claim in re.finditer(r"VERSION`?\s+is\s+(\d+)", text):
            if int(claim.group(1)) != version:
                problems.append(
                    f"{doc.relative_to(ROOT)} says VERSION is {claim.group(1)}, code says {version}")
        for claim in re.finditer(r"accept v1[-\u2013]v(\d+)", text):
            if int(claim.group(1)) != version:
                problems.append(
                    f"{doc.relative_to(ROOT)} says readers accept up to v{claim.group(1)}, "
                    f"code VERSION is {version}")
    report("format version", problems)


def check_ai_docs() -> None:
    problems = []
    tree = ast.parse((ROOT / "strata/ai/tools.py").read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "DOCS" for t in node.targets):
            names = [n.value for n in ast.walk(node)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and re.fullmatch(r"[A-Z_]+", n.value)]
    if not names:
        problems.append("DOCS names not found in strata/ai/tools.py")
    for name in names:
        if not (ROOT / "docs" / f"{name}.md").exists():
            problems.append(f"docs/{name}.md named in ai_tools DOCS does not exist")
    report("ai docs", problems)


def check_code_map() -> None:
    problems = []
    for doc in ("docs/README.md", "docs/FEATURE_MAP.md", "docs/GOLDEN_FEATURE.md"):
        text = (ROOT / doc).read_text(encoding="utf-8", errors="replace")
        for name in sorted(set(re.findall(r"`([\w/]+\.py)`", text))):
            if name.startswith("tests/"):
                continue
            if (not (ROOT / "strata" / name).exists() and not (ROOT / name).exists()
                    and not any((ROOT / "strata").rglob(Path(name).name))):
                problems.append(f"{doc} names {name}, not found under strata/")
    report("code map", problems)


def check_dependencies() -> None:
    problems = []
    for name in ("requirements.txt", "requirements-managed.txt"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line and "==" not in line and "<" not in line:
                problems.append(f"{name}: {line} has no upper bound or pin")
    dev = ROOT / "requirements-dev.txt"
    if dev.exists():
        for line in dev.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line and "==" not in line:
                problems.append(f"requirements-dev.txt: {line} is not pinned")
    constraints = ROOT / "packaging/constraints.txt"
    pinned = {_dist(line.split("==")[0]) for line in _requirement_lines(constraints)
              if "==" in line}
    for line in _requirement_lines(ROOT / "requirements.txt"):
        name = _dist(re.split(r"[<>=!~\[;\s]", line, maxsplit=1)[0])
        if name not in pinned:
            problems.append(f"packaging/constraints.txt has no pin for {name}")
    ci = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
    matrix = re.search(r"python:\s*\[([^\]]+)\]", ci)
    versions = re.findall(r"3\.\d+", matrix.group(1)) if matrix else []
    for doc in ("README.md", "docs/README.md"):
        text = (ROOT / doc).read_text(encoding="utf-8", errors="replace")
        for claim in re.finditer(r"Python (3\.\d+)(?: or (3\.\d+))?", text):
            stated = [v for v in claim.groups() if v]
            if stated != versions:
                problems.append(
                    f"{doc} states Python {' or '.join(stated)}, CI matrix is {versions}")
    report("dependencies", problems)


def _requirement_lines(path: Path) -> list[str]:
    lines = (line.split("#")[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line]


def _dist(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name.strip()).lower()


def check_blender_files() -> None:
    problems = []
    needed = sorted(p.relative_to(ROOT / "strata").as_posix()
                    for p in (ROOT / "strata").rglob("*.py")
                    if re.search(r"^\s*import bpy\b", p.read_text(encoding="utf-8", errors="replace"), re.M))
    for listing in ("packaging/strata.spec", "packaging/strata_batch.spec", "strata/app/selfcheck.py"):
        text = (ROOT / listing).read_text(encoding="utf-8")
        problems += [f"{listing} does not list {name}" for name in needed if f'"{name}"' not in text]
    report("blender files", problems)


# Only these files may branch on the OS or touch OS-only APIs. Everything else
# calls strata.core.system, so behaviour is defined for Windows, macOS and Linux.
OS_LAYER = {"strata/core/system.py"}
OS_BACKENDS = {"strata/paint/tablet.py"}  # Windows Ink; other OSes use the documented fallback
OS_PATTERNS = [
    (r"\bos\.name\b|\bsys\.platform\b|\bplatform\.(system|win32_ver|mac_ver)\(", "OS test"),
    (r"\b(msvcrt|winreg|fcntl|windll|WinDLL)\b|\bstartfile\(|CREATE_NO_WINDOW|0x08000000", "OS-only API"),
    (r"[\"'][A-Za-z]:[\\\\/]", "drive-letter path"),
    (r"[\"'](WINDIR|SystemRoot|ProgramFiles[^\"']*|ProgramW6432)[\"']", "Windows-only variable"),
    (r"\.(exe|bat|cmd)[\"']", "Windows-only executable name"),
    (r"[\"']/(Applications|opt/homebrew|usr/local)\b", "OS-specific install path"),
]


def check_os_portability() -> None:
    problems = []
    files = python_sources() + sorted((ROOT / "verification").rglob("*.py"))
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        if name in OS_LAYER or name == "tools/verify.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            code = line.split("#", 1)[0]
            for pattern, what in OS_PATTERNS:
                if name in OS_BACKENDS and what == "OS-only API":
                    continue
                if re.search(pattern, code):
                    problems.append(f"{name}:{number}: {what}; use strata/core/system.py")
    report("os portability", problems)


def run_local_suite(lanes: list[str]) -> int:
    qualify = ROOT / "tests/qualify.py"
    if not qualify.exists():
        print("SKIP local suite (tests/qualify.py not present; it stays local)")
        return 0
    out = ROOT / ".artifacts" / "verify"
    command = [sys.executable, str(qualify), "--out", str(out),
               "--lanes", *lanes, "--development"]
    print(f"RUN  local suite lanes={','.join(lanes)} (known baseline: "
          "feature_check low-flow, see docs/TESTING.md)")
    return subprocess.run(command, cwd=ROOT).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--static", action="store_true",
                        help="static checks only; skip the local test suite")
    parser.add_argument("--lanes", nargs="+", default=["cpu"],
                        choices=["cpu", "gpu", "ui", "asset", "performance"],
                        help="local suite lanes (default: cpu)")
    args = parser.parse_args()

    sources = python_sources()
    check_syntax(sources + sorted((ROOT / "verification").rglob("*.py")))
    check_boundaries(sources)
    check_doc_links()
    check_format_version()
    check_ai_docs()
    check_code_map()
    check_dependencies()
    check_blender_files()
    check_os_portability()

    local_rc = 0 if args.static else run_local_suite(args.lanes)
    if not args.static and "ui" in args.lanes:
        print("RUN  UI scenarios, coverage, layout matrix and seeded interactions", flush=True)
        ui_rc = subprocess.run([sys.executable, "-m", "verification.ui", "--matrix", "--stress", "16"],
                               cwd=ROOT).returncode
        local_rc = local_rc or ui_rc

    if FAILURES or local_rc:
        print(f"\nVERIFY FAILED ({len(FAILURES)} static problem(s)"
              + (f", local suite exit {local_rc}" if local_rc else "") + ")")
        return 1
    print("\nVERIFY PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
