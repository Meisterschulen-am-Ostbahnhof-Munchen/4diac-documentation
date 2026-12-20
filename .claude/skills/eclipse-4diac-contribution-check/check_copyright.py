#!/usr/bin/env python3
# *******************************************************************************
# Copyright (c) 2026 HR Agrartechnik GmbH
#
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# http://www.eclipse.org/legal/epl-2.0.
#
# SPDX-License-Identifier: EPL-2.0
#
# Contributors:
#   Franz Höpfinger - initial implementation
# *******************************************************************************
"""Check copyright headers against the 4diac maintainer rule.

Rule (maintainers): one copyright statement per file, the year the file was
created, followed by all copyright holders comma-separated.

Checked:
  * added files: exactly one statement, exactly one year, and that year
    is the year the file was added; no continuation line that starts a
    new per-holder statement with its own year
  * added source files without any copyright header
  * all copyright statements in the header, not only the first block:
    an added file may have one, a modified file may not gain one
  * modified or renamed files whose copyright block was changed (old and
    new header content compared): still exactly one year, and it is the
    same first year as before
  * known misspellings of holder names
Untouched headers of existing files are not checked (no mass cleanup).

Usage:
  check_copyright.py --staged          # pre-commit: index vs HEAD
  check_copyright.py [--base REF]      # pre-push / manual: REF..HEAD
If --base is omitted, the merge base with the first existing upstream
ref (eclipse-4diac/develop, 4diac/main, upstream/develop, origin/develop,
origin/main) is used and named on stderr. For a PR, pass the PR target
(e.g. --base upstream/develop): in a fork, origin/main may contain commits
that are not upstream yet and would then be skipped.
"""
import argparse
import datetime
import html
import re
import subprocess
import sys

UPSTREAM_REFS = ["eclipse-4diac/develop", "eclipse-4diac/main", "4diac/develop",
                 "4diac/main", "upstream/develop", "upstream/main",
                 "origin/develop", "origin/main"]
