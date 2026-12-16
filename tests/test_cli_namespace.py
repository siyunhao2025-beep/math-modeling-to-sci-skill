from __future__ import annotations

import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def test_canonical_flat_modules_win_import_resolution():
    sys.path.insert(0, str(SCRIPTS))
    try:
        for name in ("ingest", "journals", "render", "validate"):
            sys.modules.pop(name, None)
            module = importlib.import_module(name)
            assert Path(module.__file__).resolve() == (SCRIPTS / f"{name}.py").resolve()
    finally:
        try:
            sys.path.remove(str(SCRIPTS))
        except ValueError:
            pass


def test_compatibility_cli_directories_are_not_packages():
    for name in ("ingest", "journals", "render", "validate"):
        shim = SCRIPTS / name
        assert shim.is_dir()
        assert not (shim / "__init__.py").exists(), f"{shim} must remain package-less"
        assert (SCRIPTS / f"{name}.py").is_file()


def test_shims_delegate_instead_of_becoming_parallel_implementations():
    samples = [
        SCRIPTS / "ingest" / "parse_latex.py",
        SCRIPTS / "journals" / "match_journals.py",
        SCRIPTS / "validate" / "check_citations.py",
    ]
    for path in samples:
        body = path.read_text(encoding="utf-8")
        assert "_compat" in body or "_validation_cli" in body or "load_flat_module" in body


@pytest.mark.parametrize("standalone", [False, True], ids=["s6", "standalone"])
@pytest.mark.parametrize("duplicate", [False, True], ids=["unique", "duplicate"])
def test_s6_reports_duplicate_bib_keys_without_rewriting(tmp_path, standalone, duplicate):
    manuscript = tmp_path / "02-rewrite" / "manuscript.rewritten.json"
    manuscript.parent.mkdir()
    manuscript.write_text(json.dumps({
        "schema_version": "1.0",
        "provenance": {"source_file": "fixture.tex", "source_format": "latex",
                       "parsed_at": "2026-01-01T00:00:00Z", "parser": "fixture"},
        "meta": {"title": "Synthetic citation contract", "language": "en"},
        "sections": [{"id": "sec-results", "level": 1, "heading": "Results",
                      "semantic_role": "results", "blocks": [{"type": "paragraph",
                      "text": "Two occurrences of one citation are allowed.",
                      "citations": ["case2026source", "case2026source"]}]}],
    }), encoding="utf-8")
    build = tmp_path / "05-template" / "build"
    build.mkdir(parents=True)
    bib = build / "references.bib"
    content = b"@article{case2026source, title={Synthetic record one}}\n"
    if duplicate:
        content += b"@article{case2026source, title={Synthetic record two}}\n"
    bib.write_bytes(content)
    if standalone:
        out = build / "citations.json"
        args = [SCRIPTS / "validate" / "check_citations.py", "--build", build, "--out", out]
    else:
        out = tmp_path / "06-validate" / "validation-final.json"
        args = [SCRIPTS / "validate.py", manuscript, tmp_path, bib]
    result = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)
    assert bib.read_bytes() == content
    assert out.exists(), (result.stdout, result.stderr)
    data = json.loads(out.read_text(encoding="utf-8"))
    if standalone:
        checker = data
        assert result.returncode == (2 if duplicate else 0), data
    else:
        checker = next(c for c in data["checkers"] if c["name"] == "check_citations")
        assert data["verdict"] == ("FAIL_RETRY" if duplicate else "PASS"), data
    assert checker["status"] == ("fail" if duplicate else "pass")
    assert [(f["code"], f["location"], f["actual"]) for f in checker["findings"]] == (
        [("CITE-DUPLICATE-KEY", "case2026source", "2")] if duplicate else []
    )
