"""
Security Analyzer - checks for common security vulnerabilities.
"""
import re


class SecurityAnalyzer:
    """Analyzes code for security issues."""

    def __init__(self):
        self.name = "security"

    def check(self, code, file_path):
        """Run security checks on the code."""
        issues = []

        lines = code.split("\n")
        for i, line in enumerate(lines):
            lower = line.lower()
            if any(kw in lower for kw in ["api_key", "password", "secret_key"]):
                if "=" in line:
                    issues.append({
                        "line": i + 1,
                        "message": "Possible hardcoded secret detected",
                        "type": "security",
                    })

        return issues


def run_security_check(code, filename):
    """Standalone function to run security analysis."""
    analyzer = SecurityAnalyzer()
    return analyzer.check(code, filename)
