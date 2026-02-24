"""
Rules Loader — Parses .reviewbot/rules.yaml and prepares rules for LLM prompt injection.

HOW IT WORKS:
1. The repo being reviewed contains a `.reviewbot/rules.yaml` file
2. This file is fetched once per PR via the GitHub Contents API
3. Rules are parsed into Rule dataclasses
4. For each file under review, rules are filtered by `applies_to` glob patterns
5. Matching rules are rendered as numbered Markdown inside XML tags
6. The rendered string is injected into the LLM prompt via metadata["rules_context"]

WHY YAML ON DISK, MARKDOWN IN PROMPT:
- YAML is the standard for developer config (CI/CD, K8s, GitHub Actions) — easy to author
- Research shows LLMs comprehend numbered Markdown lists well across model families
- XML wrapper tags (<review_rules>) give the LLM clear boundaries for where rules start/end
- This hybrid approach is backed by 2024-2025 prompt engineering research
"""

from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import PurePosixPath

import yaml


@dataclass
class Rule:
    id: str
    description: str
    severity: str = "warning"  # "info" | "warning" | "critical"
    applies_to: list[str] = field(default_factory=list)


def parse_rules_yaml(content: str) -> list[Rule]:
    """
    Parse a rules YAML string into a list of Rule objects.

    Expected format:
        version: 1
        rules:
          - id: no-hardcoded-secrets
            severity: critical
            applies_to: ["*.json"]
            description: >
              Never hardcode secrets...

    Returns an empty list on any parse error (graceful degradation).
    """
    if not content or not content.strip():
        return []

    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        print(f"[RulesLoader] Failed to parse rules YAML: {e}")
        return []

    if not isinstance(data, dict):
        print("[RulesLoader] Rules YAML is not a dict — skipping")
        return []

    raw_rules = data.get("rules", [])
    if not isinstance(raw_rules, list):
        print("[RulesLoader] 'rules' key is not a list — skipping")
        return []

    rules = []
    for entry in raw_rules:
        if not isinstance(entry, dict):
            continue
        rule_id = entry.get("id")
        description = entry.get("description")
        if not rule_id or not description:
            print(f"[RulesLoader] Skipping rule missing id or description: {entry}")
            continue

        rules.append(Rule(
            id=str(rule_id),
            description=str(description).strip(),
            severity=str(entry.get("severity", "warning")).lower(),
            applies_to=entry.get("applies_to", []),
        ))

    print(f"[RulesLoader] Parsed {len(rules)} rules")
    return rules


def filter_rules(rules: list[Rule], filename: str) -> list[Rule]:
    """
    Filter rules to only those whose `applies_to` globs match the given filename.

    Matching logic:
    - If a rule has no applies_to patterns, it matches ALL files
    - Glob matching is done against the basename (e.g., "master.json")
      AND the full path (e.g., "sync_buckets/foo/default/master.json")
    - Standard fnmatch patterns: *.json, master.json, *Module.json, etc.
    """
    if not rules:
        return []

    basename = PurePosixPath(filename).name
    matched = []

    for rule in rules:
        # No applies_to = matches everything
        if not rule.applies_to:
            matched.append(rule)
            continue

        for pattern in rule.applies_to:
            # Match against both basename and full path
            if fnmatch(basename, pattern) or fnmatch(filename, pattern):
                matched.append(rule)
                break  # Don't add same rule twice

    return matched


def render_rules_for_prompt(rules: list[Rule]) -> str:
    """
    Render filtered rules as numbered Markdown inside XML tags.

    Output format:
        <review_rules>
        The following custom review rules MUST be checked. Flag any violations
        and cite the rule ID in your comment.

        1. **no-hardcoded-secrets** [CRITICAL]
           Never hardcode secrets like API keys...

        2. **timeout-budget** [WARNING]
           The sum of timeoutInMilliSeconds...
        </review_rules>

    Returns "" if no rules to render.
    """
    if not rules:
        return ""

    lines = [
        "<review_rules>",
        "The following custom review rules MUST be checked against the code changes. "
        "Flag any violations and cite the rule ID (e.g., [no-hardcoded-secrets]) in your comment.",
        "",
    ]

    for i, rule in enumerate(rules, 1):
        severity_tag = rule.severity.upper()
        lines.append(f"{i}. **{rule.id}** [{severity_tag}]")
        # Indent description lines under the rule number
        for desc_line in rule.description.split("\n"):
            stripped = desc_line.strip()
            if stripped:
                lines.append(f"   {stripped}")
        lines.append("")  # Blank line between rules

    lines.append("</review_rules>")
    return "\n".join(lines)
