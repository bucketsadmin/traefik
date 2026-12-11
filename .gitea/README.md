
# compose-lint → Markdown report

`compose_lint_md.py` converts the JSON output of [compose-lint](https://tmatens.github.io/compose-lint/) into a readable Markdown report. Use it for GitHub Actions job summaries, pull request comments, or saved CI artifacts.

compose-lint itself outputs `text`, `json` or `sarif`. This script reads `--format json`, which is compose-lint's versioned format for tools and scripts, and doesn't depend on the terminal text layout.

## Requirements

- Python 3.9+ (standard library only, nothing to install)
- compose-lint with JSON schema version `2` (tested with compose-lint 1.11.0)

## Usage

```bash
# 1. Produce the JSON report
compose-lint --format json --fail-on critical --output lint.json docker-compose.yml

# 2. Convert it to Markdown
python compose_lint_md.py lint.json --fail-on critical -o report.md
```

Reading from stdin also works:

```bash
compose-lint --format json docker-compose.yml | python compose_lint_md.py - > report.md
```

### Options

| Option | Default | Description |
|--------|---------|-------------|
| `input` | *(required)* | Path to the compose-lint JSON report, or `-` to read stdin. |
| `-o`, `--output` | stdout | Write the Markdown to this file instead of stdout. |
| `--fail-on` | `high` | Threshold for the PASS/FAIL verdict: `low`, `medium`, `high` or `critical`. Use the same value you pass to compose-lint. |
| `--title` | tool name and version | Heading at the top of the report. |
| `--exit-code` | off | Exit with `1` when the verdict is FAIL. Without it the script exits `0` whatever the findings are. |

### Exit codes

| Code | Meaning |
|-----:|---------|
| 0 | Report written. With `--exit-code`, the verdict was also PASS. |
| 1 | `--exit-code` was set and the verdict is FAIL. |
| 2 | The input could not be read or is not valid JSON. |

If the report's schema version isn't `2`, the script prints a warning to stderr and still tries to produce a report.

## What the report contains

- **One section per Compose file** and a **findings table per service** with line, severity, rule ID (linked to the rule's documentation page) and message.
- **Suppressed findings** are labelled `⚪ SUPPRESSED (<original severity>)`, include the suppression reason from `.compose-lint.yml`, and don't count toward the verdict.
- **A "How to fix" section** where each fix can be expanded and lists its OWASP/CIS references. Identical fixes are shown once with every affected service listed. Fixes that name a specific image or port are shown per service.
- **Errors and warnings** reported by compose-lint, if there are any.
- **A summary** with counts by severity, the number of suppressed findings, and a ✅ PASS / ❌ FAIL verdict.

compose-lint's JSON doesn't include a verdict, so the script works one out: the result is **FAIL** if any finding that isn't suppressed is at or above `--fail-on`, or if compose-lint reported errors. Pass the same threshold to both tools so the verdicts agree.

### Example output

```markdown
#### Service: `portainer_agent`

| Line | Severity | Rule | Message |
|-----:|----------|------|---------|
| 2 | 🟡 MEDIUM | [CL-0006](https://tmatens.github.io/compose-lint/rules/CL-0006/) | Service does not drop all capabilities. ... |
| 10 | ⚪ SUPPRESSED (critical) | [CL-0001](https://tmatens.github.io/compose-lint/rules/CL-0001/) | Docker runtime socket mounted via ...<br>_Reason: required_ |

### Summary

**Findings:** 5 medium, 1 low · 4 suppressed (not counted)

✅ **PASS** · threshold: `critical`
```

## GitHub Actions

This workflow lints the Compose file, adds the Markdown report to the run's job summary, and uploads the report as an artifact. It assumes the script is committed at `.github/scripts/compose_lint_md.py`.

```yaml
# .github/workflows/compose-lint.yml
name: Compose Lint
on: [push, pull_request]

permissions: {}

jobs:
  compose-lint:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    env:
      FAIL_ON: critical
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install compose-lint
        run: pip install compose-lint==1.11.0

      - name: Lint and build Markdown report
        shell: bash
        run: |
          set +e
          compose-lint --format json --fail-on "$FAIL_ON" --output lint.json docker-compose.yml
          code=$?
          set -e
          python .github/scripts/compose_lint_md.py lint.json --fail-on "$FAIL_ON" -o compose-lint-report.md
          cat compose-lint-report.md >> "$GITHUB_STEP_SUMMARY"
          exit $code
```

Notes:

- **The job passes or fails on compose-lint's own exit code**, which the step saves and returns after the report is built. That means the report is published even when the lint fails. compose-lint exits `1` for findings at or above the threshold and `2` when it can't run or can't see the whole stack.
- **To lint more than one file**, list each one, e.g. `compose-lint --format json --output lint.json compose.yml compose.prod.yml`. The report gets one section per file.
- **The `permissions:` blocks** limit the job's token to read-only access.

---

