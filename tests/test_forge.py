from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("forge_cli", ROOT / "scripts" / "forge.py")
forge = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(forge)


class Args:
    pass


def dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def init_workspace(tmp_path: Path) -> Path:
    source = tmp_path / "report.tex"
    source.write_text("\\documentclass{article}\\begin{document}x\\end{document}", encoding="utf-8")
    work = tmp_path / "run"
    args = Args()
    args.workspace = str(work)
    args.input = str(source)
    args.route = "full"
    assert forge.command_init(args) == 0
    return work


def verification(required="source_bound", reached=None, locator="R1") -> dict:
    return {
        "required_depth": required,
        "reached_depth": reached or required,
        "checked_at": "2026-11-14T10:00:00+08:00",
        "evidence_locator": locator,
    }


def citation(**overrides) -> dict:
    row = {
        "citation_id": "R1",
        "identity_status": "VERIFIED",
        "integrity_status": "NO_SIGNAL_FOUND",
        "integrity_checked_at": "2026-11-18T10:00:00+08:00",
        "integrity_source_url": "https://publisher.example/article/R1",
        "correction_effect": "NOT_APPLICABLE",
        "support_status": "SUPPORTS",
        "sentence_tier": "background",
        "access_level": "metadata_only",
        "locator": "",
    }
    row.update(overrides)
    return row


def g_workspace_with_citation(tmp_path: Path, row: dict) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    work = init_workspace(tmp_path)
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The cited work establishes the background.",
            "evidence_ids": ["R1"], "risk": "low", "status": "SUPPORTED",
            "verification": verification(),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True, "figures": [], "waiver_reason": "No figure is needed for this claim."
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [], "citations": [row],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")
    return work


def g_workspace_with_figure(tmp_path: Path, editable_artifact: dict) -> Path:
    work = init_workspace(tmp_path)
    output = work / "04-manuscript" / "fig-method.svg"
    output.write_text("<svg/>", encoding="utf-8")
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The workflow preserves traceability.",
            "evidence_ids": ["R1"], "risk": "low", "status": "SUPPORTED",
            "verification": verification(),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "figure_type": "schematic", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "editable_artifact": editable_artifact,
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig-method.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-11-19T10:00:00+08:00",
                "reviewed_width_mm": 85.0,
                "output_sha256": {"04-manuscript/fig-method.svg": forge.sha256(output)},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [], "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")
    return work


def complete_f(work: Path) -> None:
    dump(work / "01-forensics" / "asset-inventory.json", {
        "schema_version": "2.0",
        "complete": True,
        "assets": [
            {"id": "eq-1", "type": "equation", "source_locator": "report.tex:1"},
            {"id": "claim-1", "type": "conclusion", "source_locator": "report.tex:1"},
        ],
    })
    dump(work / "01-forensics" / "disposition-ledger.json", {
        "schema_version": "2.0",
        "complete": True,
        "entries": [
            {"asset_id": "eq-1", "action": "retain"},
            {"asset_id": "claim-1", "action": "adapt"},
        ],
    })


def test_init_creates_snapshot_but_does_not_fake_gate_pass(tmp_path):
    work = init_workspace(tmp_path)
    manifest = json.loads((work / "00-source" / "source-manifest.json").read_text(encoding="utf-8"))
    snap = work / manifest["files"][0]["snapshot_path"]
    assert snap.is_file()
    result = forge.evaluate(work, "F")
    assert not result["passed"]
    assert any("inventory" in item for item in result["errors"])


def test_f_gate_passes_complete_inventory_and_dispositions(tmp_path):
    work = init_workspace(tmp_path)
    complete_f(work)
    result = forge.evaluate(work, "F")
    assert result["passed"], result


def test_gate_command_advances_stale_pointer_in_order(tmp_path):
    work = init_workspace(tmp_path)
    complete_f(work)
    args = Args()
    args.workspace = str(work)
    args.phase = "F"
    assert forge.command_gate(args) == 0
    project = json.loads((work / "forge-project.json").read_text(encoding="utf-8"))
    assert project["stale_from"] == "O"
    args.phase = "R"
    assert forge.command_gate(args) == 2
    gate = json.loads((work / "audit" / "gate-r.json").read_text(encoding="utf-8"))
    assert any("phase O is stale" in item for item in gate["errors"])


