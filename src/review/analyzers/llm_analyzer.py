from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.llm.factory import get_llm_client
from src.review.utils import parse_diff

class LLMAnalyzer:
    name = "ai_review"
    is_blocking = False

    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        llm_client = get_llm_client()
        
        # Decide content source
        diff_text = metadata.get("diff")
        target_for_llm = diff_text if diff_text else content
        is_using_diff = bool(diff_text)

        try:
            print(f"🧠 [LLMAnalyzer] Analyzing...")
            response = await llm_client.analyze_fragment(target_for_llm, metadata)
            raw_comments = response.get("comments", [])
            
            # --- Line Mapping Logic (Moved here) ---
            final_comments = []
            if is_using_diff:
                line_map = parse_diff(diff_text)
                valid_real_lines = set(line_map.values())
                
                for c in raw_comments:
                    llm_line = c.get("line")
                    mapped_line = line_map.get(llm_line)
                    
                    if mapped_line:
                        c["line"] = mapped_line
                        final_comments.append(ReviewComment(**c))
                    elif llm_line in valid_real_lines:
                        final_comments.append(ReviewComment(**c))
            else:
                final_comments = [ReviewComment(**c) for c in raw_comments]
                
            return final_comments

        except Exception as e:
            print(f"⚠️ [LLMAnalyzer] Error: {e}")
            return []