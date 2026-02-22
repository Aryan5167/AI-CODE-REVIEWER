"""
Security Analyzer - checks for common security vulnerabilities.
"""
import re


class SecurityAnalyzer:
    """Analyzes code for security issues."""
    
    def __init__(self):
        self.name = "security"
    
    def check(self, code: str, file_path: str) -> list:
        """Run security checks on the code."""
        issues = []
        
        # Check for hardcoded secrets
        secret_patterns = [
            r'(?:api_key|apikey|secret|password|token)\s*=\s*["\'][^"\']+["\']',
            r'(?:AWS_ACCESS_KEY|AWS_SECRET)',
        ]
        
        for pattern in secret_patterns:
            for match in re.finditer(pattern, code, re.IGNORECASE):
                issues.append({
                    "line": code[:match.start()].count('
') + 1,
                    "message": f"Possible hardcoded secret: {match.group()[:30]}...",
                    "type": "security",
                })
        
        # Check for SQL injection
        if "f\"SELECT" in code or "f'SELECT" in code:
            issues.append({
                "line": 0,
                "message": "Possible SQL injection via f-string",
                "type": "security",
            })
        
        return issues


def run_security_check(code, filename):
    """Standalone function to run security analysis."""
    analyzer = SecurityAnalyzer()
    return analyzer.check(code, filename)