def test_drop_requires_reason_and_author_approval(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "01-forensics" / "asset-inventory.json", {
        "complete": True,
        "assets": [{"id": "table-1", "type": "table", "source_locator": "report.tex:2"}],
    })
    dump(work / "01-forensics" / "disposition-ledger.json", {
        "complete": True,
        "entries": [{"asset_id": "table-1", "action": "drop"}],
    })
    result = forge.evaluate(work, "F")
    assert not result["passed"]
    assert any("author_approved" in item for item in result["errors"])


def test_o_gate_rejects_keyword_label_outside_archetypes(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "02-opportunity" / "research-positioning.json", {
        "complete": True,
        "problem": "P", "gap": "G", "approach": "A", "evidence": "E",
        "contribution": "C", "boundary": "B", "conversion_status": "eligible",
    })
    dump(work / "02-opportunity" / "model-profile.json", {
        "complete": True,
        "primary_archetype": "deep-learning-because-keywords",
        "secondary_archetypes": [], "assumptions": ["A1"], "risks": ["R1"],
    })
    result = forge.evaluate(work, "O")
    assert not result["passed"]
    assert any("primary_archetype" in item for item in result["errors"])


def test_high_risk_claim_needs_two_validation_routes(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "03-revalidation" / "validation-plan.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "risk": "high",
            "tests": [{"method": "baseline", "evidence_type": "comparison"}],
        }],
    })
    dump(work / "03-revalidation" / "validation-results.json", {
        "complete": True,
        "baseline_status": "compared", "baseline_reason": "",
        "runs": [{"run_id": "r1", "executed": True, "result_locator": "results/r1.csv"}],
        "unresolved_blockers": [],
    })
    dump(work / "03-revalidation" / "run-log.json", {"runs": [{"run_id": "r1"}]})
    result = forge.evaluate(work, "R")
    assert not result["passed"]
    assert any("at least 2" in item for item in result["errors"])


@pytest.mark.parametrize(("tests", "expected"), [
    ([{"method": "baseline", "evidence_type": "comparison"},
      {"evidence_type": "comparison", "method": "baseline"}], "duplicate validation route"),
    ([{"method": "baseline", "evidence_type": "comparison"},
      {"method": "sensitivity", "evidence_type": "robustness"}], None),
    ([{"method": "validation", "evidence_type": "comparison", "dataset": "A"},
      {"method": "validation", "evidence_type": "comparison", "dataset": "B"}], None),
    ([{"method": "baseline", "evidence_type": "comparison"},
      {"method": " ", "evidence_type": "robustness"}], "method/evidence_type"),
    ([{"method": "baseline", "evidence_type": "comparison"},
      {"method": ["sensitivity"], "evidence_type": "robustness"}], "method/evidence_type"),
    ([{"method": "baseline", "evidence_type": "comparison"}, None], "must be an object"),
    ({"method": "baseline", "evidence_type": "comparison"}, "tests must be an array"),
])
def test_r_gate_counts_only_distinct_declared_validation_routes(tmp_path, tests, expected):
    work = init_workspace(tmp_path)
    directory = work / "03-revalidation"
    dump(directory / "validation-plan.json", {"complete": True, "claims": [
        {"claim_id": "C1", "risk": "high", "tests": tests},
    ]})
    dump(directory / "run-log.json", {"runs": [{"run_id": "r1"}]})
    dump(directory / "validation-results.json", {
        "complete": True, "baseline_status": "compared", "unresolved_blockers": [],
        "runs": [{"run_id": "r1", "executed": True, "result_locator": "results/r1.csv"}],
    })
    result = forge.evaluate(work, "R")
    if expected is None:
        assert result["passed"], result["errors"]
    else:
        assert not result["passed"], result
        assert any(expected in item for item in result["errors"]), result["errors"]


