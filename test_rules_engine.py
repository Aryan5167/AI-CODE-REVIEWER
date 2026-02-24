"""
Unit tests for Phase 5: Custom Rules Engine.

Tests the full rules pipeline in isolation — no PostgreSQL, no Ollama, no GitHub API needed.
Covers: parse_rules_yaml, filter_rules, render_rules_for_prompt, detect_sync_bucket, RulesAnalyzer.

Run with:
    python test_rules_engine.py
"""

import asyncio


# ─── Helpers ──────────────────────────────────────────────────────────────────

def section(title: str):
    print(f"\n{'─' * 50}")
    print(f"  {title}")
    print(f"{'─' * 50}")

def ok(msg: str):
    print(f"  ✓  {msg}")

def fail(msg: str):
    raise AssertionError(f"  ✗  {msg}")


# ─── Sample YAML ──────────────────────────────────────────────────────────────

VALID_YAML = """
version: 1

rules:
  - id: no-hardcoded-secrets
    severity: critical
    applies_to: ["*.json"]
    description: >
      Never hardcode secrets like API keys, passwords, or tokens.
      Use $.Secrets.* notation.

  - id: timeout-budget
    severity: warning
    applies_to: ["master.json", "*Module.json"]
    description: >
      The sum of timeoutInMilliSeconds of all APIModules in the worst-case
      path must be <= 55000ms (55 seconds).

  - id: test-cases-required
    severity: warning
    applies_to: ["*.json"]
    description: >
      If a new sync bucket is being created or significantly modified,
      verify that corresponding test cases exist in test_configs/.

  - id: repo-wide-rule
    severity: info
    description: >
      This rule has no applies_to so it applies to ALL files.
"""

MALFORMED_YAML = "rules: [{{bad yaml: >"

MISSING_FIELDS_YAML = """
rules:
  - id: missing-description
  - description: "Missing ID"
  - id: valid-rule
    description: "This one is valid"
    severity: info
"""


# ─── Test 1: parse_rules_yaml ─────────────────────────────────────────────────

def test_parse_rules_yaml():
    section("Test 1 — parse_rules_yaml")
    from src.rules.loader import parse_rules_yaml, Rule

    # 1a. Valid YAML → correct Rule objects
    rules = parse_rules_yaml(VALID_YAML)
    assert len(rules) == 4, f"Expected 4 rules, got {len(rules)}"
    ok(f"Parsed {len(rules)} rules from valid YAML")

    r = rules[0]
    assert r.id == "no-hardcoded-secrets"
    assert r.severity == "critical"
    assert r.applies_to == ["*.json"]
    assert "Never hardcode" in r.description
    ok(f"Rule[0]: id={r.id}, severity={r.severity}, applies_to={r.applies_to}")

    assert rules[1].id == "timeout-budget"
    assert rules[1].applies_to == ["master.json", "*Module.json"]
    ok(f"Rule[1]: id={rules[1].id}, applies_to={rules[1].applies_to}")

    # Universal rule has empty applies_to
    assert rules[3].id == "repo-wide-rule"
    assert rules[3].applies_to == []
    ok(f"Rule[3] (no applies_to): applies_to={rules[3].applies_to!r}")

    # 1b. Empty string → empty list (graceful)
    empty = parse_rules_yaml("")
    assert empty == [], f"Expected [] for empty string, got {empty}"
    ok("Empty string → [] (graceful)")

    # 1c. Malformed YAML → empty list (graceful)
    malformed = parse_rules_yaml(MALFORMED_YAML)
    assert malformed == [], f"Expected [] for malformed YAML, got {malformed}"
    ok("Malformed YAML → [] (graceful)")

    # 1d. Rules with missing id/description → only valid rule survives
    partial = parse_rules_yaml(MISSING_FIELDS_YAML)
    assert len(partial) == 1, f"Expected 1 valid rule, got {len(partial)}"
    assert partial[0].id == "valid-rule"
    ok(f"Missing id/description → skipped, 1 valid rule survives: {partial[0].id}")


# ─── Test 2: filter_rules ─────────────────────────────────────────────────────

