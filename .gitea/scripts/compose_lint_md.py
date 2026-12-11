#!/usr/bin/env python3
"""Convert compose-lint `--format json` output into a Markdown report.

Usage:
    compose-lint --format json docker-compose.yml > lint.json
    python compose_lint_md.py lint.json --fail-on critical -o report.md
    python compose_lint_md.py - < lint.json >> "$GITHUB_STEP_SUMMARY"

Standard library only; requires Python 3.9+.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict

SEVERITIES = ["critical", "high", "medium", "low"]
SEVERITY_ICONS = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵"}
RULE_DOC_URL = "https://tmatens.github.io/compose-lint/rules/{}/"
SUPPORTED_SCHEMA_VERSIONS = {"2"}


def cell(text: str) -> str:
    """Make text safe for a single Markdown table cell."""
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    return re.sub(r"\s*\n\s*", "<br>", text.strip())


def fenced(text: str, lang: str = "text") -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{lang}\n{text.rstrip()}\n{fence}"


def reference(ref: str) -> str:
    return f"<{ref}>" if re.match(r"https?://", ref) else ref


def rule_link(rule_id: str) -> str:
    return f"[{rule_id}]({RULE_DOC_URL.format(rule_id)})"


def counts_text(counter: Counter) -> str:
    parts = [f"{counter[s]} {s}" for s in SEVERITIES if counter[s]]
    return ", ".join(parts) if parts else "no findings"


def render(report: dict, fail_on: str, title: str) -> tuple[str, bool]:
    findings = report.get("findings", [])
    tool = report.get("tool", {})
    out: list[str] = []

    heading = title or f"{tool.get('name', 'compose-lint')} {tool.get('version', '')}".strip()
    out.append(f"## {heading}\n")

    by_file: dict[str, list[dict]] = defaultdict(list)
    for f in findings:
        by_file[f.get("file", "(unknown file)")].append(f)

    total_active: Counter = Counter()
    total_suppressed = 0
    threshold = SEVERITIES.index(fail_on)

    files = ", ".join(f"`{name}`" for name in by_file) or "_none_"
    out.append(f"**Files:** {files} · **Fail-on:** `{fail_on}`\n")

    for file_name, file_findings in by_file.items():
        out.append(f"### `{file_name}`\n")

        by_service: dict[str, list[dict]] = defaultdict(list)
        for f in file_findings:
            by_service[f.get("service") or "(top level)"].append(f)

        # Keyed by (rule, fix text): some fixes name the service's own image or port.
        fixes: dict[tuple[str, str], tuple[dict, list[str]]] = {}
        for service, items in by_service.items():
            items.sort(key=lambda f: f.get("line") or 0)
            out.append(f"#### Service: `{service}`\n")
            out.append("| Line | Severity | Rule | Message |")
            out.append("|-----:|----------|------|---------|")
            for f in items:
                sev = f.get("severity", "").lower()
                rule = f.get("rule_id", "")
                message = cell(f.get("message", ""))
                if f.get("suppressed"):
                    total_suppressed += 1
                    severity = f"⚪ SUPPRESSED ({sev})"
                    reason = f.get("suppression_reason")
                    if reason:
                        message += f"<br>_Reason: {cell(reason)}_"
                else:
                    total_active[sev] += 1
                    severity = f"{SEVERITY_ICONS.get(sev, '')} {sev.upper()}".strip()
                    if f.get("fix") or f.get("references"):
                        _, services = fixes.setdefault((rule, f.get("fix") or ""), (f, []))
                        if service not in services:
                            services.append(service)
                out.append(f"| {f.get('line', '')} | {severity} | {rule_link(rule)} | {message} |")
            out.append("")

        if fixes:
            out.append("#### How to fix\n")
            for (rule, _), (f, services) in sorted(fixes.items(), key=lambda kv: kv[0]):
                applies_to = ", ".join(services)
                out.append(
                    f"<details>\n<summary><b>{rule}</b> — {f.get('severity', '').upper()}"
                    f" · {applies_to}</summary>\n"
                )
                if f.get("fix"):
                    out.append(fenced(f["fix"]) + "\n")
                refs = f.get("references") or []
                if refs:
                    out.append("**References:**\n")
                    out.extend(f"- {reference(r)}" for r in refs)
                    out.append("")
                out.append("</details>\n")

    for kind in ("errors", "warnings"):
        entries = report.get(kind) or []
        if entries:
            out.append(f"### {kind.capitalize()}\n")
            for e in entries:
                text = e if isinstance(e, str) else json.dumps(e, ensure_ascii=False)
                out.append(f"- {cell(text)}")
            out.append("")

    failing = sum(total_active[s] for s in SEVERITIES[: threshold + 1])
    passed = failing == 0 and not report.get("errors")
    out.append("### Summary\n")
    out.append(
        f"**Findings:** {counts_text(total_active)} · "
        f"{total_suppressed} suppressed (not counted)\n"
    )
    if passed:
        out.append(f"✅ **PASS** · threshold: `{fail_on}`")
    else:
        reason = f"{failing} finding(s) at or above `{fail_on}`" if failing else "compose-lint reported errors"
        out.append(f"❌ **FAIL** · {reason}")
    out.append("\nDetails on any rule: `compose-lint --explain <RULE-ID>`\n")
    return "\n".join(out), passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", help="compose-lint JSON report file, or '-' for stdin")
    parser.add_argument("-o", "--output", help="write Markdown here (default: stdout)")
    parser.add_argument("--fail-on", choices=SEVERITIES, default="high",
                        help="threshold used for the PASS/FAIL verdict (default: high)")
    parser.add_argument("--title", default="", help="report heading (default: tool name and version)")
    parser.add_argument("--exit-code", action="store_true",
                        help="exit 1 when the verdict is FAIL (default: always exit 0)")
    args = parser.parse_args()

    try:
        if args.input == "-":
            raw = sys.stdin.buffer.read()
        else:
            with open(args.input, "rb") as fh:
                raw = fh.read()
        # Windows PowerShell's `>` redirection writes UTF-16 with a BOM.
        encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        report = json.loads(raw.decode(encoding))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"error: cannot read compose-lint JSON: {exc}", file=sys.stderr)
        return 2

    version = str(report.get("version", ""))
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        print(f"warning: untested compose-lint JSON schema version {version!r}", file=sys.stderr)

    markdown, passed = render(report, args.fail_on, args.title)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(markdown)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(markdown)

    return 1 if args.exit_code and not passed else 0


if __name__ == "__main__":
    sys.exit(main())