@pytest.mark.parametrize(("old_member", "repeated_member", "key"), [
    (None, None, None),
    ('"complete": true', '"complete": false, "complete": true', "complete"),
    ('"evidence_type": "comparison"',
     '"evidence_type": "", "evidence_type": "comparison"', "evidence_type"),
    ('"method": "baseline"', '"method": "baseline", "method": "baseline"', "method"),
])
def test_gate_rejects_duplicate_json_members_without_rewriting_artifact(
        tmp_path, old_member, repeated_member, key):
    work = init_workspace(tmp_path)
    args = Args()
    args.workspace = str(work)
    complete_f(work)
    args.phase = "F"
    assert forge.command_gate(args) == 0
    dump(work / "02-opportunity/research-positioning.json", {
        "complete": True, "conversion_status": "eligible",
        "problem": "P", "gap": "G", "approach": "A", "evidence": "E",
        "contribution": "C", "boundary": "B",
    })
    dump(work / "02-opportunity/model-profile.json", {
        "complete": True, "primary_archetype": "optimization",
        "assumptions": ["A1"], "risks": ["R1"],
    })
    args.phase = "O"
    assert forge.command_gate(args) == 0
    directory = work / "03-revalidation"
    plan = json.dumps({"complete": True, "claims": [{"claim_id": "C1", "risk": "high", "tests": [
        {"method": "baseline", "evidence_type": "comparison"},
        {"method": "sensitivity", "evidence_type": "robustness"},
    ]}]})
    if old_member is not None:
        plan = plan.replace(old_member, repeated_member, 1)
    plan_file = directory / "validation-plan.json"
    plan_file.write_text(plan, encoding="utf-8")
    dump(directory / "run-log.json", {"runs": [{"run_id": "r1"}]})
    dump(directory / "validation-results.json", {
        "complete": True, "baseline_status": "compared", "unresolved_blockers": [],
        "runs": [{"run_id": "r1", "executed": True, "result_locator": "results/r1.csv"}],
    })
    before = plan_file.read_bytes()
    args.phase = "R"
    assert forge.command_gate(args) == (2 if key else 0)
    result = json.loads((work / "audit/gate-r.json").read_text(encoding="utf-8"))
    assert result["passed"] == (key is None)
    if key:
        assert any("03-revalidation/validation-plan.json" in item
                   and f"duplicate JSON member {key!r}" in item for item in result["errors"])
    assert plan_file.read_bytes() == before


@pytest.mark.parametrize(("case", "expected"), [
    ("valid", None),
    ("missing_log", "missing: 03-revalidation/run-log.json"),
    ("unlogged", "not recorded in run-log.json"),
    ("duplicate_log", "run-log.json: duplicate run_id"),
    ("duplicate_result", "validation-results.json: duplicate run_id"),
    ("invalid_log_row", "run-log.json: run 1 must be an object"),
    ("invalid_result_id", "validation-results.json: run 1 needs a nonempty string run_id"),
    ("invalid_result_row", "validation-results.json: run 1 must be an object"),
    ("invalid_results", "validation-results.json: runs must be an array"),
    ("invalid_log", "run-log.json: runs must be an array"),
    ("blank_locator", "needs executed=true and a nonempty result_locator"),
])
def test_r_gate_requires_unambiguous_run_records(tmp_path, case, expected):
    work = init_workspace(tmp_path)
    directory = work / "03-revalidation"
    dump(directory / "validation-plan.json", {
        "complete": True,
        "claims": [{"claim_id": "C1", "risk": "low", "tests": [
            {"method": "baseline", "evidence_type": "comparison"},
        ]}],
    })
    log = {"runs": [{"run_id": "r1", "status": "completed"},
                    {"run_id": "failed-attempt", "status": "failed"}]}
    results = {"complete": True, "baseline_status": "compared",
               "unresolved_blockers": [], "runs": [
                   {"run_id": "r1", "executed": True, "result_locator": "results/r1.csv"},
               ]}
    if case == "missing_log":
        (directory / "run-log.json").unlink()
    else:
        if case == "unlogged":
            log["runs"] = [{"run_id": "another-run"}]
        elif case == "duplicate_log":
            log["runs"].append({"run_id": "r1"})
        elif case == "invalid_log_row":
            log["runs"][0] = None
        elif case == "invalid_log":
            log["runs"] = {"r1": {"run_id": "r1"}}
        dump(directory / "run-log.json", log)
    if case == "duplicate_result":
        results["runs"].append(dict(results["runs"][0]))
    elif case == "invalid_result_id":
        results["runs"][0]["run_id"] = 1
    elif case == "invalid_result_row":
        results["runs"][0] = None
    elif case == "invalid_results":
        results["runs"] = {"r1": results["runs"][0]}
    elif case == "blank_locator":
        results["runs"][0]["result_locator"] = " "
    dump(directory / "validation-results.json", results)

    result = forge.evaluate(work, "R")
    if expected is None:
        assert result["passed"], result["errors"]
    else:
        assert not result["passed"], case
        assert any(expected in error for error in result["errors"]), result["errors"]