def test_filter_rules():
    section("Test 2 — filter_rules")
    from src.rules.loader import parse_rules_yaml, filter_rules

    rules = parse_rules_yaml(VALID_YAML)
    # Rules:
    #   0: no-hardcoded-secrets → applies_to: ["*.json"]
    #   1: timeout-budget       → applies_to: ["master.json", "*Module.json"]
    #   2: test-cases-required  → applies_to: ["*.json"]
    #   3: repo-wide-rule       → applies_to: [] (matches everything)

    # 2a. master.json matches *.json, master.json, and the universal rule
    matched = filter_rules(rules, "sync_buckets/CVLKRAUpload/default/master.json")
    matched_ids = {r.id for r in matched}
    assert "no-hardcoded-secrets" in matched_ids, "*.json should match master.json"
    assert "timeout-budget" in matched_ids, "master.json pattern should match master.json"
    assert "test-cases-required" in matched_ids, "*.json should match master.json"
    assert "repo-wide-rule" in matched_ids, "universal rule matches everything"
    ok(f"master.json → {len(matched)} rules: {sorted(matched_ids)}")

    # 2b. APIModule.json matches *Module.json and *.json and universal
    matched2 = filter_rules(rules, "sync_buckets/CVLKRAUpload/default/CVLKRAModule.json")
    matched2_ids = {r.id for r in matched2}
    assert "timeout-budget" in matched2_ids, "*Module.json pattern should match CVLKRAModule.json"
    assert "no-hardcoded-secrets" in matched2_ids, "*.json should match CVLKRAModule.json"
    ok(f"CVLKRAModule.json → {len(matched2)} rules (incl. *Module.json match): {sorted(matched2_ids)}")

    # 2c. A Python file only matches the universal rule (no *.json patterns)
    matched3 = filter_rules(rules, "src/main.py")
    matched3_ids = {r.id for r in matched3}
    assert matched3_ids == {"repo-wide-rule"}, f"Python file should only match universal rule, got {matched3_ids}"
    ok(f"src/main.py → 1 rule (universal only): {sorted(matched3_ids)}")

    # 2d. Empty rules list → empty match
    matched4 = filter_rules([], "master.json")
    assert matched4 == [], f"Expected [] for empty rules, got {matched4}"
    ok("Empty rules list → []")

    # 2e. Basename matching (not just full path)
    matched5 = filter_rules(rules, "deep/nested/path/master.json")
    matched5_ids = {r.id for r in matched5}
    assert "timeout-budget" in matched5_ids, "Should match master.json pattern by basename"
    ok(f"deep/nested/path/master.json → matches master.json by basename")


# ─── Test 3: render_rules_for_prompt ─────────────────────────────────────────

def test_render_rules_for_prompt():
    section("Test 3 — render_rules_for_prompt")
    from src.rules.loader import parse_rules_yaml, filter_rules, render_rules_for_prompt

    rules = parse_rules_yaml(VALID_YAML)

    # 3a. Empty list → empty string
    rendered_empty = render_rules_for_prompt([])
    assert rendered_empty == "", f"Expected '' for no rules, got {rendered_empty!r}"
    ok("Empty rules → '' (no prompt injection)")

    # 3b. Single rule renders correctly
    single_rule = [rules[0]]  # no-hardcoded-secrets (critical)
    rendered = render_rules_for_prompt(single_rule)
    assert "<review_rules>" in rendered, "Should have opening XML tag"
    assert "</review_rules>" in rendered, "Should have closing XML tag"
    assert "no-hardcoded-secrets" in rendered, "Should contain rule ID"
    assert "[CRITICAL]" in rendered, "Should contain uppercased severity"
    assert "Never hardcode" in rendered, "Should contain rule description"
    ok("Single rule → XML-wrapped Markdown with ID, severity, description")

    # 3c. Multiple rules are numbered
    all_rules = parse_rules_yaml(VALID_YAML)
    rendered_all = render_rules_for_prompt(all_rules)
    assert "1. **no-hardcoded-secrets**" in rendered_all, "Should start with numbered rule"
    assert "2. **timeout-budget**" in rendered_all, "Should have second numbered rule"
    assert "[WARNING]" in rendered_all, "Should contain WARNING severity"
    assert "[INFO]" in rendered_all, "Should contain INFO severity"
    ok(f"Multiple rules → numbered list (found 1. and 2. with correct severities)")

    # 3d. Print a sample for visual inspection
    print("\n  === Sample render_rules_for_prompt output ===")
    sample_rules = filter_rules(all_rules, "sync_buckets/X/default/master.json")
    sample_output = render_rules_for_prompt(sample_rules)
    for line in sample_output.split("\n")[:15]:
        print(f"    {line}")
    print(f"    ... ({len(sample_output.split(chr(10)))} total lines)")


