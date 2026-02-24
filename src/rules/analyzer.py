"""
Rules Analyzer — Enriches LLM reviews with custom rules and sibling context.

HOW IT FITS IN THE PIPELINE:
This follows the exact same enrichment pattern as RAGAnalyzer:
1. Runs in Stage 2a (enrichment) — before LLMAnalyzer
2. Does NOT produce review comments directly
3. Modifies metadata in-place:
   - metadata["rules_context"] — formatted rules for the LLM prompt
   - metadata["sibling_context"] — master.json content for sync-bucket files
4. LLMAnalyzer reads these from metadata when building its prompt

WHY A SEPARATE ANALYZER (NOT MERGED INTO RAG):
- RAG and Rules serve different purposes:
  - RAG: "find relevant code in the codebase" (vector search, embeddings)
  - Rules: "apply these specific review instructions" (YAML config, no embeddings)
- A repo can use RAG, Rules, both, or neither
- Keeping them separate means either can be disabled without affecting the other
- The pipeline handles ordering: both enrichment analyzers run before LLM

WHAT HAPPENS IF NO RULES EXIST:
- metadata["rules_context"] = "" (empty string)
- metadata["sibling_context"] = "" (empty string)
- The LLM prompt still works — empty strings just disappear from the template
- This is the same graceful degradation pattern as RAGAnalyzer
"""

from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.rules.loader import filter_rules, render_rules_for_prompt
from src.rules.context import detect_sync_bucket, fetch_sibling_context


class RulesAnalyzer:
    """
    Enriches the review metadata with custom rules and workflow context.

    This analyzer:
    1. Reads pre-parsed rules from metadata["parsed_rules"] (fetched once per PR)
    2. Filters rules by the current file's name
    3. Renders matching rules as formatted text for the LLM prompt
    4. If the file is in a sync bucket, fetches master.json as sibling context
    """
    name = "custom_rules"
    is_blocking = False
    is_enrichment = True  # Runs in Stage 2a, before LLMAnalyzer

    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        """
        Enrich metadata with rules_context and sibling_context.

        Returns empty comments list (enrichment only — value is in the side effects).
        """
        # Step 1: Get pre-parsed rules from metadata
        # These were fetched once per PR in github/service.py and passed through
        parsed_rules = metadata.get("parsed_rules", [])

        if not parsed_rules:
            metadata["rules_context"] = ""
            metadata["sibling_context"] = ""
            return []

        filename = metadata.get("filename", "")

        try:
            # Step 2: Filter rules by filename glob patterns
            applicable_rules = filter_rules(parsed_rules, filename)
            print(f"[RulesAnalyzer] {len(applicable_rules)}/{len(parsed_rules)} rules apply to {filename}")

            # Step 3: Render matching rules for the LLM prompt
            metadata["rules_context"] = render_rules_for_prompt(applicable_rules)

            # Step 4: Fetch sibling context if this is a sync-bucket file
            bucket_path = detect_sync_bucket(filename)
            if bucket_path:
                print(f"[RulesAnalyzer] Detected sync bucket: {bucket_path}")
                is_master = filename.endswith("/master.json") or filename == "master.json"

                if is_master:
                    # When reviewing master.json ITSELF, the LLM only gets the diff
                    # (changed lines). But structural rules like "mutually exclusive
                    # edges" and "timeout budget" need the FULL file to reason about
                    # the complete workflow graph. Provide it as sibling context.
                    metadata["sibling_context"] = (
                        "<sibling_context>\n"
                        "## Full File Structure (master.json)\n"
                        "The diff above shows only the changed lines. Below is the COMPLETE "
                        "master.json so you can analyze the full workflow structure — trace "
                        "all paths, check edge exclusivity, sum timeouts, etc.\n\n"
                        "```json\n"
                        f"{content}\n"
                        "```\n"
                        "</sibling_context>"
                    )
                    print(f"[RulesAnalyzer] Included full master.json as structural context ({len(content)} chars)")
                elif metadata.get("vcs_client"):
                    metadata["sibling_context"] = await fetch_sibling_context(
                        client=metadata["vcs_client"],
                        owner=metadata.get("owner", ""),
                        repo=metadata.get("repo_name", ""),
                        bucket_path=bucket_path,
                        current_file=filename,
                        ref=metadata.get("head_sha", "main"),
                    )
                else:
                    metadata["sibling_context"] = ""
            else:
                metadata["sibling_context"] = ""

            return []  # Enrichment only — no comments produced

        except Exception as e:
            print(f"[RulesAnalyzer] Error: {e}")
            import traceback
            traceback.print_exc()
            metadata["rules_context"] = ""
            metadata["sibling_context"] = ""
            return []  # Graceful failure — LLM still works without rules