def test_impact_propagates_downstream_without_deleting_artifacts(tmp_path):
    work = init_workspace(tmp_path)
    sentinel = work / "04-manuscript" / "manuscript.md"
    sentinel.write_text("keep me", encoding="utf-8")
    args = Args()
    args.workspace = str(work)
    args.changed = ["03-revalidation/validation-results.json"]
    assert forge.command_impact(args) == 0
    report = json.loads((work / "audit" / "impact-report.json").read_text(encoding="utf-8"))
    assert report["earliest_affected_phase"] == "R"
    assert report["affected_phases"] == ["R", "G", "E"]
    assert sentinel.read_text(encoding="utf-8") == "keep me"


def test_e_gate_rejects_acceptance_probability(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-09-22T00:00:00Z",
        }],
    })
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "verdict": forge.READY,
        "acceptance_probability": 0.91,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })
    result = forge.evaluate(work, "E")
    assert not result["passed"]
    assert any("acceptance_probability" in item for item in result["errors"])


def test_e_gate_rejects_untracked_reviewer_inputs(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-11-22T00:00:00Z",
        }],
    })
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "verdict": forge.READY,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })

    result = forge.evaluate(work, "E")

    assert not result["passed"]
    assert any("review coverage" in item for item in result["errors"])


def test_e_gate_requires_every_review_input_to_be_reviewed(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-11-22T00:00:00Z",
        }],
    })
    coverage = [
        {"input_id": input_id, "status": "REVIEWED", "evidence_locator": "audit/" + input_id}
        for input_id in forge.REQUIRED_REVIEW_INPUTS
    ]
    coverage[-1] = {
        "input_id": forge.REQUIRED_REVIEW_INPUTS[-1],
        "status": "PARTIAL",
        "evidence_locator": "audit/partial",
        "reason": "reproducibility record was incomplete",
    }
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "review_coverage": coverage,
        "verdict": forge.READY,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })

    result = forge.evaluate(work, "E")

    assert not result["passed"]
    assert any("PARTIAL" in item for item in result["errors"])


def test_e_gate_accepts_complete_review_coverage(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-11-22T00:00:00Z",
        }],
    })
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "review_coverage": [{
            "input_id": input_id,
            "status": "REVIEWED",
            "evidence_locator": "audit/" + input_id,
        } for input_id in forge.REQUIRED_REVIEW_INPUTS],
        "comments": [
            {"id": "R1.1", "severity": "major", "location": "Methods, paragraph 3",
             "objection": "The baseline window is not justified."},
            {"id": "R2.1", "severity": "minor", "location": "Discussion, paragraph 2",
             "objection": "The alternative explanation needs an explicit comparison."},
            {"id": "R3.1", "severity": "minor", "location": "Results, Figure 2",
             "objection": "The uncertainty definition should be repeated in the caption."},
        ],
        "responses": [
            {"comment_id": "R1.1", "disposition": "REVISED",
             "response": "We now justify the window against the preregistered sensitivity run.",
             "change_locator": "Methods, paragraph 3"},
            {"comment_id": "R2.1", "disposition": "EVIDENCE_BASED_REBUTTAL",
             "response": "The proposed explanation is inconsistent with the registered ablation.",
             "evidence_locator": "03-revalidation/validation-results.json#run-A4"},
            {"comment_id": "R3.1", "disposition": "AUTHOR_ACCEPTED_LIMITATION",
             "response": "We retain this wording and state the interpretation boundary explicitly.",
             "reason": "The caption follows the target journal's fixed figure-word budget.",
             "author_approved": True},
        ],
        "verdict": forge.READY,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })

    result = forge.evaluate(work, "E")

    assert result["passed"]


def test_e_gate_rejects_unanswered_reviewer_comment(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-11-23T00:00:00Z",
        }],
    })
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "review_coverage": [{
            "input_id": input_id,
            "status": "REVIEWED",
            "evidence_locator": "audit/" + input_id,
        } for input_id in forge.REQUIRED_REVIEW_INPUTS],
        "comments": [{
            "id": "R1.1", "severity": "major", "location": "Methods, paragraph 3",
            "objection": "The baseline window is not justified.",
        }],
        "responses": [],
        "verdict": forge.READY,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })

    result = forge.evaluate(work, "E")

    assert not result["passed"]
    assert any("response coverage" in item and "R1.1" in item
               for item in result["errors"])