# ─── Test 4: detect_sync_bucket ──────────────────────────────────────────────

def test_detect_sync_bucket():
    section("Test 4 — detect_sync_bucket")
    from src.rules.context import detect_sync_bucket

    # 4a. Valid sync bucket path → returns directory
    result = detect_sync_bucket("sync_buckets/CVLKRAUpload/default/master.json")
    assert result == "sync_buckets/CVLKRAUpload/default", f"Expected bucket path, got {result!r}"
    ok(f"CVLKRAUpload/default/master.json → {result!r}")

    result2 = detect_sync_bucket("sync_buckets/AAConsentRequest/default/CVLKRAModule.json")
    assert result2 == "sync_buckets/AAConsentRequest/default", f"Got {result2!r}"
    ok(f"AAConsentRequest/default/CVLKRAModule.json → {result2!r}")

    # 4b. Versioned bucket paths (v5, v6) — not "default" — should NOT match
    result3 = detect_sync_bucket("sync_buckets/CVLKRAUpload/v5/master.json")
    assert result3 is None, f"Non-default version should not match, got {result3!r}"
    ok(f"CVLKRAUpload/v5/master.json → None (only 'default' matched)")

    # 4c. Non-sync files → None
    for path in ["src/main.py", "README.md", "testConfigs/test.json", "master.json"]:
        r = detect_sync_bucket(path)
        assert r is None, f"Expected None for {path!r}, got {r!r}"
    ok("Non-sync paths → None")

    # 4d. Paths with extra nesting (file inside a subfolder of default) → None
    result4 = detect_sync_bucket("sync_buckets/CVLKRAUpload/default/sub/file.json")
    assert result4 is None, f"Nested path should not match, got {result4!r}"
    ok("Extra nesting inside default → None (regex anchored to single file)")


# ─── Test 5: RulesAnalyzer (integration) ─────────────────────────────────────

async def test_rules_analyzer():
    section("Test 5 — RulesAnalyzer (enrichment)")
    from src.rules.analyzer import RulesAnalyzer
    from src.rules.loader import parse_rules_yaml

    analyzer = RulesAnalyzer()
    assert analyzer.name == "custom_rules"
    assert analyzer.is_blocking is False
    assert analyzer.is_enrichment is True
    ok("RulesAnalyzer metadata: name=custom_rules, not blocking, is enrichment")

    rules = parse_rules_yaml(VALID_YAML)

    # 5a. With rules for a master.json file
    metadata = {
        "filename": "sync_buckets/CVLKRAUpload/default/master.json",
        "parsed_rules": rules,
        # No vcs_client → sibling context will be skipped
    }
    comments = await analyzer.analyze("content placeholder", metadata)
    assert comments == [], "Enrichment analyzer should return empty comments"
    assert "rules_context" in metadata, "Should set rules_context"
    assert "sibling_context" in metadata, "Should set sibling_context"
    assert metadata["rules_context"] != "", "master.json should match some rules"
    assert metadata["sibling_context"] == "", "No vcs_client → empty sibling context"
    ok(f"master.json → rules_context length={len(metadata['rules_context'])} chars")
    ok(f"No vcs_client → sibling_context='' (correct fallback)")

    # 5b. With rules for a Python file (only universal rule matches)
    metadata2 = {
        "filename": "src/main.py",
        "parsed_rules": rules,
    }
    comments2 = await analyzer.analyze("content placeholder", metadata2)
    assert comments2 == []
    assert metadata2["rules_context"] != "", "Universal rule should match all files including .py"
    ok(f"src/main.py → rules_context has universal rule (length={len(metadata2['rules_context'])} chars)")

    # 5c. No rules → empty strings, zero comments
    metadata3 = {
        "filename": "sync_buckets/CVLKRAUpload/default/master.json",
        "parsed_rules": [],  # No rules loaded
    }
    comments3 = await analyzer.analyze("content placeholder", metadata3)
    assert comments3 == []
    assert metadata3["rules_context"] == "", "No rules → empty rules_context"
    assert metadata3["sibling_context"] == "", "No rules → empty sibling_context"
    ok("No parsed_rules → rules_context='', sibling_context='' (graceful)")

    # 5d. rules_context for a ClientConfig.json file (specific rule applies_to)
    clientconfig_yaml = """
rules:
  - id: clientconfig-deletion-review
    severity: warning
    applies_to: ["ClientConfig.json"]
    description: >
      If any configuration has been deleted from ClientConfig.json, flag it.
  - id: no-hardcoded-secrets
    severity: critical
    applies_to: ["*.json"]
    description: Never hardcode secrets.
"""
    cc_rules = parse_rules_yaml(clientconfig_yaml)
    metadata4 = {
        "filename": "sync_buckets/SomeAPI/default/ClientConfig.json",
        "parsed_rules": cc_rules,
    }
    await analyzer.analyze("", metadata4)
    assert "clientconfig-deletion-review" in metadata4["rules_context"]
    assert "no-hardcoded-secrets" in metadata4["rules_context"]
    ok("ClientConfig.json → both clientconfig-specific and universal *.json rules applied")


