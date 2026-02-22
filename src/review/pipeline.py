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

        # --- STAGE 2a: Enrichment Analyzers (e.g., RAG) ---
        # These run first because they add context to metadata that
        # other non-blocking analyzers (like LLM) need.
        enrichment = [a for a in non_blocking if getattr(a, "is_enrichment", False)]
        regular_nb = [a for a in non_blocking if not getattr(a, "is_enrichment", False)]

        if enrichment:
            print(f"📚 Running enrichment analyzers: {[a.name for a in enrichment]}")
            tasks = [a.analyze(content, metadata) for a in enrichment]
            await asyncio.gather(*tasks)
            # Enrichment analyzers modify metadata in-place (e.g., adding rag_context)
            # They don't produce comments, so we don't collect results here

        # --- STAGE 2b: Non-Blocking Analyzers ---
        if regular_nb:
            print(f"🧠 Running non-blocking analyzers: {[a.name for a in regular_nb]}")
            tasks = [a.analyze(content, metadata) for a in regular_nb]
            stage2_results = await asyncio.gather(*tasks)

            for res_list in stage2_results:
                results.extend(res_list)

        return results