def test_e_gate_rejects_duplicate_and_extra_response_ids(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "05-editorial" / "journal-evidence.json", {
        "complete": True,
        "selected_journal": "Journal A",
        "candidates": [{
            "name": "Journal A", "official_scope_url": "https://example.org/scope",
            "retrieved_at": "2026-11-23T00:00:00Z",
        }],
    })
    dump(work / "05-editorial" / "reviewer-panel.json", {
        "complete": True,
        "reviewers": [
            {"role": "editor"}, {"role": "domain"}, {"role": "methods"},
        ],
        "review_coverage": [{
            "input_id": input_id,
            "status": "REVIEWED",
            "evidence_locator": "audit/" + input_id,
        } for input_id in forge.REQUIRED_REVIEW_INPUTS],
        "comments": [{
            "id": "R1.1", "severity": "major", "location": "Methods, paragraph 3",
            "objection": "The baseline window is not justified.",
        }],
        "responses": [
            {"comment_id": "R1.1", "disposition": "REVISED",
             "response": "We now justify the window.",
             "change_locator": "Methods, paragraph 3"},
            {"comment_id": "R1.1", "disposition": "REVISED",
             "response": "A duplicate response must not be silently accepted.",
             "change_locator": "Methods, paragraph 3"},
            {"comment_id": "R9.9", "disposition": "REVISED",
             "response": "This response has no matching comment.",
             "change_locator": "Methods, paragraph 9"},
        ],
        "verdict": forge.READY,
    })
    dump(work / "05-editorial" / "submission-preflight.json", {
        "complete": True, "status": forge.READY, "blockers": [],
    })

    errors = forge.evaluate(work, "E")["errors"]

    assert any("duplicate comment_id 'R1.1'" in item for item in errors)
    assert any("unknown comment_id 'R9.9'" in item for item in errors)


def test_g_gate_enforces_access_depth_for_quantitative_citation(tmp_path):
    work = init_workspace(tmp_path)
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The metric increased by 18%.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
            "verification": verification(),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True, "figures": [], "waiver_reason": "The single claim is reported in a table."
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation(
            sentence_tier="quantitative", access_level="abstract_only", locator=""
        )],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")
    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("too shallow" in item for item in result["errors"])
    assert any("locator" in item for item in result["errors"])


def test_g_gate_requires_publication_integrity_as_a_separate_axis(tmp_path):
    row = citation()
    for field in (
        "integrity_status", "integrity_checked_at", "integrity_source_url", "correction_effect"
    ):
        row.pop(field)
    result = forge.evaluate(g_workspace_with_citation(tmp_path, row), "G")
    assert not result["passed"]
    assert any("integrity_status" in item for item in result["errors"])


def test_g_gate_blocks_fatal_or_unresolved_integrity_signals(tmp_path):
    for status in (
        "RETRACTED", "WITHDRAWN", "REMOVED", "EXPRESSION_OF_CONCERN", "NOT_CHECKED"
    ):
        row = citation(integrity_status=status)
        if status == "NOT_CHECKED":
            row.update(integrity_checked_at="", integrity_source_url="")
        result = forge.evaluate(g_workspace_with_citation(tmp_path / status.lower(), row), "G")
        assert not result["passed"], status
        assert any(status in item for item in result["errors"]), result


def test_g_gate_requires_correction_effect_and_locator(tmp_path):
    for effect in ("UNKNOWN", "AFFECTS_CITED_CONTENT"):
        result = forge.evaluate(g_workspace_with_citation(
            tmp_path / effect.lower(),
            citation(
                integrity_status="CORRECTED",
                correction_effect=effect,
                correction_locator="https://publisher.example/correction/R1",
            ),
        ), "G")
        assert not result["passed"], effect
        assert any(effect in item for item in result["errors"]), result

    result = forge.evaluate(g_workspace_with_citation(
        tmp_path / "missing-locator",
        citation(integrity_status="CORRECTED", correction_effect="UNAFFECTED"),
    ), "G")
    assert not result["passed"]
    assert any("correction_locator" in item for item in result["errors"])


def test_g_gate_accepts_checked_record_and_unaffected_correction(tmp_path):
    clean = forge.evaluate(g_workspace_with_citation(
        tmp_path / "no-signal", citation()
    ), "G")
    assert clean["passed"], clean

    corrected = forge.evaluate(g_workspace_with_citation(
        tmp_path / "corrected",
        citation(
            integrity_status="CORRECTED",
            correction_effect="UNAFFECTED",
            correction_locator="https://publisher.example/correction/R1",
        ),
    ), "G")
    assert corrected["passed"], corrected