# ─── Prompt injection format test ─────────────────────────────────────────────

def test_prompt_injection():
    section("Test 6 — Prompt Template Integration")
    from src.review.prompts import REVIEW_USER_PROMPT_TEMPLATE
    from src.rules.loader import parse_rules_yaml, filter_rules, render_rules_for_prompt

    rules = parse_rules_yaml(VALID_YAML)
    applicable = filter_rules(rules, "sync_buckets/X/default/master.json")
    rules_block = render_rules_for_prompt(applicable)

    prompt = REVIEW_USER_PROMPT_TEMPLATE.format(
        title="Test PR",
        description="Testing rules injection",
        filename="sync_buckets/X/default/master.json",
        rules_context=rules_block,
        sibling_context="",
        rag_context="",
        code_changes='{"key": "value"}',
    )

    assert "<review_rules>" in prompt, "Prompt should contain rules XML block"
    assert "no-hardcoded-secrets" in prompt, "Prompt should contain rule ID"
    assert "## Code Changes" in prompt, "Prompt should still contain code changes"
    ok("rules_context correctly injected into REVIEW_USER_PROMPT_TEMPLATE")

    # Verify empty rules_context doesn't pollute the prompt
    prompt_no_rules = REVIEW_USER_PROMPT_TEMPLATE.format(
        title="Test PR",
        description="No rules",
        filename="src/main.py",
        rules_context="",
        sibling_context="",
        rag_context="",
        code_changes="print('hello')",
    )
    assert "<review_rules>" not in prompt_no_rules, "No rules → no XML block in prompt"
    ok("Empty rules_context → clean prompt (no XML artifacts)")


# ─── Main ─────────────────────────────────────────────────────────────────────

async def main():
    print("=" * 60)
    print("  Phase 5 — Custom Rules Engine Tests")
    print("=" * 60)

    test_parse_rules_yaml()
    test_filter_rules()
    test_render_rules_for_prompt()
    test_detect_sync_bucket()
    await test_rules_analyzer()
    test_prompt_injection()

    print("\n" + "=" * 60)
    print("  ALL TESTS PASSED ✓")
    print("=" * 60)
    print()
    print("Rules Engine pipeline verified:")
    print("  YAML config → parse_rules_yaml → Rule objects")
    print("  Rule objects → filter_rules (glob) → applicable rules")
    print("  Applicable rules → render_rules_for_prompt → XML Markdown")
    print("  Sync-bucket filenames → detect_sync_bucket → bucket path")
    print("  RulesAnalyzer → metadata[\"rules_context\"] + metadata[\"sibling_context\"]")
    print("  Metadata → REVIEW_USER_PROMPT_TEMPLATE → LLM prompt ✓")


if __name__ == "__main__":
    asyncio.run(main())
