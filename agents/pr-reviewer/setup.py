#!/usr/bin/env python3
"""Setup script for claude-review."""
from setuptools import setup

setup(
    name="claude-review",
    version="1.0.0",
    description="CLI tool that reviews GitHub PRs and outputs structured Markdown reports",
    author="claude-review",
    py_modules=["claude_review"],
    entry_points={
        "console_scripts": [
            "claude-review=claude_review:main",
        ],
    },
    python_requires=">=3.8",
)