def test_g_gate_rejects_untraceable_integrity_check(tmp_path):
    row = citation(
        integrity_checked_at="2026-11-18T10:00:00",
        integrity_source_url="http://publisher.example/article/R1",
    )
    result = forge.evaluate(g_workspace_with_citation(tmp_path, row), "G")
    assert not result["passed"]
    assert any("timezone-aware" in item for item in result["errors"])
    assert any("HTTPS" in item for item in result["errors"])


def test_g_gate_rejects_visual_review_after_reviewed_output_changes(tmp_path):
    work = init_workspace(tmp_path)
    figure = work / "04-manuscript" / "fig1.svg"
    figure.write_text("reviewed version", encoding="utf-8")
    reviewed_hash = forge.sha256(figure)
    figure.write_text("changed after review", encoding="utf-8")

    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The validated model reproduces the reference case.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
            "verification": verification("execution_bound", locator="03-revalidation/run-log.json#R1"),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig1.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-10-18T12:00:00Z",
                "reviewed_width_mm": 85.0,
                "output_sha256": {"04-manuscript/fig1.svg": reviewed_hash},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("changed after visual review" in item for item in result["errors"])


def test_g_gate_accepts_visual_review_bound_to_current_outputs(tmp_path):
    work = init_workspace(tmp_path)
    figure = work / "04-manuscript" / "fig1.svg"
    figure.write_text("reviewed version", encoding="utf-8")
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The validated model reproduces the reference case.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
            "verification": verification("execution_bound", locator="03-revalidation/run-log.json#R1"),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig1.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-10-18T12:00:00Z",
                "reviewed_width_mm": 85.0,
                "output_sha256": {"04-manuscript/fig1.svg": forge.sha256(figure)},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")

    result = forge.evaluate(work, "G")
    assert result["passed"], result


def reviewed_figure_sources(tmp_path):
    work = g_workspace_with_figure(tmp_path, {
        "source": "04-manuscript/fig-method.svg", "format": "svg",
        "objects": [{"object_id": "input", "kind": "node"}],
    })
    manifest = work / "04-manuscript" / "figure-manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    rel = data["figures"][0]["source_data"][0]
    source = work / rel
    dump(source, {"synthetic_result": 1})
    data["figures"][0]["visual_review"]["source_data_sha256"] = {
        rel: forge.sha256(source),
    }
    dump(manifest, data)
    return work, manifest, data, rel


def test_g_gate_rejects_visual_review_after_source_data_changes(tmp_path):
    work, _, data, rel = reviewed_figure_sources(tmp_path)
    result = forge.evaluate(work, "G")
    assert result["passed"], result
    dump(work / rel, {"synthetic_result": 2})

    result = forge.evaluate(work, "G")
    assert not result["passed"], result
    assert any("source_data" in error and "changed after visual review" in error
               for error in result["errors"])
    output = data["figures"][0]["outputs"][0]
    assert forge.sha256(work / output) == data["figures"][0]["visual_review"]["output_sha256"][output]


def test_g_gate_rejects_incomplete_or_invalid_source_data_bindings(tmp_path):
    work, manifest, data, rel = reviewed_figure_sources(tmp_path)
    review = data["figures"][0]["visual_review"]
    recorded = review["source_data_sha256"]
    for bad in (None, {}, {**recorded, "undeclared.json": "a" * 64}, {rel: "not-a-digest"}):
        review["source_data_sha256"] = bad
        dump(manifest, data)
        result = forge.evaluate(work, "G")
        assert not result["passed"], result
        assert any("source_data" in error for error in result["errors"])


def test_g_gate_rejects_missing_reviewed_source_data(tmp_path):
    work, _, _, rel = reviewed_figure_sources(tmp_path)
    (work / rel).unlink()
    result = forge.evaluate(work, "G")
    assert not result["passed"], result
    assert any("source_data" in error and "missing" in error for error in result["errors"])


def test_g_gate_warns_for_legacy_unbound_source_data(tmp_path):
    work, manifest, data, _ = reviewed_figure_sources(tmp_path)
    del data["figures"][0]["visual_review"]["source_data_sha256"]
    dump(manifest, data)
    result = forge.evaluate(work, "G")
    assert result["passed"], result
    assert any("source_data_sha256" in warning for warning in result["warnings"])


