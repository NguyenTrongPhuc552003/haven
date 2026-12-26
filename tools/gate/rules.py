# SPDX-License-Identifier: Apache-2.0
"""Severity mapping: one parser per tool, from the tool's output text to
findings. Pure functions over text, so the tests feed recorded outputs.
The scale is BLOCKER, CRITICAL, MAJOR, MINOR, INFO (docs/quality/gate.md)."""
import csv
import io
import json
import os
import re

from findings import Finding

# ---- the engine's own scan: secrets, personal names, absolute paths ----

SECRETS = (
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)PRIVATE KEY-----")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)
# /Users/<name>/ or /home/<name>/ with a real name; the placeholders the records
# use (user, runner, <login>) and documentation ellipses do not match
ABS_PATH = re.compile(r"/(?:Users|home)/(?!user\b|runner\b|ubuntu\b)[A-Za-z][A-Za-z0-9._-]*/")
MAC_HOST = re.compile(r"@[A-Za-z0-9][A-Za-z0-9-]*\.local\b")


def scan_text(path, text, private_names=()):
    """BLOCKER findings for secrets, absolute home paths, Mac host names and
    the names in private_names (set only on the owner's machine)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for rule, rx in SECRETS:
            if rx.search(line):
                out.append(Finding("scan", rule, path, n, "BLOCKER", "secret pattern", code=line))
        if ABS_PATH.search(line):
            out.append(Finding("scan", "absolute-home-path", path, n, "BLOCKER",
                               "absolute home path (use a relative path or user)", code=line))
        if MAC_HOST.search(line):
            out.append(Finding("scan", "mac-host-name", path, n, "BLOCKER",
                               "Mac host name (use user@host)", code=line))
        for name in private_names:
            if name and name in line:
                out.append(Finding("scan", "private-name", path, n, "BLOCKER",
                                   "a name listed in GATE_PRIVATE_NAMES", code=line))
    return out


# ---- workflows: a run step piped without pipefail (A3-X1) ----

PIPE = re.compile(r"(?<![|])\|(?![|])")
QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def _default_shell(node):
    return (((node or {}).get("defaults") or {}).get("run") or {}).get("shell")


def _bare_pipe_lines(run):
    """The lines of a run script with a pipe outside quotes and comments."""
    return [ln.strip() for ln in run.splitlines()
            if not ln.strip().startswith("#") and PIPE.search(QUOTED.sub("", ln))]


# `set -o pipefail`, `set -eo pipefail`, `set -euo pipefail`, ... and the
# `+o` that turns it off; a comment or a word in a string is neither (R4-5)
SET_PIPEFAIL = re.compile(r"^\s*set\s+(?:-[a-zA-Z]*o|-o)\s+pipefail\b")
UNSET_PIPEFAIL = re.compile(r"^\s*set\s+\+o\s+pipefail\b")


def _unguarded_pipe(run, on):
    """The first line that pipes while pipefail is off, reading the script
    in order from ON (the shell's own setting); None when every pipe is
    guarded."""
    for ln in run.splitlines():
        code = ln.strip()
        if code.startswith("#"):
            continue
        if SET_PIPEFAIL.search(code):
            on = True
        elif UNSET_PIPEFAIL.search(code):
            on = False
        elif not on and PIPE.search(QUOTED.sub("", code.split(" #")[0])):
            return code
    return None


def _shell_pipefail(shell):
    """Whether a step's shell runs with pipefail, and whether it is a POSIX
    shell at all: GitHub's `bash` is `bash -eo pipefail {0}`; any other
    bash or sh, a path included (`/bin/bash -e {0}`), has it only when it
    says so (R4-5)."""
    if not shell:
        return False, True  # GitHub's default, bash -e {0}
    words = shell.split()
    name = words[0].rsplit("/", 1)[-1]
    if name not in ("bash", "sh"):
        return False, False  # pwsh, python, cmd: no POSIX pipe status
    return shell == "bash" or "pipefail" in words, True


def _step_findings(path, text, jname, steps, inherited):
    out = []
    for i, step in enumerate(steps or [], 1):
        run = step.get("run") if isinstance(step, dict) else None
        if not isinstance(run, str):
            continue
        shell = step.get("shell") or inherited
        on, posix = _shell_pipefail(shell)
        if not posix:
            continue
        first = _unguarded_pipe(run, on)
        if first is None:
            continue
        line = next((n for n, t in enumerate(text.splitlines(), 1) if first in t), 0)
        name = step.get("name") or f"step {i}"
        out.append(Finding("workflows", "pipefail", path, line, "MAJOR",
                           f"job {jname}, '{name}': a pipe under {shell or 'bash -e {0}'} "
                           "(no pipefail: a failing command before the pipe passes); use shell: bash",
                           code=first))
    return out


# ---- workflows: a job with a write token runs an action by tag (A4-X1) ----

PINNED = re.compile(r"@[0-9a-f]{40}$")


def _writes(perms):
    """Whether a permissions value can write. A missing one counts: the
    token's default comes from a repository setting the gate cannot see."""
    if perms is None:
        return True
    if isinstance(perms, str):
        return perms == "write-all"
    return isinstance(perms, dict) and any(v == "write" for v in perms.values())


def _uses_line(text, ref):
    return next((n for n, t in enumerate(text.splitlines(), 1) if ref in t), 0)


def _unpinned(path, text, jname, refs):
    out = []
    for ref in refs:
        if not isinstance(ref, str) or ref.startswith(("./", "docker://")) or PINNED.search(ref):
            continue
        out.append(Finding("workflows", "unpinned-action", path, _uses_line(text, ref), "MAJOR",
                           f"job {jname} has a write token and runs {ref} by tag or branch: "
                           "a moved tag runs other code with it; pin it by commit (40 hex digits)",
                           code=ref))
    return out


def scan_workflow(path, text, doc):
    """MAJOR findings for a workflow or composite action (DOC, parsed from
    TEXT): run steps that pipe under a shell without pipefail, and, in a
    job whose token can write, actions not pinned by commit (A4-X1). The
    pipefail rule: GitHub
    runs a step with no shell as `bash -e {0}`; `shell: bash` adds -o
    pipefail. 33 such steps hid failures in three repositories (A3-X1,
    docs/methodology/stage2/20261225-gate-pipefail)."""
    if not isinstance(doc, dict):
        return []
    if isinstance(doc.get("runs"), dict):
        return _step_findings(path, text, "(action)", doc["runs"].get("steps"), None)
    out = []
    top = _default_shell(doc)
    for jname, job in (doc.get("jobs") or {}).items():
        if isinstance(job, dict):
            out += _step_findings(path, text, jname, job.get("steps"), _default_shell(job) or top)
            if _writes(job["permissions"] if "permissions" in job else doc.get("permissions")):
                refs = [st.get("uses") for st in job.get("steps") or [] if isinstance(st, dict)]
                out += _unpinned(path, text, jname, refs + [job.get("uses")])
    return out


# ---- cppcheck: --template='{file}\t{line}\t{severity}\t{id}\t{message}' ----

CPPCHECK = {"error": "CRITICAL", "warning": "MAJOR", "performance": "MINOR",
            "portability": "MINOR", "style": "MINOR", "information": "INFO"}


CPPCHECK_UNANALYSED = {"syntaxError", "preprocessorErrorDirective", "unknownMacro"}


def parse_cppcheck(text, root="."):
    out = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 5 or parts[2] not in CPPCHECK:
            continue
        path, ln, sev, rule, msg = parts
        if rule in ("missingInclude", "missingIncludeSystem", "checkersReport", "unmatchedSuppression"):
            continue
        # the tool could not analyse the file (a kernel module without kernel
        # headers; an #error branch for configurations the build refuses):
        # INFO, calibrated on HAVEN's first baseline
        level = "INFO" if rule in CPPCHECK_UNANALYSED else CPPCHECK[sev]
        out.append(Finding("cppcheck", rule, path, int(ln or 0), level, msg, root=root))
    return out


# ---- clang-tidy: "file:line:col: warning: message [check]" ----

TIDY_LINE = re.compile(r"^(.+?):(\d+):\d+: (warning|error): (.*) \[([\w.,-]+)\]$")
# bugprone and cert checks that are about style or naming rather than likely
# bugs: MAJOR instead of CRITICAL
# Calibrated on HAVEN's first baseline (2026-11-13, record
# .../20261113-quality-gate/): signed-bitwise is hygiene (undefined only when a
# shift reaches the sign bit), MAJOR not CRITICAL.
TIDY_MAJOR = {
    "bugprone-easily-swappable-parameters", "bugprone-reserved-identifier",
    "cert-dcl37-c", "cert-dcl51-cpp", "bugprone-narrowing-conversions",
    "bugprone-assignment-in-if-condition", "bugprone-macro-parentheses",
    "bugprone-implicit-widening-of-multiplication-result", "cert-err33-c",
    "bugprone-branch-clone", "bugprone-multi-level-implicit-pointer-conversion",
    "bugprone-signed-bitwise", "hicpp-signed-bitwise",
}


def tidy_severity(check):
    # optin.performance (padding) and security.insecureAPI (asks for the
    # Annex K *_s functions, which freestanding code does not have): MINOR
    if check.startswith(("clang-analyzer-optin.performance", "clang-analyzer-security.insecureAPI")):
        return "MINOR"
    if check.startswith("clang-analyzer-"):
        return "CRITICAL"
    if check.startswith(("bugprone-", "cert-")):
        return "MAJOR" if check in TIDY_MAJOR else "CRITICAL"
    if check.startswith("clang-diagnostic-"):
        return "MAJOR"
    return "MINOR"


def parse_clang_tidy(text, root="."):
    out, seen = [], set()
    for line in text.splitlines():
        m = TIDY_LINE.match(line.strip())
        if not m:
            continue
        path, ln, _, msg, checks = m.groups()
        check = checks.split(",")[0]
        if (path, ln, check) in seen:
            continue
        seen.add((path, ln, check))
        out.append(Finding("clang-tidy", check, path, int(ln), tidy_severity(check), msg, root=root))
    return out


# ---- lizard --csv: NLOC,CCN,token,PARAM,length,location,file,function,long_name,start,end ----

def parse_lizard(text, ccn_limit, length_limit):
    out = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 11 or not row[1].isdigit():
            continue
        ccn, length, path, name = int(row[1]), int(row[4]), row[6], row[7]
        if ccn > ccn_limit:
            out.append(Finding("lizard", "complexity", path, int(row[9]), "MAJOR",
                               f"{name}: cyclomatic complexity {ccn} > {ccn_limit}", code=name))
        if length > length_limit:
            out.append(Finding("lizard", "function-length", path, int(row[9]), "MAJOR",
                               f"{name}: {length} lines > {length_limit}", code=name))
    return out


# ---- jscpd --reporters json: duplicates[] with firstFile/secondFile ----

def parse_jscpd(data, only_files=None):
    """MAJOR per duplicated pair (only pairs touching only_files when given),
    plus one INFO with the duplicated percentage."""
    out = []
    for d in data.get("duplicates", []):
        a, b = d["firstFile"], d["secondFile"]
        if only_files is not None and a["name"] not in only_files and b["name"] not in only_files:
            continue
        frag = d.get("fragment", "")
        out.append(Finding("jscpd", "duplicate", b["name"], b.get("start", 0), "MAJOR",
                           f"{d.get('lines', 0)} lines duplicated from {a['name']}:{a.get('start', 0)}",
                           code=frag))
    total = data.get("statistics", {}).get("total", {})
    if total:
        out.append(Finding("jscpd", "summary", "", 0, "INFO",
                           f"duplicated lines {total.get('duplicatedLines', 0)} of {total.get('lines', 0)} "
                           f"({total.get('percentage', 0)} %)", code="summary"))
    return out


# ---- ruff check --output-format json ----

RUFF_CRITICAL = {"F821", "F822", "F823", "F811", "E999"}


def ruff_severity(code):
    if code in RUFF_CRITICAL or code.startswith("E9"):
        return "CRITICAL"
    if re.match(r"F\d", code):  # Pyflakes (FURB, refurb, is not)
        return "MAJOR"
    return "MINOR"


def parse_ruff(data, root="."):
    out = []
    for d in data:
        code = d.get("code") or "syntax"
        path = d["filename"]
        if path.startswith(root.rstrip("/") + "/"):
            path = path[len(root.rstrip("/")) + 1:]
        out.append(Finding("ruff", code, path, d["location"]["row"], ruff_severity(code),
                           d["message"], root=root))
    return out


# ---- shellcheck -f json1 ----

SHELLCHECK = {"error": "CRITICAL", "warning": "MAJOR", "info": "MINOR", "style": "MINOR"}


def parse_shellcheck(data, root="."):
    return [Finding("shellcheck", f"SC{c['code']}", c["file"], c["line"],
                    SHELLCHECK.get(c["level"], "MINOR"), c["message"], root=root)
            for c in data.get("comments", [])]


# ---- gitleaks dir -f json ----

def parse_gitleaks(data):
    return [Finding("gitleaks", d.get("RuleID", "secret"), d.get("File", ""), d.get("StartLine", 0),
                    "BLOCKER", d.get("Description", "secret"), code=d.get("Fingerprint", ""))
            for d in data or []]


# ---- gofmt -l: the files gofmt would change ----

def parse_gofmt(text):
    return [Finding("gofmt", "unformatted", f, 0, "MAJOR", "gofmt would change this file", code=f)
            for f in text.split() if f.endswith(".go")]


# ---- golangci-lint run --output.json.path=stdout: Issues[] ----

GO_CRITICAL = {"govet", "typecheck"}


def golangci_severity(linter, text):
    if linter in GO_CRITICAL:
        return "CRITICAL"
    if linter == "staticcheck":
        # SA: likely bugs; S1, ST1, QF: simplifications and style
        return "CRITICAL" if text.startswith("SA") else "MINOR"
    return "MAJOR"  # errcheck, ineffassign, unused


def parse_golangci(data, root="."):
    out = []
    for i in data.get("Issues") or []:
        linter, text, pos = i.get("FromLinter", "golangci"), i.get("Text", ""), i.get("Pos", {})
        # staticcheck prefixes its check ("SA4006: ..."); keep it as the rule
        m = re.match(r"((?:SA|S|ST|QF)\d+): ", text)
        rule = f"{linter}/{m.group(1)}" if m else linter
        sev = golangci_severity(linter, m.group(1) if m else "")
        out.append(Finding("golangci-lint", rule, pos.get("Filename", ""), pos.get("Line", 0), sev,
                           text.splitlines()[0] if text else linter, root=root))
    return out


# ---- govulncheck -json: a stream of JSON objects; "finding" ones matter ----

def parse_govulncheck(text):
    """One finding per vulnerability: CRITICAL when a trace reaches a function
    (ELMOS calls the vulnerable code), INFO when only a module is affected."""
    dec, i, by_osv = json.JSONDecoder(), 0, {}
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        obj, i = dec.raw_decode(text, i)
        f = obj.get("finding")
        if not f:
            continue
        called = any(fr.get("function") for fr in f.get("trace", []))
        top = (f.get("trace") or [{}])[0]
        prev = by_osv.get(f["osv"])
        if prev is None or (called and not prev[0]):
            by_osv[f["osv"]] = (called, top, f.get("fixed_version", ""))
    out = []
    for osv, (called, top, fixed) in sorted(by_osv.items()):
        where = ".".join(x for x in (top.get("package"), top.get("function")) if x) or top.get("module", "")
        msg = f"{osv} in {where} ({top.get('module', '')}@{top.get('version', '')}, fixed in {fixed or 'none'})"
        out.append(Finding("govulncheck", osv, "go.mod", 0, "CRITICAL" if called else "INFO", msg,
                           code=osv))
    return out


# ---- checkpatch.pl --terse --show-types --showfile: "file:line: LEVEL:TYPE: message" ----

CHECKPATCH_LINE = re.compile(r"^(.+?):(\d+): (ERROR|WARNING|CHECK):([A-Z0-9_]+): (.*)$")
CHECKPATCH = {"ERROR": "MAJOR", "WARNING": "MINOR", "CHECK": "INFO"}


def parse_checkpatch(text, root="."):
    out = []
    for line in text.splitlines():
        m = CHECKPATCH_LINE.match(line.strip())
        if m:
            path, ln, level, kind, msg = m.groups()
            out.append(Finding("checkpatch", kind, path, int(ln), CHECKPATCH[level], msg, root=root))
    return out


# ---- sanitizers: AddressSanitizer and UBSan reports (log files or output) ----

ASAN_HEAD = re.compile(r"ERROR: AddressSanitizer: ([\w-]+)")
LEAK_HEAD = re.compile(r"^(Direct|Indirect) leak of (\d+) byte")
ASAN_FRAME = re.compile(r"#\d+ 0x[0-9a-f]+ in (\S+) (\S+?):(\d+)(?::\d+)?$")
UBSAN_LINE = re.compile(r"^(\S+?):(\d+):\d+: runtime error: (.*)$")


def _in_tree(path, root, resolve=None):
    path = os.path.relpath(path, root) if os.path.isabs(path) else path
    if path.startswith(".."):
        return None
    return resolve(path) if resolve else path


def parse_sanitizers(text, root=".", resolve=None):
    """One CRITICAL per report, placed at its first stack frame inside the
    repository (AddressSanitizer) or at the reported line (UBSan). resolve
    maps a path as the symbolizer printed it (macOS's prints a base name)
    to the repository path."""
    out, lines = [], text.splitlines()

    def first_frame(i):
        for fr in lines[i + 1:i + 60]:
            f = ASAN_FRAME.search(fr.strip())
            if f and _in_tree(f.group(2), root):
                return _in_tree(f.group(2), root, resolve), int(f.group(3))
        return "", 0

    for i, line in enumerate(lines):
        m = ASAN_HEAD.search(line)
        if m:
            where = first_frame(i)
            out.append(Finding("sanitizer", f"asan/{m.group(1)}", where[0], where[1], "CRITICAL",
                               line.split("ERROR: ", 1)[1][:200], root=root))
            continue
        m = LEAK_HEAD.match(line.strip())
        if m:
            # LeakSanitizer: one finding per leak, at its allocation site in the tree
            where = first_frame(i)
            out.append(Finding("sanitizer", f"lsan/{m.group(1).lower()}-leak", where[0], where[1], "CRITICAL",
                               line.strip()[:200], root=root))
            continue
        m = UBSAN_LINE.match(line.strip())
        if m and _in_tree(m.group(1), root):
            out.append(Finding("sanitizer", "ubsan", _in_tree(m.group(1), root, resolve), int(m.group(2)), "CRITICAL",
                               m.group(3)[:200], root=root))
    return out


# ---- go test -race: data races and failing tests ----

GO_FRAME = re.compile(r"^\s+(\S+\.go):(\d+)(?: \+0x[0-9a-f]+)?$")


def parse_go_test(text, tool, root="."):
    out, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("WARNING: DATA RACE"):
            where = ("", 0)
            for fr in lines[i + 1:i + 40]:
                f = GO_FRAME.match(fr)
                if f and _in_tree(f.group(1), root):
                    where = (_in_tree(f.group(1), root), int(f.group(2)))
                    break
            out.append(Finding(tool, "data-race", where[0], where[1], "CRITICAL", "data race", root=root))
        m = re.match(r"^\s*--- FAIL: (\S+)", line)
        if m:
            out.append(Finding(tool, "test-failed", "", 0, "MAJOR", m.group(1), code=m.group(1)))
    return out


# ---- go test -fuzz: a failing input ----

def parse_go_fuzz(text, target, package="."):
    """The failing input's path is relative to the package; the finding's is
    relative to the repository."""
    m = re.search(r"Failing input written to (\S+)", text)
    if not m and "--- FAIL" not in text:
        return []
    why = next((ln.strip() for ln in text.splitlines() if ln.strip().startswith(("panic:", "Error", "fuzz_"))), "")
    path = os.path.normpath(os.path.join(package, m.group(1))) if m else ""
    return [Finding("go-fuzz", target, path, 0, "CRITICAL", (why or "fuzz target failed")[:200], code=target)]


# ---- sparse (make C=2 CHECK=sparse): "file:line:col: warning: msg" ----
# The same build prints compiler warnings in that form too; they end with
# the flag that enabled them ("[-Wfoo]") and are left out.

SPARSE_LINE = re.compile(r"^(\S+?):(\d+):\d+: (warning|error): (.*)$")


def parse_sparse(text, root="."):
    out = []
    for line in text.splitlines():
        m = SPARSE_LINE.match(line.strip())
        if not m or re.search(r"\[-W[\w-]+\]$", m.group(4)):
            continue
        path = _in_tree(m.group(1), root)
        if path:
            out.append(Finding("sparse", "warning" if m.group(3) == "warning" else "error", path, int(m.group(2)),
                               "MAJOR" if m.group(3) == "warning" else "CRITICAL", m.group(4)[:200], root=root))
    return out


# ---- coccicheck MODE=report: "file:line:col-col: LEVEL: msg" ----

COCCI_LINE = re.compile(r"^(\S+?):(\d+):\d+-\d+: (?:(ERROR|WARNING|INFO): ?)?(.*)$")


def parse_coccinelle(text, root="."):
    out = []
    for line in text.splitlines():
        m = COCCI_LINE.match(line.strip())
        path = m and _in_tree(m.group(1), root)
        if path:
            out.append(Finding("coccinelle", (m.group(3) or "report").lower(), path, int(m.group(2)),
                               "MAJOR" if m.group(3) == "ERROR" else "MINOR", m.group(4)[:200], root=root))
    return out


# ---- libFuzzer: the first error report and the saved input ----

FUZZ_ERROR = re.compile(r"ERROR: (AddressSanitizer|LeakSanitizer|libFuzzer): ([^\n]+)")
FUZZ_UBSAN = re.compile(r"SUMMARY: UndefinedBehaviorSanitizer: ([\w-]+)")
FUZZ_UNIT = re.compile(r"Test unit written to (\S+)")
FUZZ_DONE = re.compile(r"Done (\d+) runs in (\d+) second")


def parse_libfuzzer(text, target, root="."):
    """One CRITICAL per run that found something, at the input libFuzzer
    saved (the file to keep as a regression test)."""
    unit = FUZZ_UNIT.search(text)
    m = FUZZ_ERROR.search(text)
    u = FUZZ_UBSAN.search(text)
    if not (unit or m or u):
        done = FUZZ_DONE.search(text)
        # a clean run says how much it ran (L10); INFO is never baselined
        return [Finding("libfuzzer", target + "/summary", "", 0, "INFO",
                        f"{target}: {done.group(1)} runs in {done.group(2)} s, nothing found",
                        code=target + "/summary")] if done else []
    what = m.group(2).split(" on ")[0].strip() if m else ""  # "X on address ..."
    if m and m.group(1) != "libFuzzer":
        kind = f"{m.group(1)}: {what}"
    elif u:
        kind = f"UndefinedBehaviorSanitizer: {u.group(1)}"
    elif m:
        kind = f"libFuzzer: {what}"
    else:
        kind = "failure"
    path = _in_tree(unit.group(1), root) or unit.group(1) if unit else ""
    rule = target + "/" + kind.split(": ", 1)[-1].replace(" ", "-")
    return [Finding("libfuzzer", rule, path, 0, "CRITICAL", f"{target}: {kind}", code=rule)]

