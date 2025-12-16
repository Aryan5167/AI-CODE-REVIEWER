import asyncio
from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.review.analyzers.ast_analyzer import ASTAnalyzer
from src.llm.factory import get_llm_client
from src.review.utils import parse_diff  # <--- Import this

class ReviewPipeline:
    def __init__(self):
        self.blocking_analyzers = [ASTAnalyzer()]
        
    async def run(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        results = []
        
        # --- STAGE 1: Static Analysis (AST) ---
        # AST works on the FULL content, so line numbers are already real.
        print("⚡ Starting Stage 1: Static Analysis (AST)")
        blocking_tasks = [analyzer.analyze(content, metadata) for analyzer in self.blocking_analyzers]
        blocking_results = await asyncio.gather(*blocking_tasks)
        
        has_critical_issues = False
        for res in blocking_results:
            results.extend(res)
            if any(c.severity == "critical" for c in res):
                has_critical_issues = True

        if has_critical_issues:
            print("🛑 Critical issues found. Skipping LLM review.")
            results.append(ReviewComment(
                line=1,
                text="[System] Critical issues detected. LLM review skipped.",
                severity="info"
            ))
            return results

        # --- STAGE 2: LLM Review ---
        print("🧠 Starting Stage 2: LLM Review")
        llm_client = get_llm_client()
        
        # logic: Prefer Diff. If Diff exists, we MUST map the lines.
        diff_text = metadata.get("diff")
        print("diff_text", diff_text)
        target_for_llm = diff_text if diff_text else content
        is_using_diff = bool(diff_text)
        
        try:
            llm_response = await llm_client.analyze_fragment(target_for_llm, metadata)
            print("llm_response", llm_response)
            raw_comments = llm_response.get("comments", [])
            
            # --- THE TRANSLATION LAYER ---
            if is_using_diff:
                print("🗺️ Mapping diff lines to file lines...")
                line_map = parse_diff(diff_text)
                
                # Create a set of valid real lines for quick lookup
                valid_real_lines = set(line_map.values())
                
                for c in raw_comments:
                    llm_line = c.get("line")
                    
                    # Case A: LLM gave us the Diff String Index (e.g., 4)
                    mapped_line = line_map.get(llm_line)
                    
                    if mapped_line:
                        c["line"] = mapped_line
                        results.append(ReviewComment(**c))
                        print(f"  ✅ Mapped relative line {llm_line} -> {mapped_line}")
                        
                    # Case B: LLM was smart and gave us the Real File Line (e.g., 21)
                    elif llm_line in valid_real_lines:
                        # It's already correct! Keep it.
                        results.append(ReviewComment(**c))
                        print(f"  ✅ Accepted real line {llm_line} (LLM calculated it)")
                        
                    else:
                        print(f"  ⚠️ Skipping comment on line {llm_line} (Not in diff map)")
            else:
                # If we sent full content, LLM lines are already real lines.
                results.extend([ReviewComment(**c) for c in raw_comments])
            
        except Exception as e:
            print(f"⚠️ LLM Pipeline Error: {e}")
            results.append(ReviewComment(line=1, text="LLM analysis failed.", severity="warning"))
        
        return results