@pytest.mark.parametrize("links,expected", [
    (["C-missing"], "unknown claim_id"),
    (["C1", "C-missing"], "unknown claim_id"),
    ("C1", "claim_ids"),
    (["C1", None], "claim_ids"),
])
def test_g_gate_rejects_invalid_figure_claim_links(tmp_path, links, expected):
    work, manifest, data, _ = reviewed_figure_sources(tmp_path)
    assert forge.evaluate(work, "G")["passed"]
    data["figures"][0]["claim_ids"] = links
    dump(manifest, data)
    result = forge.evaluate(work, "G")
    assert not result["passed"], result
    assert any("F1" in error and expected in error for error in result["errors"])


@pytest.mark.parametrize("kind,id_field,expected", [
    ("claims", "claim_id", "duplicate claim_id"),
    ("figures", "figure_id", "duplicate figure_id"),
])
def test_g_gate_rejects_ambiguous_claim_and_figure_ids(tmp_path, kind, id_field, expected):
    work, manifest, data, _ = reviewed_figure_sources(tmp_path)
    assert forge.evaluate(work, "G")["passed"]
    path = work / "04-manuscript" / "claim-map.json" if kind == "claims" else manifest
    payload = json.loads(path.read_text(encoding="utf-8"))
    duplicate = dict(payload[kind][0])
    payload[kind].append(duplicate)
    dump(path, payload)
    result = forge.evaluate(work, "G")
    assert not result["passed"], result
    assert any(expected in error and duplicate[id_field] in error for error in result["errors"])


@pytest.mark.parametrize("kind", ["claims", "figures"])
def test_g_gate_reports_malformed_claim_or_figure_row(tmp_path, kind):
    work, manifest, _, _ = reviewed_figure_sources(tmp_path)
    path = work / "04-manuscript" / "claim-map.json" if kind == "claims" else manifest
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload[kind].append(None)
    dump(path, payload)
    result = forge.evaluate(work, "G")
    assert not result["passed"], result
    assert any(kind in error and "object" in error for error in result["errors"])


def test_g_gate_accepts_one_figure_linked_to_multiple_current_claims(tmp_path):
    work, manifest, data, _ = reviewed_figure_sources(tmp_path)
    claim_path = work / "04-manuscript" / "claim-map.json"
    claims = json.loads(claim_path.read_text(encoding="utf-8"))
    claims["claims"].append({**claims["claims"][0], "claim_id": "C2",
                              "text": "A second supported claim."})
    dump(claim_path, claims)
    data["figures"][0]["claim_ids"] = ["C1", "C2"]
    dump(manifest, data)
    assert forge.evaluate(work, "G")["passed"]


def test_g_gate_accepts_editable_schematic_with_stable_object_ids(tmp_path):
    work = g_workspace_with_figure(tmp_path, {
        "source": "04-manuscript/fig-method.svg", "format": "svg",
        "objects": [
            {"object_id": "input", "kind": "node"},
            {"object_id": "model", "kind": "node"},
            {"object_id": "input-to-model", "kind": "connector",
             "source_id": "input", "target_id": "model"},
        ],
        "content_ledger": {
            "source_object_ids": ["input", "preprocess", "model", "input-to-model"],
            "entries": [
                {"source_id": "input", "action": "retained", "target_id": "input"},
                {"source_id": "preprocess", "action": "merged", "target_id": "input",
                 "reason": "The two acquisition boxes carry one source role."},
                {"source_id": "model", "action": "retained", "target_id": "model"},
                {"source_id": "input-to-model", "action": "retained",
                 "target_id": "input-to-model"},
            ],
        },
    })

    result = forge.evaluate(work, "G")
    assert result["passed"], result


def test_g_gate_rejects_duplicate_or_dangling_semantic_objects(tmp_path):
    work = g_workspace_with_figure(tmp_path, {
        "source": "04-manuscript/fig-method.svg", "format": "svg",
        "objects": [
            {"object_id": "input", "kind": "node"},
            {"object_id": "input", "kind": "node"},
            {"object_id": "edge", "kind": "connector",
             "source_id": "input", "target_id": "missing"},
        ],
    })

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("duplicate semantic object IDs" in item for item in result["errors"])
    assert any("unknown target_id" in item for item in result["errors"])


