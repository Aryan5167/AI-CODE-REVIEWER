"""
Sibling Context — Detects sync-bucket files and fetches master.json as context.

WHY SIBLING CONTEXT:
When reviewing a module config (e.g., POIOCRModule.json) inside a sync bucket,
the LLM needs to understand the workflow structure to apply rules like:
- "timeout sum across worst-case path must be <= 55s" (needs master.json)
- "edges must be mutually exclusive" (needs master.json navigation)
- "prefer SwitchCase over multiple ResponseBuilders" (needs master.json routing)

Without master.json, the LLM only sees the individual module config in isolation.
With it, the LLM can reason about how the module fits into the workflow.

HOW IT WORKS:
1. detect_sync_bucket() checks if the filename matches sync_buckets/*/default/*
2. If yes, fetch_sibling_context() grabs master.json from the same directory
3. The content is wrapped in <sibling_context> XML tags for clear prompt boundaries
"""

import re


def detect_sync_bucket(filename: str) -> str | None:
    """
    Check if a file is inside a sync bucket's default directory.

    Expected path patterns:
        sync_buckets/<bucket_name>/default/<file>.json
        sync_buckets/<bucket_name>/default/master.json

    Returns the bucket directory path (e.g., "sync_buckets/CVLKRAUpload/default")
    or None if the file is not in a sync bucket.
    """
    # Match: sync_buckets/<anything>/default/<anything>
    match = re.match(r"^(sync_buckets/[^/]+/default)/[^/]+$", filename)
    if match:
        return match.group(1)
    return None


async def fetch_sibling_context(
    client,  # GitHubClient — not type-hinted to avoid circular imports
    owner: str,
    repo: str,
    bucket_path: str,
    current_file: str,
    ref: str = "main",
) -> str:
    """
    Fetch master.json from the same sync bucket as additional context.

    Args:
        client: GitHubClient instance (already authenticated)
        owner: Repo owner (e.g., "Aryan5167")
        repo: Repo name (e.g., "thomas-config")
        bucket_path: The bucket directory (e.g., "sync_buckets/CVLKRAUpload/default")
        current_file: The file being reviewed (skip if it IS master.json)
        ref: Git ref to fetch from (commit SHA or branch name)

    Returns:
        Formatted sibling context string wrapped in XML tags, or "" if:
        - The current file is master.json itself (already in the diff)
        - master.json doesn't exist in this bucket
        - Any fetch error occurs
    """
    # If the file being reviewed IS master.json, no need to fetch it as context
    if current_file.endswith("/master.json") or current_file == "master.json":
        return ""

    master_path = f"{bucket_path}/master.json"

    try:
        content = await client.get_file_content_by_path(owner, repo, master_path, ref=ref)
        if not content or not content.strip():
            return ""

        return (
            "<sibling_context>\n"
            "## Workflow Structure (master.json from same sync bucket)\n"
            "Use this to understand the module execution order, conditional routing, "
            "and how the changed file fits into the overall workflow.\n\n"
            "```json\n"
            f"{content}\n"
            "```\n"
            "</sibling_context>"
        )

    except Exception as e:
        print(f"[SiblingContext] Could not fetch {master_path}: {e}")
        return ""
