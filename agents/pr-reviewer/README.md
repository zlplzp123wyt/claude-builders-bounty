# 🤖 claude-review — Automated PR Review Agent

A CLI tool and GitHub Action that analyzes GitHub Pull Requests and generates structured Markdown review reports.

> **$150 Bounty Submission** — [Issue #4](https://github.com/claude-builders-bounty/claude-builders-bounty/issues/4)

## Features

- 🔍 **CLI tool** — Review any GitHub PR from the command line
- 🤖 **GitHub Action** — Auto-review PRs on every push
- 📋 **Structured output** — Summary, risks, suggestions, confidence score
- 🚀 **Zero dependencies** — Pure Python standard library
- 🔒 **Security detection** — Flags common vulnerabilities in diffs

## Quick Start

### CLI Usage

```bash
# Install (no pip needed — single file)
git clone https://github.com/zlplzp123wyt/claude-builders-bounty
cd claude-builders-bounty
pip install -e .  # or just run python3 claude_review.py directly

# Review a PR
claude-review --pr https://github.com/psf/requests/pull/7310

# Save to file
claude-review --pr https://github.com/owner/repo/pull/42 -o review.md

# JSON output
claude-review --pr https://github.com/owner/repo/pull/42 --json

# Read diff from stdin
git diff | claude-review --stdin --pr https://github.com/owner/repo/pull/42
```

### Environment Variables

| Variable | Description |
|----------|-------------|
| `GITHUB_TOKEN` | GitHub personal access token (optional, increases rate limits) |

```bash
export GITHUB_TOKEN=ghp_xxxxxxxxxxxx
claude-review --pr https://github.com/owner/repo/pull/42
```

### GitHub Action

Add this workflow to your repository (`.github/workflows/pr-review.yml`):

```yaml
name: PR Review Agent

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  contents: read
  pull-requests: write

jobs:
  review:
    runs-on: ubuntu-latest
    name: Automated PR Review
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Generate review
        id: review
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          python3 ${{ github.workspace }}/claude_review.py \
            --pr "${{ github.event.pull_request.html_url }}" \
            --output /tmp/review.md

      - name: Post review comment
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const review = fs.readFileSync('/tmp/review.md', 'utf8');
            const { data: comments } = await github.rest.issues.listComments({
              owner: context.repo.owner, repo: context.repo.repo,
              issue_number: context.issue.number,
            });
            const botComment = comments.find(c =>
              c.user.type === 'Bot' && c.body.includes('Automated PR Review')
            );
            if (botComment) {
              await github.rest.issues.updateComment({
                owner: context.repo.owner, repo: context.repo.repo,
                comment_id: botComment.id, body: review,
              });
            } else {
              await github.rest.issues.createComment({
                owner: context.repo.owner, repo: context.repo.repo,
                issue_number: context.issue.number, body: review,
              });
            }
```

## Output Format

Each review includes:

### 📋 Summary of Changes
2–3 sentence overview: PR title, author, files changed, line counts, and purpose.

### ⚠️ Identified Risks
- 🔒 Security risks (hardcoded secrets, eval/exec, SQL injection, XSS)
- 📏 Large PR warnings (>500 lines)
- 🧪 Missing test coverage
- 📦 Dependency changes
- ⚙️ Configuration/deployment changes
- 🗑️ Removed tests
- ⚠️ TODO/FIXME markers

### 💡 Improvement Suggestions
- Debug statement removal
- Bare except clause warnings
- Magic number extraction
- Missing comments on complex code
- Documentation updates

### 📊 Confidence Score
- 🟢 **High** — Small, well-scoped changes
- 🟡 **Medium** — Moderate complexity, manual review recommended
- 🔴 **Low** — High complexity/risk, thorough review needed

## Sample Output

See [`examples/`](examples/) for real-world review outputs:

- **sample_review_1.md** — [psf/requests#7310](https://github.com/psf/requests/pull/7310) (DigestAuth FIPS fix)
- **sample_review_2.md** — [fastapi/fastapi#15263](https://github.com/fastapi/fastapi/pull/15263) (pygments bump)

## CLI Arguments

| Argument | Description |
|----------|-------------|
| `--pr URL` | GitHub PR URL (required) |
| `-o`, `--output FILE` | Output file path (default: stdout) |
| `--json` | Output as JSON instead of Markdown |
| `--stdin` | Read diff from stdin instead of fetching |
| `--token TOKEN` | GitHub token (or use `GITHUB_TOKEN` env) |

## How It Works

1. **Parse** the GitHub PR URL to extract owner, repo, and PR number
2. **Fetch** the PR diff and metadata via GitHub API
3. **Analyze** the diff for security issues, size, test coverage, patterns
4. **Generate** a structured Markdown report with summary, risks, suggestions, and confidence

## Requirements

- Python 3.8+
- Internet access (to fetch PRs from GitHub API)
- No external dependencies

## License

MIT