def test_g_gate_rejects_silent_or_unapproved_figure_omissions(tmp_path):
    work = g_workspace_with_figure(tmp_path, {
        "source": "04-manuscript/fig-method.svg", "format": "svg",
        "objects": [
            {"object_id": "input", "kind": "node"},
            {"object_id": "model", "kind": "node"},
        ],
        "content_ledger": {
            "source_object_ids": ["input", "evidence-panel", "unaccounted"],
            "entries": [
                {"source_id": "input", "action": "retained", "target_id": "input"},
                {"source_id": "evidence-panel", "action": "omitted",
                 "evidence_bearing": True, "reason": "Does not fit the overview."},
            ],
        },
    })

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("author_approved=true" in item for item in result["errors"])
    assert any("unaccounted" in item for item in result["errors"])


def test_g_gate_keeps_legacy_editable_figure_compatible_with_warning(tmp_path):
    work = g_workspace_with_figure(tmp_path, {
        "source": "04-manuscript/fig-method.svg", "format": "svg",
        "objects": [{"object_id": "input", "kind": "node"}],
    })

    result = forge.evaluate(work, "G")
    assert result["passed"], result
    assert any("content_ledger" in item for item in result["warnings"])


def test_g_gate_rejects_supported_claim_without_verification_depth(tmp_path):
    work = init_workspace(tmp_path)
    figure = work / "04-manuscript" / "fig1.svg"
    figure.write_text("reviewed version", encoding="utf-8")
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The validated model reproduces the reference case.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig1.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-11-14T10:00:00+08:00",
                "reviewed_width_mm": 85.0,
                "output_sha256": {"04-manuscript/fig1.svg": forge.sha256(figure)},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("verification" in item and "required_depth" in item
               for item in result["errors"])


def test_g_gate_rejects_shallow_or_under_reached_verification(tmp_path):
    work = init_workspace(tmp_path)
    figure = work / "04-manuscript" / "fig1.svg"
    figure.write_text("reviewed version", encoding="utf-8")
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The validated model reproduces the reference case.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
            "verification": verification(
                "execution_bound", reached="source_bound", locator="03-revalidation/run-log.json#R1"
            ),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig1.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-11-14T10:00:00+08:00",
                "reviewed_width_mm": 85.0,
                "output_sha256": {"04-manuscript/fig1.svg": forge.sha256(figure)},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("below required_depth" in item for item in result["errors"])

    claim_map = json.loads((work / "04-manuscript" / "claim-map.json").read_text(encoding="utf-8"))
    claim_map["claims"][0]["verification"] = verification(
        "text_bound", reached="text_bound", locator="04-manuscript/manuscript.md#results"
    )
    dump(work / "04-manuscript" / "claim-map.json", claim_map)

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("Gate G minimum 'source_bound'" in item for item in result["errors"])


def test_g_gate_rejects_visual_review_at_wrong_final_width(tmp_path):
    work = init_workspace(tmp_path)
    figure = work / "04-manuscript" / "fig1.svg"
    figure.write_text("reviewed version", encoding="utf-8")
    dump(work / "04-manuscript" / "claim-map.json", {
        "complete": True,
        "claims": [{
            "claim_id": "C1", "text": "The validated model reproduces the reference case.",
            "evidence_ids": ["R1"], "risk": "high", "status": "SUPPORTED",
            "verification": verification("execution_bound", locator="03-revalidation/run-log.json#R1"),
        }],
    })
    dump(work / "04-manuscript" / "figure-manifest.json", {
        "complete": True,
        "figures": [{
            "figure_id": "F1", "claim_ids": ["C1"],
            "source_data": ["03-revalidation/validation-results.json"],
            "target_width_mm": 85.0,
            "outputs": ["04-manuscript/fig1.svg"],
            "visual_review": {
                "reviewer": "author", "reviewed_at": "2026-10-22T12:00:00Z",
                "reviewed_width_mm": 178.0,
                "output_sha256": {"04-manuscript/fig1.svg": forge.sha256(figure)},
            },
        }],
    })
    dump(work / "04-manuscript" / "citation-audit.json", {
        "complete": True, "blockers": [],
        "citations": [citation()],
    })
    (work / "04-manuscript" / "manuscript.md").write_text("draft", encoding="utf-8")

    result = forge.evaluate(work, "G")
    assert not result["passed"]
    assert any("reviewed_width_mm" in item and "target_width_mm" in item
               for item in result["errors"])
