import ast
from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.review.analyzers.base import BaseAnalyzer

class ASTAnalyzer():
    name = "static_analysis"
    is_blocking = True
    
    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        filename = metadata.get("filename", "")
        
        # 1. Skip non-Python files
        if not filename.endswith(".py"):
            return []

        comments = []
        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            # If we can't parse it, we can't analyze it.
            # We might return a critical error or just let the LLM handle it.
            return [ReviewComment(
                line=e.lineno or 1,
                text=f"Syntax Error: {e.msg}",
                severity="critical"
            )]

        # 2. Run Checks
        for node in ast.walk(tree):
            # Rule: Detect 'print' statements (Production code shouldn't have print)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                comments.append(ReviewComment(
                    line=node.lineno,
                    text="Use a logger instead of 'print' statements in production code.",
                    severity="warning"
                ))
            
            # Rule: Detect 'eval' or 'exec' (Security Risk)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ["eval", "exec"]:
                comments.append(ReviewComment(
                    line=node.lineno,
                    text=f"Security Risk: Avoid using '{node.func.id}'.",
                    severity="critical"
                ))

            # Rule: Detect broad 'except:' blocks (Bad Practice)
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                comments.append(ReviewComment(
                    line=node.lineno,
                    text="Avoid bare 'except' blocks. Catch specific exceptions.",
                    severity="warning"
                ))

        return comments