MISSPELLINGS = {"Agartechnik": "Agrartechnik"}
HEADER_LINES = 40
COPYRIGHT_RE = re.compile(r"Copyright\s*(\(c\)|©)", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
STOP_RE = re.compile(r"^(This program|SPDX|All rights|Contributors|Licensed|The program)", re.I)
IDENTIFICATION_RE = re.compile(r'<Identification\b[^>]*\bDescription="([^"]*)"', re.S)
SOURCE_EXTS = {".c", ".cpp", ".h", ".hpp", ".java", ".xtend", ".py", ".js", ".ts",
               ".fbt", ".fct", ".adp", ".sub", ".dtp", ".atp", ".gcf", ".sys"}
PREFIX_RE = re.compile(r"^\s*(/\*+|\*+/?|//+|#+|<!--|-->|;+|--)?\s?")


def git(*args, check=True):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def strip_prefix(line):
    return PREFIX_RE.sub("", line, count=1).strip()


def header_text(text):
    """4diac type files (.fbt, .fct, .adp, .sub, ...) keep the header in one XML
    attribute, <Identification Description="...">, with &#10; as line breaks.
    Return that attribute as plain text, otherwise the file unchanged."""
    if not text.lstrip().startswith("<?xml"):
        return text
    m = IDENTIFICATION_RE.search(text)
    return html.unescape(m.group(1)) if m else text


def copyright_block(text):
    """Return (start, end, lines) of the first copyright block in the header, or None."""
    lines = header_text(text).splitlines()[:HEADER_LINES]
    for i, line in enumerate(lines):
        if COPYRIGHT_RE.search(line):
            j = i + 1
            while j < len(lines):
                body = strip_prefix(lines[j])
                if not body or STOP_RE.match(body) or re.fullmatch(r"\*+/?|/\*+", lines[j].strip()):
                    break
                j += 1
            return i, j, lines[i:j]
    return None


def statement_count(text):
    """Number of copyright statements anywhere in the header."""
    return sum(1 for l in header_text(text).splitlines()[:HEADER_LINES] if COPYRIGHT_RE.search(l))


def problems_in_block(block, expected_year=None):
    _, _, lines = block
    out = []
    statements = sum(1 for l in lines if COPYRIGHT_RE.search(l))
    if statements > 1:
        out.append(f"{statements} copyright statements, only one allowed")
    for l in lines[1:]:
        if YEAR_RE.match(strip_prefix(l)):
            out.append(f"continuation line starts a new statement with its own year: '{l.strip()}'")
    years = YEAR_RE.findall("\n".join(lines))
    if len(years) != 1:
        out.append(f"{len(years)} years ({', '.join(years)}), exactly one allowed "
                   "(year the file was created, holders comma-separated)")
    elif expected_year and years[0] != expected_year:
        out.append(f"year {years[0]}, expected {expected_year}")
    return out


def misspellings(text):
    head = "\n".join(header_text(text).splitlines()[:HEADER_LINES])
    return [f"misspelled holder '{bad}', should be '{good}'" for bad, good in MISSPELLINGS.items() if bad in head]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--base")
    a = ap.parse_args()

    if a.staged:
        diff_args, new_rev, old_rev = ["--cached"], ":", "HEAD"
        has_head = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], capture_output=True).returncode == 0
        if not has_head:
            old_rev = None
    else:
        base = a.base
        if not base:
            for ref in UPSTREAM_REFS:
                if subprocess.run(["git", "rev-parse", "-q", "--verify", ref], capture_output=True).returncode == 0:
                    base = git("merge-base", ref, "HEAD").strip()
                    print(f"check_copyright: base = merge-base with {ref} "
                          "(pass --base <PR target> for a PR)", file=sys.stderr)
                    break
        if not base:
            print("check_copyright: no upstream ref found, pass --base", file=sys.stderr)
            return 2
        diff_args, new_rev, old_rev = [base, "HEAD"], "HEAD:", base

    # -z: paths NUL-separated and not quoted (non-ASCII names stay usable)
    tokens = git("diff", "--name-status", "-z", "--diff-filter=AMR", *diff_args).split("\0")
    entries = []
    i = 0
    while i < len(tokens) and tokens[i]:
        kind = tokens[i][0]
        if kind == "R":
            entries.append((kind, tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            entries.append((kind, tokens[i + 1], tokens[i + 1]))
            i += 2
    this_year = str(datetime.date.today().year)
    errors = []
    for kind, src, path in entries:
        try:
            new = git("show", f"{new_rev}{path}" if new_rev == "HEAD:" else f":{path}")
        except (RuntimeError, UnicodeDecodeError):
            continue
        block = copyright_block(new)
        found = misspellings(new) if block else []
        ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        if kind == "A" and not block and ext in SOURCE_EXTS:
            found.append("no copyright header (new source files start with the full header)")
        if kind == "A" and statement_count(new) > 1:
            found.append(f"{statement_count(new)} copyright statements in the header, only one allowed")
        if kind == "A" and block:
            year = this_year
            if not a.staged:
                added = git("log", "--diff-filter=A", "--format=%ad", "--date=format:%Y",
                            f"{old_rev}..HEAD", "--", path).split()
                year = added[-1] if added else this_year
            found += problems_in_block(block, year)
        elif kind in "MR" and block:
            old = None
            if old_rev:
                try:
                    old = git("show", f"{old_rev}:{src}")
                except (RuntimeError, UnicodeDecodeError):
                    pass
            ob = copyright_block(old) if old is not None else None
            if old is not None and statement_count(new) > statement_count(old):
                found.append("a copyright statement was added; extend the existing one instead")
            # compare header content, not diff line numbers: a rename or a body
            # edit leaves an unchanged (possibly legacy) header exempt
            touched = ob is None or [strip_prefix(l) for l in ob[2]] != [strip_prefix(l) for l in block[2]]
            if touched:
                old_first = None
                if ob:
                    ys = YEAR_RE.findall("\n".join(ob[2]))
                    old_first = ys[0] if ys else None
                found += problems_in_block(block, old_first)
        for p in found:
            errors.append(f"{path}: {p}")

    if errors:
        print("check_copyright: copyright header violations (4diac rule: ONE statement,\n"
              "  year the file was created, all holders comma-separated):", file=sys.stderr)
        for e in errors:
            print("  " + e, file=sys.stderr)
        print("Bypass only if you are sure: git commit/push --no-verify", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
