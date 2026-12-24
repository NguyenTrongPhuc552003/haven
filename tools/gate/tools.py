# SPDX-License-Identifier: Apache-2.0
"""Runners: each takes the context and the files of its kind and returns
findings, using the parsers in rules.py. A tool that is not installed, or
that fails without reporting anything, gives one finding of its own (see
missing() and checked())."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import rules
from findings import Finding

C_EXT = (".c", ".h")
PY_EXT = (".py",)
SH_EXT = (".sh",)
GO_EXT = (".go",)


def run(cmd, cwd, env=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
    return p.returncode, p.stdout, p.stderr


def which(ctx, name):
    """A tool from PATH or from the configured extra directories."""
    for d in ctx.cfg.get("tool_dirs", []):
        p = os.path.join(os.path.expanduser(d), name)
        if os.access(p, os.X_OK):
            return p
    return shutil.which(name)


VERSION_ARG = {"gitleaks": ["version"], "go": ["version"], "govulncheck": ["-version"], "sparse": ["--version"],
               "spatch": ["--version"]}


def version_check(ctx, tool):
    """A finding when the installed tool is not the pinned version (MAJOR in
    CI, where the pins are installed; INFO elsewhere): other versions report
    other findings, so one baseline needs one set of versions."""
    want = ctx.cfg.get("versions", {}).get(tool)
    exe = which(ctx, tool)
    if not want or not exe:
        return []
    _, so, se = run([exe] + VERSION_ARG.get(tool, ["--version"]), ctx.root)
    if want in so + se:
        return []
    got = (so + se).strip().splitlines()[0] if (so + se).strip() else "?"
    sev = "MAJOR" if ctx.stage == "ci" else "INFO"
    return [Finding("gate", "tool-version", "", 0, sev, f"{tool}: pinned {want}, found {got}", code=tool)]


def missing(ctx, tool):
    sev = "MAJOR" if ctx.stage == "ci" else "INFO"
    return [Finding("gate", "missing-tool", "", 0, sev, f"{tool} is not installed; its checks did not run",
                    code=tool)]


def failed(tool, why):
    """MAJOR in every stage: the tool is installed but its checks did not run,
    so a stage must not pass as if they had."""
    return [Finding("gate", "tool-failed", "", 0, "MAJOR", f"{tool}: {why.strip()[-300:]}", code=tool)]


def checked(tool, code, err, found):
    """The parsed findings, or a tool-failed finding when the tool exited with
    an error and reported nothing (a crash or a bad option looks like a clean
    run otherwise)."""
    return failed(tool, f"exit {code}: {err}") if code and not found else found


def scan(ctx, files):
    names = [n for n in os.environ.get("GATE_PRIVATE_NAMES", "").split(",") if n]
    out = []
    excl = tuple(ctx.cfg.get("scan_exclude", []))
    for f in files:
        if f.startswith(excl):
            continue
        try:
            with open(os.path.join(ctx.root, f), "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        out += rules.scan_text(f, data.decode("utf-8", "replace"), names)
    return out


def cppcheck(ctx, files):
    files = [f for f in files if f.endswith(".c")]
    if not files:
        return []
    exe = which(ctx, "cppcheck")
    if not exe:
        return missing(ctx, "cppcheck")
    inc = sum((["-I", d] for d in ctx.cfg.get("c_include", [])), [])
    # a profile may widen the checks (KDAL keeps its old job's style checks
    # and their suppressions)
    conf = ctx.cfg.get("cppcheck", {})
    sup = ["--suppress=" + s for s in ["missingIncludeSystem", "missingInclude"] + conf.get("suppress", [])]
    # a header of macro definitions cppcheck cannot get otherwise (KDAL:
    # the kernel's list macros, without which it skips the file)
    sup += ["--include=" + os.path.join(ctx.root, h) for h in conf.get("include", [])]
    code, _, err = run([exe, "--enable=" + conf.get("enable", "warning,performance,portability"),
                        "--inline-suppr", "--quiet"] + sup +
                       ["--template={file}\t{line}\t{severity}\t{id}\t{message}"] + inc + files, ctx.root)
    return checked("cppcheck", code, err, rules.parse_cppcheck(err, ctx.root))


# what CMake reads: a newer one means the compile database may miss files
CMAKE_INPUTS = ("*CMakeLists.txt", "*.cmake", "CMakePresets.json")


def stale(ctx, db):
    """True if the compile database DB is missing or older than a tracked
    CMake input: a C file added to the build since then is not in it (L9)."""
    if not os.path.exists(db):
        return True
    _, so, _ = run(["git", "ls-files", "-z", "--"] + list(CMAKE_INPUTS), ctx.root)
    paths = [os.path.join(ctx.root, f) for f in so.split("\0") if f]
    when = os.path.getmtime(db)
    return any(os.path.getmtime(p) > when for p in paths if os.path.exists(p))


def clang_tidy(ctx, files):
    files = [f for f in files if f.endswith(".c")]
    conf = ctx.cfg.get("clang_tidy")
    if not files or not conf:
        return []
    exe = which(ctx, "clang-tidy")
    if not exe:
        return missing(ctx, "clang-tidy")
    db = os.path.join(ctx.root, conf["build"], "compile_commands.json")
    build = os.path.dirname(db)
    if stale(ctx, db):
        code, _, err = run(conf["configure"], ctx.root)
        if code:
            return [Finding("gate", "configure-failed", "", 0, "MAJOR", err.strip()[-300:], code="configure")]
        # CMake may leave an unchanged database untouched; mark it current
        os.utime(db)
    with open(db) as f:
        known = {os.path.relpath(e["file"], ctx.root) if os.path.isabs(e["file"]) else e["file"]
                 for e in json.load(f)}
    files = [f for f in files if f in known]
    if not files:
        return []
    extra = sum((["--extra-arg=" + a] for a in conf.get("extra_args", [])), [])
    code, so, err = run([exe, "-p", build, "--quiet", f"--checks={conf['checks']}",
                    f"--header-filter={conf.get('header_filter', '.*')}"] + extra + files, ctx.root)
    rel = [line.replace(ctx.root.rstrip("/") + "/", "") for line in so.splitlines()]
    return checked("clang-tidy", code, err, rules.parse_clang_tidy("\n".join(rel), ctx.root))


def lizard(ctx, files):
    # the language follows the extension (C and Go)
    files = [f for f in files if f.endswith(C_EXT + GO_EXT)]
    if not files:
        return []
    exe = which(ctx, "lizard")
    if not exe:
        return missing(ctx, "lizard")
    lim = ctx.cfg.get("limits", {})
    code, so, err = run([exe, "--csv"] + files, ctx.root)
    return checked("lizard", code, err, rules.parse_lizard(so, lim.get("ccn", 15), lim.get("length", 100)))


def jscpd(ctx, files):
    exe = which(ctx, "jscpd")
    if not exe:
        return missing(ctx, "jscpd")
    lim = ctx.cfg.get("limits", {})
    # the whole tree's language paths (or the profile's own), so a copy from
    # an unchanged file is found
    paths = ctx.cfg.get("tool_paths", {}).get("jscpd") or [
        p for k in ("c_paths", "py_paths", "go_paths") for p in ctx.cfg.get(k, [])]
    paths = [p for p in paths if os.path.exists(os.path.join(ctx.root, p))]
    with tempfile.TemporaryDirectory() as out:
        code, _, err = run([exe, "--silent", "--absolute", "--min-lines", str(lim.get("dup_lines", 15)), "--reporters", "json",
             "--output", out, "--format", ctx.cfg.get("jscpd_formats", "c,python")] +
            sum((["--ignore", g] for g in ctx.cfg.get("jscpd_ignore", [])), []) + paths, ctx.root)
        report = os.path.join(out, "jscpd-report.json")
        if not os.path.exists(report):
            return failed("jscpd", f"exit {code}, no report: {err}")
        with open(report) as f:
            data = json.load(f)
    # jscpd names files relative to the path it was given, which loses the
    # top directory when several are given: report absolute paths, then make
    # them relative to the repository root
    for d in data.get("duplicates", []):
        for side in ("firstFile", "secondFile"):
            d[side]["name"] = os.path.relpath(d[side]["name"], ctx.root)
    only = None if ctx.stage in ("ci", "deep", "baseline") else set(files)
    return rules.parse_jscpd(data, only)


def ruff(ctx, files):
    files = [f for f in files if f.endswith(PY_EXT)]
    if not files:
        return []
    exe = which(ctx, "ruff")
    if not exe:
        return missing(ctx, "ruff")
    code, so, err = run([exe, "check", "--no-cache", "--output-format", "json", "--exit-zero"] + files, ctx.root)
    if code:
        return failed("ruff", f"exit {code}: {err}")
    return rules.parse_ruff(json.loads(so or "[]"), ctx.root)


def shellcheck(ctx, files):
    files = [f for f in files if f.endswith(SH_EXT) or f in ctx.cfg.get("sh_files", [])]
    if not files:
        return []
    exe = which(ctx, "shellcheck")
    if not exe:
        return missing(ctx, "shellcheck")
    # shellcheck exits 1 when it reports findings, 2 and above when it fails
    code, so, err = run([exe, "-f", "json1", "-x"] + files, ctx.root)
    if code > 1:
        return failed("shellcheck", f"exit {code}: {err}")
    return rules.parse_shellcheck(json.loads(so or "{}"), ctx.root)


def gitleaks(ctx, files):
    """gitleaks on a copy of the stage's files (tracked files in ci and
    deep), so untracked files on a developer's machine give no findings CI
    cannot see."""
    exe = which(ctx, "gitleaks")
    if not exe:
        return missing(ctx, "gitleaks")
    with tempfile.TemporaryDirectory() as out:
        tree = os.path.join(out, "tree")
        for f in files:
            dst = os.path.join(tree, f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                shutil.copy2(os.path.join(ctx.root, f), dst)
            except OSError:
                continue
        os.makedirs(tree, exist_ok=True)
        rep = os.path.join(out, "r.json")
        cfg_file = os.path.join(ctx.root, ".gitleaks.toml")
        conf = ["-c", cfg_file] if os.path.exists(cfg_file) else []
        code, _, err = run([exe, "dir", "--no-banner", "--exit-code", "0", "-f", "json", "-r", rep] + conf + ["."],
                           tree)
        if code or not os.path.exists(rep):
            return failed("gitleaks", f"exit {code}: {err}")
        with open(rep) as f:
            return rules.parse_gitleaks(json.load(f))


def go_packages(files):
    """golangci-lint checks whole packages: the directories of the files."""
    return sorted({"./" + (os.path.dirname(f) or ".") for f in files})


def gofmt(ctx, files):
    files = [f for f in files if f.endswith(GO_EXT)]
    if not files:
        return []
    exe = which(ctx, "gofmt")
    if not exe:
        return missing(ctx, "gofmt")
    code, so, err = run([exe, "-l"] + files, ctx.root)
    return failed("gofmt", f"exit {code}: {err}") if code else rules.parse_gofmt(so)


def golangci_lint(ctx, files):
    files = [f for f in files if f.endswith(GO_EXT)]
    if not files:
        return []
    exe = which(ctx, "golangci-lint")
    if not exe:
        return missing(ctx, "golangci-lint")
    conf = ctx.cfg.get("golangci", {})
    # the packages of the files given (in CI every package under the Go
    # paths, so vendored code outside them is not linted)
    code, so, err = run([exe, "run", "--default=none", "--enable=" + ",".join(conf.get("linters", [])),
                         "--max-issues-per-linter=0", "--max-same-issues=0", "--show-stats=false",
                         "--output.json.path=stdout"] + go_packages(files), ctx.root)
    # exit 1 means issues were found
    try:
        data = json.loads(so)
    except ValueError:
        return failed("golangci-lint", f"exit {code}: {err}")
    return rules.parse_golangci(data, ctx.root)


def govulncheck(ctx, files):
    if not os.path.exists(os.path.join(ctx.root, "go.mod")):
        return []
    exe = which(ctx, "govulncheck")
    if not exe:
        return missing(ctx, "govulncheck")
    code, so, err = run([exe, "-json", "./..."], ctx.root)
    return failed("govulncheck", f"exit {code}: {err}") if code else rules.parse_govulncheck(so)


def checkpatch(ctx, files):
    files = [f for f in files if f.endswith(C_EXT)]
    conf = ctx.cfg.get("checkpatch")
    if not files or not conf:
        return []
    d = os.path.expanduser(conf["dir"])
    script = os.path.join(d, "checkpatch.pl")
    if not os.path.exists(script):
        return missing(ctx, "checkpatch")
    with open(script, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != conf["sha256"]["checkpatch.pl"]:
        sev = "MAJOR" if ctx.stage == "ci" else "INFO"
        return [Finding("gate", "tool-version", "", 0, sev,
                        f"checkpatch: pinned {conf['tag']} ({conf['sha256']['checkpatch.pl'][:12]}), "
                        f"found {got[:12]}", code="checkpatch")]
    # exit 1 means findings were reported
    code, so, err = run(["perl", script, "--no-tree", "--file", "--terse", "--show-types", "--showfile",
                         "--no-summary", "--color=never"] + conf.get("args", []) + files, ctx.root)
    found = rules.parse_checkpatch(so, ctx.root)
    return failed("checkpatch", f"exit {code}: {err}") if code > 1 or (code and not found) else found


SAN_FLAGS = "-fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=undefined"


def sanitizers(ctx, files):
    """Build the profile's preset with AddressSanitizer and UBSan and run its
    tests; reports go to log files, so a test script that hides stderr does
    not hide them (LeakSanitizer does not run on macOS on Apple silicon)."""
    conf = ctx.cfg.get("sanitizers")
    if not conf:
        return []
    build = os.path.join(ctx.root, conf["build"])
    logs = os.path.join(build, "sanitizer-logs")
    shutil.rmtree(logs, ignore_errors=True)
    os.makedirs(logs, exist_ok=True)
    code, _, err = run(["cmake", "--preset", conf["preset"], "-B", build, f"-DCMAKE_C_FLAGS={SAN_FLAGS}",
                        "-DCMAKE_EXE_LINKER_FLAGS=-fsanitize=address,undefined"], ctx.root)
    if not code:
        code, _, err = run(["cmake", "--build", build], ctx.root)
    if code:
        return failed("sanitizers", f"build exit {code}: {err}")
    # LeakSanitizer works on Linux; on macOS on Apple silicon it does not run
    leaks = 1 if sys.platform.startswith("linux") else 0
    env = dict(os.environ, ASAN_OPTIONS=f"log_path={logs}/asan:detect_leaks={leaks}",
               UBSAN_OPTIONS=f"log_path={logs}/ubsan:print_stacktrace=1:halt_on_error=1")
    env.update({k: v.format(build=build) for k, v in conf.get("env", {}).items()})
    test = [a.format(build=build) for a in conf["test"]]
    code, so, err = run(test, ctx.root, env)
    text = ""
    for name in sorted(os.listdir(logs)):
        with open(os.path.join(logs, name), errors="replace") as f:
            text += f.read()
    found = rules.parse_sanitizers(text + so + err, ctx.root, tracked_path(ctx))
    if code:
        shown = " ".join(a.format(build=conf["build"]) for a in conf["test"])
        found.append(Finding("sanitizer", "tests-failed", "", 0, "MAJOR", f"{shown}: exit {code}", code=shown))
    return found


def tracked_path(ctx):
    """A resolver for paths printed without their directories: the one
    tracked file with that name, else the path as printed."""
    by_name = {}
    for f in subprocess.run(["git", "-C", ctx.root, "ls-files"], capture_output=True,
                            text=True).stdout.splitlines():
        by_name.setdefault(os.path.basename(f), []).append(f)

    def resolve(path):
        if os.path.exists(os.path.join(ctx.root, path)):
            return path
        hits = by_name.get(os.path.basename(path), [])
        return hits[0] if len(hits) == 1 else path
    return resolve


def go_race(ctx, files):
    if not os.path.exists(os.path.join(ctx.root, "go.mod")):
        return []
    exe = which(ctx, "go")
    if not exe:
        return missing(ctx, "go")
    code, so, err = run([exe, "test", "-race", "-count=1", "./..."], ctx.root)
    found = rules.parse_go_test(so + err, "go-race", ctx.root)
    return checked("go-race", code, err, found)


def go_fuzz(ctx, files):
    exe = which(ctx, "go")
    conf = ctx.cfg.get("fuzz", {})
    if not conf.get("targets") or not exe:
        return [] if not conf.get("targets") else missing(ctx, "go")
    out = []
    for t in conf["targets"]:
        code, so, err = run([exe, "test", "-run=^$", f"-fuzz=^{t['name']}$",
                             f"-fuzztime={conf.get('seconds', 60)}s", t["package"]], ctx.root)
        found = rules.parse_go_fuzz(so + err, t["name"], t["package"])
        out += checked("go-fuzz", code, err, found)
    return out


def kernel_make(ctx, tool, extra):
    """make in the profile's kernel tree (path in the environment variable
    the profile names); None and a finding when there is no tree."""
    conf = ctx.cfg.get("kernel", {})
    kdir = os.environ.get(conf.get("env", ""), "")
    if not conf or not kdir:
        sev = "MAJOR" if ctx.stage == "ci" else "INFO"
        return None, [Finding("gate", "not-run", "", 0, sev,
                              f"{tool}: no kernel tree ({conf.get('env', 'kernel.env')} unset)", code=tool)]
    cmd = [a.format(kdir=kdir, root=ctx.root) for a in conf["make"]] + extra
    return run(cmd, ctx.root), []


def sparse(ctx, files):
    if not which(ctx, "sparse"):
        return missing(ctx, "sparse")
    res, out = kernel_make(ctx, "sparse", ["C=2", "CHECK=sparse", "modules"])
    if res is None:
        return out
    code, so, err = res
    return checked("sparse", code, err[-2000:], rules.parse_sparse(so + err, ctx.root))


def coccinelle(ctx, files):
    if not which(ctx, "spatch"):
        return missing(ctx, "spatch")
    res, out = kernel_make(ctx, "coccinelle", ["coccicheck", "MODE=report"])
    if res is None:
        return out
    code, so, err = res
    return checked("coccinelle", code, err[-2000:], rules.parse_coccinelle(so + err, ctx.root))


TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")


def copies(ctx, files):
    """Files a repository keeps as copies of the engine's templates (ELMOS
    and KDAL: the wrapper and the hooks). A copy that differs is MAJOR in
    ci, so the copies cannot drift apart unnoticed (L7)."""
    out = []
    for path, name in sorted(ctx.cfg.get("copies", {}).items()):
        try:
            with open(os.path.join(ctx.root, path), "rb") as a, open(os.path.join(TEMPLATES, name), "rb") as b:
                same = a.read() == b.read()
        except OSError as e:
            same, why = False, str(e)
        else:
            why = f"differs from the engine's templates/{name}"
        if not same:
            sev = "MAJOR" if ctx.stage == "ci" else "INFO"
            out.append(Finding("gate", "copy-drift", path, 0, sev, why, code=path))
    return out


def libfuzzer(ctx, files):
    """Build the profile's libFuzzer targets with clang (CMake preset plus
    the profile's options) and run each for N seconds from a working
    corpus seeded with the profile's directories; a crash, a sanitizer
    report or a leak (Linux) is CRITICAL at the input libFuzzer saved."""
    conf = ctx.cfg.get("libfuzzer")
    if not conf:
        return []
    cc = which(ctx, conf.get("cc", "clang"))
    if not cc:
        return missing(ctx, conf.get("cc", "clang"))
    build = os.path.join(ctx.root, conf["build"])
    code, _, err = run(["cmake", "--preset", conf["preset"], "-B", build, f"-DCMAKE_C_COMPILER={cc}"] +
                       conf.get("cmake_args", []), ctx.root)
    if not code:
        code, _, err = run(["cmake", "--build", build, "--target"] + [t["name"] for t in conf["targets"]],
                           ctx.root)
    if code:
        return failed("libfuzzer", f"build exit {code}: {err}")
    leaks = 1 if sys.platform.startswith("linux") else 0
    env = dict(os.environ, ASAN_OPTIONS=f"detect_leaks={leaks}", UBSAN_OPTIONS="print_stacktrace=1")
    out = []
    for t in conf["targets"]:
        work = os.path.join(build, "corpus-" + t["name"])
        art = os.path.join(build, "artifacts-" + t["name"])
        shutil.rmtree(art, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        os.makedirs(art, exist_ok=True)
        # -close_fd_mask=2: the target's own error messages stay out of the
        # log; libFuzzer and the sanitizers keep a copy of stderr for theirs
        code, so, err = run([os.path.join(build, t["binary"]), f"-max_total_time={conf.get('seconds', 60)}",
                             "-close_fd_mask=2", f"-detect_leaks={leaks}", f"-artifact_prefix={art}{os.sep}", work] +
                            [os.path.join(ctx.root, s) for s in t.get("seeds", [])], ctx.root, env)
        found = rules.parse_libfuzzer(so + err, t["name"], ctx.root)
        # the INFO summary alone does not explain a failed run
        if code and all(f.severity == "INFO" for f in found):
            found = failed("libfuzzer", f"exit {code}: {err[-2000:]}") + found
        out += found
    return out


def tcb(ctx, files):
    conf = ctx.cfg.get("tcb")
    if not conf:
        return []
    build = os.path.join(ctx.root, conf["build"])
    if not os.path.exists(os.path.join(build, "build.ninja")):
        run(conf["configure"], ctx.root)
    code, _, err = run(["cmake", "--build", build], ctx.root)
    if code:
        return [Finding("gate", "build-failed", "", 0, "BLOCKER", err.strip()[-300:], code="build")]
    _, so, _ = run(["python3", conf["tool"], build], ctx.root)
    last = so.strip().splitlines()[-1] if so.strip() else "no count"
    return [Finding("tcb", "trusted-code", "", 0, "INFO", last, code="tcb")]


def workflow_files(files):
    return [f for f in files
            if (f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")))
            or (f.startswith(".github/actions/") and f.endswith(("/action.yml", "/action.yaml")))]


def workflows(ctx, files):
    """The pipefail rule over the stage's workflows and composite actions
    (A3-X1); PyYAML parses them (python3-yaml, installed by gate-tools)."""
    files = workflow_files(files)
    if not files:
        return []
    try:
        import yaml
    except ImportError:
        return missing(ctx, "pyyaml")
    out = []
    for f in files:
        try:
            with open(os.path.join(ctx.root, f), encoding="utf-8") as fh:
                text = fh.read()
            doc = yaml.safe_load(text)
        except (OSError, yaml.YAMLError) as e:
            out += failed("workflows", f"{f}: {e}")
            continue
        out += rules.scan_workflow(f, text, doc)
    return out


RUNNERS = {"scan": scan, "workflows": workflows, "cppcheck": cppcheck, "clang-tidy": clang_tidy, "lizard": lizard,
           "jscpd": jscpd, "ruff": ruff, "shellcheck": shellcheck, "gitleaks": gitleaks, "tcb": tcb,
           "gofmt": gofmt, "golangci-lint": golangci_lint, "govulncheck": govulncheck,
           "checkpatch": checkpatch, "sanitizers": sanitizers, "go-race": go_race, "go-fuzz": go_fuzz,
           "sparse": sparse, "coccinelle": coccinelle, "copies": copies,
           "libfuzzer": libfuzzer}
# the paths each tool reads unless a profile's "tool_paths" names its own
# (None: every file of the stage)
PATH_KEYS = {"cppcheck": ["c_paths"], "clang-tidy": ["c_paths"], "lizard": ["c_paths", "go_paths"],
             "ruff": ["py_paths"], "shellcheck": ["sh_paths"], "gofmt": ["go_paths"],
             "golangci-lint": ["go_paths"], "checkpatch": ["c_paths"]}
# a tool that runs on another pinned tool: its version is checked too
NEEDS = {"coccinelle": ["spatch"], "gofmt": ["go"], "golangci-lint": ["go"], "govulncheck": ["go"],
         "go-race": ["go"], "go-fuzz": ["go"]}
# the programs each runner calls itself, for doctor (a runner not named here
# calls none); NEEDS and the libFuzzer profile's compiler are added
PROGRAMS = {"cppcheck": ["cppcheck"], "clang-tidy": ["clang-tidy"], "lizard": ["lizard"], "jscpd": ["jscpd"],
            "ruff": ["ruff"], "shellcheck": ["shellcheck"], "gitleaks": ["gitleaks"], "gofmt": ["gofmt"],
            "golangci-lint": ["golangci-lint"], "govulncheck": ["govulncheck"], "checkpatch": ["perl"],
            "sanitizers": ["cmake"], "libfuzzer": ["cmake"], "tcb": ["cmake"], "sparse": ["sparse", "make"],
            "coccinelle": ["make"]}


def programs(cfg, runner):
    """The programs RUNNER calls under the profile CFG; checkpatch's script
    as its absolute path."""
    out = PROGRAMS.get(runner, []) + NEEDS.get(runner, [])
    if runner == "libfuzzer":
        out = [cfg.get("libfuzzer", {}).get("cc", "clang")] + out
    if runner == "checkpatch" and cfg.get("checkpatch"):
        out = out + [os.path.join(os.path.expanduser(cfg["checkpatch"]["dir"]), "checkpatch.pl")]
    return list(dict.fromkeys(out))


def locate(ctx, program):
    """Where PROGRAM is (an absolute path: if it exists), or None."""
    if os.path.isabs(program):
        return program if os.path.exists(program) else None
    return which(ctx, program)
