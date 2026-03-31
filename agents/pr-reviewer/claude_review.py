#!/usr/bin/env python3
"""
claude-review: A CLI tool that reviews GitHub PRs and outputs structured Markdown reports.

Usage:
    claude-review --pr https://github.com/owner/repo/pull/123
    claude-review --pr https://github.com/owner/repo/pull/123 --output review.md
    cat diff.txt | claude-review --stdin --pr https://github.com/owner/repo/pull/123
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
from typing import Optional


def parse_pr_url(url: str) -> dict:
    """Parse a GitHub PR URL into owner, repo, and PR number."""
    pattern = r"https?://github\.com/([^/]+)/([^/]+)/pull/(\d+)"
    match = re.match(pattern, url.strip().rstrip("/"))
    if not match:
        raise ValueError(f"Invalid PR URL: {url}")
    return {
        "owner": match.group(1),
        "repo": match.group(2),
        "pr_number": int(match.group(3)),
    }


def fetch_pr_diff(owner: str, repo: str, pr_number: int, token: Optional[str] = None) -> str:
    """Fetch the diff of a GitHub PR using the GitHub API."""
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}"
    headers = {
        "Accept": "application/vnd.github.v3.diff",
        "User-Agent": "claude-review/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError(f"PR not found: {owner}/{repo}#{pr_number}")
        elif e.code == 403:
            raise RuntimeError("GitHub API rate limit exceeded. Set GITHUB_TOKEN to increase limits.")
        raise RuntimeError(f"GitHub API error: {e.code} {e.reason}")


def fetch_pr_metadata(owner: str, repo: str, pr_number: int, token: Optional[str] = None) -> dict:
    """Fetch PR metadata (title, description, author, etc.)."""
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}"
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "claude-review/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError:
        return {}


def analyze_diff(diff: str, metadata: dict) -> dict:
    """
    Analyze a PR diff and return structured review data.
    This performs static analysis without requiring an LLM.
    """
    if not diff or diff.strip() == "":
        return {
            "summary": "Empty diff — no changes detected.",
            "risks": [],
            "improvements": ["Verify that the PR contains actual changes."],
            "confidence": "Low",
        }

    lines = diff.split("\n")
    added_lines = [l for l in lines if l.startswith("+") and not l.startswith("+++")]
    removed_lines = [l for l in lines if l.startswith("-") and not l.startswith("---")]

    # Parse files changed
    files_changed = []
    current_file = None
    for line in lines:
        if line.startswith("diff --git"):
            parts = line.split(" b/")
            if len(parts) > 1:
                current_file = parts[1].strip()
                files_changed.append({"name": current_file, "additions": 0, "deletions": 0})
        elif line.startswith("+") and not line.startswith("+++") and files_changed:
            files_changed[-1]["additions"] += 1
        elif line.startswith("-") and not line.startswith("---") and files_changed:
            files_changed[-1]["deletions"] += 1

    title = metadata.get("title", "Unknown PR")
    body = (metadata.get("body") or "")[:500]
    author = metadata.get("user", {}).get("login", "unknown")
    total_additions = sum(f["additions"] for f in files_changed)
    total_deletions = sum(f["deletions"] for f in files_changed)

    # Build summary
    file_names = [f["name"] for f in files_changed]
    file_categories = categorize_files(file_names)
    summary_parts = [
        f'"{title}" by @{author} modifies {len(files_changed)} file(s) '
        f"(+{total_additions}/−{total_deletions} lines)."
    ]
    if file_categories:
        summary_parts.append(f"Changes span: {', '.join(file_categories)}.")
    if body:
        clean_body = body.replace("\n", " ").strip()
        if clean_body:
            summary_parts.append(f"Purpose: {clean_body[:200]}.")

    # Identify risks
    risks = identify_risks(diff, files_changed, added_lines, removed_lines)

    # Suggestions
    improvements = suggest_improvements(diff, files_changed, added_lines, removed_lines)

    # Confidence
    confidence = compute_confidence(files_changed, total_additions, total_deletions, risks)

    return {
        "summary": " ".join(summary_parts),
        "risks": risks,
        "improvements": improvements,
        "confidence": confidence,
        "stats": {
            "files_changed": len(files_changed),
            "additions": total_additions,
            "deletions": total_deletions,
            "files": file_names[:20],
        },
    }


def categorize_files(files: list) -> list:
    """Categorize changed files into groups."""
    categories = set()
    for f in files:
        if any(f.endswith(ext) for ext in [".yml", ".yaml"]):
            categories.add("CI/CD configuration")
        elif any(f.endswith(ext) for ext in [".md", ".txt", ".rst"]):
            categories.add("documentation")
        elif any(f.endswith(ext) for ext in [".test.js", ".spec.js", ".test.ts", ".spec.ts", ".test.py", "_test.go"]):
            categories.add("tests")
        elif any(f.endswith(ext) for ext in [".css", ".scss", ".html", ".jsx", ".tsx", ".svelte", ".vue"]):
            categories.add("frontend/UI")
        elif any(f.endswith(ext) for ext in [".py", ".js", ".ts", ".go", ".rs", ".java", ".rb"]):
            categories.add("source code")
        elif any(f.endswith(ext) for ext in [".json", ".toml", ".cfg", ".ini"]):
            categories.add("configuration")
        elif any(f.endswith(ext) for ext in [".sh", ".bash"]):
            categories.add("scripts")
        elif "dockerfile" in f.lower() or "docker-compose" in f.lower():
            categories.add("Docker/containerization")
        else:
            categories.add("other")
    return sorted(categories)


def identify_risks(diff: str, files: list, added: list, removed: list) -> list:
    """Identify potential risks in the diff."""
    risks = []
    added_text = "\n".join(added)
    removed_text = "\n".join(removed)

    # Security risks
    security_patterns = [
        (r"(?i)(password|secret|api_key|token)\s*=\s*['\"]", "Hardcoded secrets/credentials detected"),
        (r"(?i)eval\s*\(", "Use of eval() — potential code injection risk"),
        (r"(?i)exec\s*\(", "Use of exec() — potential code execution risk"),
        (r"(?i)subprocess\.call\(.*shell\s*=\s*True", "Shell injection risk: subprocess with shell=True"),
        (r"(?i)innerHTML\s*=", "Direct innerHTML assignment — XSS risk"),
        (r"(?i)dangerouslySetInnerHTML", "React dangerouslySetInnerHTML usage — XSS risk"),
        (r"(?i)disable.*ssl|verify\s*=\s*False", "SSL verification disabled"),
        (r"(?i)(?:SELECT|INSERT|UPDATE|DELETE).*%s|\.format\(|f\".*SELECT", "Possible SQL injection vulnerability"),
    ]
    for pattern, message in security_patterns:
        if re.search(pattern, added_text):
            risks.append(f"🔒 **Security**: {message}")

    # Size risks
    if len(added) + len(removed) > 500:
        risks.append(f"📏 **Large PR**: {len(added)} additions and {len(removed)} deletions across {len(files)} files — consider splitting into smaller PRs")

    # Test coverage
    test_files = [f for f in files if any(t in f["name"].lower() for t in ["test", "spec"])]
    source_files = [f for f in files if f not in test_files]
    if source_files and not test_files:
        risks.append("🧪 **No tests**: Source code changed but no test files updated — potential regression risk")

    # Dependency changes
    dep_files = [f for f in files if any(d in f["name"] for d in ["package.json", "requirements.txt", "Pipfile", "go.mod", "Cargo.toml", "Gemfile", "pom.xml"])]
    if dep_files:
        risks.append(f"📦 **Dependency change**: {', '.join(f['name'] for f in dep_files)} modified — review for breaking changes or vulnerabilities")

    # Config/deployment changes
    config_files = [f for f in files if any(c in f["name"].lower() for c in [".env", "config", "settings", "deploy", "kubernetes", "helm"])]
    if config_files:
        risks.append(f"⚙️ **Config/Deploy change**: {', '.join(f['name'] for f in config_files)} — verify environment-specific values")

    # Deleted tests
    deleted_tests = [l for l in removed if re.search(r"(?i)(def test_|it\(|describe\(|@Test)", l)]
    if deleted_tests:
        risks.append(f"🗑️ **Test removal**: {len(deleted_tests)} test function(s) removed — ensure intentional")

    # TODO/FIXME/HACK
    todos = [l for l in added if re.search(r"(?i)(TODO|FIXME|HACK|XXX|WORKAROUND)", l)]
    if todos:
        risks.append(f"⚠️ **Technical debt**: {len(todos)} TODO/FIXME/HACK marker(s) added")

    # Catch-all for small PR with no detected risks
    if not risks:
        risks.append("✅ No significant risks detected")

    return risks


def suggest_improvements(diff: str, files: list, added: list, removed: list) -> list:
    """Suggest improvements based on the diff."""
    suggestions = []
    added_text = "\n".join(added)

    # Logging
    print_stmts = len(re.findall(r"(?i)(console\.log|print\(|System\.out\.print|fmt\.Print|puts )", added_text))
    if print_stmts > 0:
        suggestions.append(f"🧹 Remove or replace {print_stmts} debug print/log statement(s) with proper logging")

    # Error handling
    bare_except = len(re.findall(r"except\s*:", added_text))
    if bare_except > 0:
        suggestions.append("🎯 Use specific exception types instead of bare `except:` clauses")

    # Magic numbers
    magic = re.findall(r"(?<!\w)(\d{3,})\s*[,;)\]}]", added_text)
    if magic:
        suggestions.append("🔢 Consider extracting magic numbers into named constants for readability")

    # Comments on complex logic
    if len(added) > 50:
        has_comments = any(l.strip().startswith(("#", "//", "*", "/*", '"""', "'''")) for l in added)
        if not has_comments:
            suggestions.append("📝 Add comments to explain complex logic in large changes")

    # Consistency
    if "TODO" in added_text or "FIXME" in added_text:
        suggestions.append("📋 Address or track TODO/FIXME items before merging")

    # Documentation
    doc_files = [f for f in files if any(d in f["name"] for d in [".md", ".rst", "README"])]
    source_files = [f for f in files if f not in doc_files]
    if source_files and not doc_files and len(added) > 20:
        suggestions.append("📚 Consider updating documentation to reflect code changes")

    # Catch-all
    if not suggestions:
        suggestions.append("👍 Code changes look clean — no specific improvements suggested")

    return suggestions


