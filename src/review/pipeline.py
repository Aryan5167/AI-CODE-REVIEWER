import asyncio
from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.review.interfaces import Analyzer

class ReviewPipeline:
    def __init__(self, analyzers: List[Analyzer]):
        # ✅ DEPENDENCY INJECTION
        # We pass the tools IN, we don't create them here.
        self.analyzers = analyzers
        
    async def run(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        results = []
        
        # Split into blocking (Stage 1) and non-blocking (Stage 2)
        blocking = [a for a in self.analyzers if a.is_blocking]
        non_blocking = [a for a in self.analyzers if not a.is_blocking]
        
        # --- STAGE 1: Blocking Analyzers ---
        if blocking:
            print(f"⚡ Running blocking analyzers: {[a.name for a in blocking]}")
            tasks = [a.analyze(content, metadata) for a in blocking]
            stage1_results = await asyncio.gather(*tasks)
            
            critical_stop = False
            for res_list in stage1_results:
                results.extend(res_list)
                if any(c.severity == "critical" for c in res_list):
                    critical_stop = True
            
            if critical_stop:
                print("🛑 Critical issues found. Stopping pipeline.")
                return results

        # --- STAGE 2: Non-Blocking Analyzers ---
        if non_blocking:
            print(f"🧠 Running non-blocking analyzers: {[a.name for a in non_blocking]}")
            tasks = [a.analyze(content, metadata) for a in non_blocking]
            stage2_results = await asyncio.gather(*tasks)
            
            for res_list in stage2_results:
                results.extend(res_list)
                
        return results