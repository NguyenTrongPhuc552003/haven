#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Print a Python tool and the modules it imports from its own directory,
recursively, one path per line (docs/methodology/stage2/20261115-r1-demo-bundle,
K1a). A bundle copies these together, so a module split out of a tool
later cannot be left behind.

Usage: local_deps.py TOOL.py [TOOL.py ...]
"""
import ast
import os
import sys


def local_deps(path):
    """`path` and every module it imports (import X, from X import ...)
    that exists as X.py in the same directory, in a stable order."""
    path = os.path.abspath(path)
    here = os.path.dirname(path)
    seen, todo = [], [path]
    while todo:
        p = todo.pop(0)
        if p in seen:
            continue
        seen.append(p)
        tree = ast.parse(open(p, encoding="utf-8").read(), filename=p)
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                cand = os.path.join(here, n + ".py")
                if os.path.isfile(cand) and cand not in seen:
                    todo.append(cand)
    return seen


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = []
    for tool in sys.argv[1:]:
        out += [p for p in local_deps(tool) if p not in out]
    print("\n".join(out))