def compute_confidence(files: list, additions: int, deletions: int, risks: list) -> str:
    """Compute review confidence score."""
    score = 100

    # Penalize large changes
    total = additions + deletions
    if total > 1000:
        score -= 40
    elif total > 500:
        score -= 25
    elif total > 200:
        score -= 15

    # Penalize many files
    if len(files) > 20:
        score -= 30
    elif len(files) > 10:
        score -= 15

    # Penalize security risks
    security_risks = [r for r in risks if "🔒" in r]
    score -= len(security_risks) * 25

    # Penalize other significant risks
    other_risks = [r for r in risks if r != "✅ No significant risks detected"]
    score -= len(other_risks) * 5

    if score >= 75:
        return "High"
    elif score >= 45:
        return "Medium"
    else:
        return "Low"


def format_markdown(review: dict, pr_url: str) -> str:
    """Format the review as structured Markdown."""
    confidence_emoji = {"High": "🟢", "Medium": "🟡", "Low": "🔴"}
    emoji = confidence_emoji.get(review["confidence"], "⚪")

    lines = [
        "## 🤖 Automated PR Review",
        "",
        "### 📋 Summary of Changes",
        "",
        review["summary"],
        "",
        "### ⚠️ Identified Risks",
        "",
    ]

    for risk in review["risks"]:
        lines.append(f"- {risk}")

    lines.extend([
        "",
        "### 💡 Improvement Suggestions",
        "",
    ])

    for suggestion in review["improvements"]:
        lines.append(f"- {suggestion}")

    lines.extend([
        "",
        "### 📊 Confidence Score",
        "",
        f"{emoji} **{review['confidence']}** — ",
    ])

    if review["confidence"] == "High":
        lines.append("Changes are well-scoped and reviewable.")
    elif review["confidence"] == "Medium":
        lines.append("Moderate complexity — manual review recommended for flagged items.")
    else:
        lines.append("High complexity or risk — thorough manual review strongly recommended.")

    if "stats" in review:
        stats = review["stats"]
        lines.extend([
            "",
            "<details>",
            "<summary>📊 Diff Statistics</summary>",
            "",
            f"- **Files changed:** {stats['files_changed']}",
            f"- **Lines added:** {stats['additions']}",
            f"- **Lines removed:** {stats['deletions']}",
            f"- **Files:** {', '.join(stats['files'][:10])}{'...' if len(stats['files']) > 10 else ''}",
            "",
            "</details>",
        ])

    lines.extend([
        "",
        "---",
        f"*Generated by [claude-review](https://github.com/zlplzp123wyt/claude-builders-bounty) • [PR Link]({pr_url})*",
    ])

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Review GitHub PRs and output structured Markdown reports",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  claude-review --pr https://github.com/facebook/react/pull/1000
  claude-review --pr https://github.com/vercel/next.js/pull/5000 --output review.md
  claude-review --pr https://github.com/owner/repo/pull/42 --json
        """,
    )
    parser.add_argument("--pr", required=True, help="GitHub PR URL")
    parser.add_argument("--output", "-o", help="Output file path (default: stdout)")
    parser.add_argument("--json", action="store_true", help="Output as JSON instead of Markdown")
    parser.add_argument("--stdin", action="store_true", help="Read diff from stdin instead of fetching from GitHub")
    parser.add_argument("--token", help="GitHub token (or set GITHUB_TOKEN env var)")

    args = parser.parse_args()

    # Validate PR URL
    try:
        pr_info = parse_pr_url(args.pr)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    token = args.token or os.environ.get("GITHUB_TOKEN")

    # Fetch diff
    if args.stdin:
        diff = sys.stdin.read()
    else:
        print(f"Fetching PR: {pr_info['owner']}/{pr_info['repo']}#{pr_info['pr_number']}...", file=sys.stderr)
        diff = fetch_pr_diff(pr_info["owner"], pr_info["repo"], pr_info["pr_number"], token)

    # Fetch metadata
    metadata = fetch_pr_metadata(pr_info["owner"], pr_info["repo"], pr_info["pr_number"], token)

    # Analyze
    print("Analyzing changes...", file=sys.stderr)
    review = analyze_diff(diff, metadata)

    # Output
    if args.json:
        output = json.dumps(review, indent=2, ensure_ascii=False)
    else:
        output = format_markdown(review, args.pr)

    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"Review written to {args.output}", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
