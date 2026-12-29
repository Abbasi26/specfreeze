import json
import os
from pathlib import Path

import pytest

from specfreeze.cli import main


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def _run(tmp_path):
    run = tmp_path / "run"
    run.mkdir(parents=True)
    _write_json(run / "run.json", {"tool": "specfreeze", "version": "test"})
    return run


def test_show_summarizes_answers_contract_and_applied_repair(tmp_path, capsys):
    run = _run(tmp_path)
    _write_json(run / "contract.json", {"module": "sample", "digest": "abc123"})
    _write_json(
        run / "answers.json",
        {
            "threshold": 0.7,
            "question_count": 4,
            "answers": [
                {"key": "certain", "answer": "yes", "confidence": 0.7},
                {"key": "low", "answer": "no", "confidence": 0.69},
                {"key": "missing", "answer": None, "confidence": 0.99},
                {"key": "lowest", "answer": "yes", "confidence": 0.1},
            ],
        },
    )
    _write_json(
        run / "fix.json",
        {
            "initial": {"passed": 1, "failed": 2, "errors": 0},
            "final": {"passed": 3, "failed": 0, "errors": 0},
            "green": True,
            "accepted": [{"function": "parse"}],
            "rejected": [{"function": "parse"}, {"function": "load"}],
            "applied": True,
        },
    )
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in run.rglob("*") if path.is_file()}

    assert main(["show", str(run)]) == 0
    output = capsys.readouterr().out
    assert f"Run: {run.resolve()}" in output
    assert "Module: sample" in output
    assert "Contract digest: abc123" in output
    assert "Questions: 4" in output
    assert "Low-confidence answers: 3 (threshold 0.7)" in output
    assert "- missing: unanswered" in output
    assert "Repair: green, applied" in output
    assert "Initial tests: 1 passed, 2 failed, 0 errors" in output
    assert "Final tests: 3 passed, 0 failed, 0 errors" in output
    assert "Accepted: 1; rejected: 2" in output
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in run.rglob("*") if path.is_file()} == before


def test_show_uses_fallbacks_and_marks_missing_artifacts(tmp_path, capsys):
    run = _run(tmp_path)
    _write_json(
        run / "report.json",
        {"module": "reported", "digest": "from-report", "questions": 2, "fix": None},
    )

    assert main(["show", str(run)]) == 0
    output = capsys.readouterr().out
    assert "Module: reported" in output
    assert "Contract digest: from-report" in output
    assert "Questions: 2" in output
    assert "Low-confidence answers: not available" in output
    assert "Repair: not run" in output

    partial = _run(tmp_path / "partial")
    _write_json(partial / "decomposition.json", {"module": "draft"})
    assert main(["show", str(partial)]) == 0
    output = capsys.readouterr().out
    assert "Module: draft" in output
    assert "Contract digest: not available" in output
    assert "Questions: not available" in output
    assert "Repair: not available" in output


def test_show_limits_low_confidence_list(tmp_path, capsys):
    run = _run(tmp_path)
    _write_json(
        run / "answers.json",
        {
            "threshold": 0.6,
            "question_count": 7,
            "answers": [
                {"key": f"q{index}", "answer": "yes", "confidence": 0.1}
                for index in range(7)
            ],
        },
    )

    assert main(["show", str(run)]) == 0
    output = capsys.readouterr().out
    assert output.count("  - q") == 5
    assert "... and 2 more" in output

    assert main(["show", str(run), "--all-answers"]) == 0
    expanded = capsys.readouterr().out
    assert expanded.count("  - q") == 7
    assert "  - q6: confidence 0.1" in expanded
    assert "... and" not in expanded


@pytest.mark.parametrize("kind", ["missing", "file", "foreign", "bad-json", "bad-artifact", "bad-field"])
def test_show_rejects_invalid_runs_without_creating_or_changing_them(tmp_path, capsys, kind):
    target = tmp_path / kind
    if kind == "file":
        target.write_text("keep", encoding="utf-8")
    elif kind == "foreign":
        target.mkdir()
    elif kind == "bad-json":
        target.mkdir()
        (target / "run.json").write_text("{", encoding="utf-8")
    elif kind == "bad-artifact":
        target = _run(tmp_path / kind)
        (target / "report.json").write_text("{", encoding="utf-8")
    elif kind == "bad-field":
        target = _run(tmp_path / kind)
        _write_json(target / "answers.json", {"threshold": "high", "answers": []})

    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert main(["show", str(target)]) == 2
    assert "specfreeze:" in capsys.readouterr().err
    after = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before
    if kind == "missing":
        assert not target.exists()


@pytest.mark.parametrize(
    ("name", "raw", "field"),
    [
        ("run.json", '{"tool":"other","tool":"specfreeze"}', "tool"),
        ("report.json", '{"module":"first","module":"last"}', "module"),
        (
            "answers.json",
            '{"answers":[{"key":"q1","confidence":0.1,"confidence":1,"answer":"yes"}]}',
            "confidence",
        ),
    ],
)
def test_show_rejects_duplicate_artifact_fields(tmp_path, capsys, name, raw, field):
    run = _run(tmp_path)
    path = run / name
    path.write_text(raw, encoding="utf-8")

    assert main(["show", str(run)]) == 2

    output = capsys.readouterr()
    assert output.out == ""
    assert name in output.err
    assert f"duplicate JSON field {field!r}" in output.err
    assert path.read_text(encoding="utf-8") == raw


@pytest.mark.parametrize("name", ["run.json", "report.json"])
@pytest.mark.parametrize("kind", ["directory", "pipe"])
def test_show_rejects_nonregular_artifact_before_reading(tmp_path, capsys, monkeypatch, name, kind):
    run = _run(tmp_path)
    path = run / name
    path.unlink(missing_ok=True)
    if kind == "directory":
        path.mkdir()
    elif hasattr(os, "mkfifo"):
        os.mkfifo(path)
    else:
        pytest.skip("named pipes require POSIX")

    original_read = Path.read_text

    def checked_read(candidate, *args, **kwargs):
        # Fail before a blocking read on the original code.
        assert candidate != path
        return original_read(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", checked_read)
    assert main(["show", str(run)]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert name in output.err and "not a regular file" in output.err
    assert path.exists()


@pytest.mark.parametrize("count", [0, 10])
def test_show_rejects_answer_count_mismatch(tmp_path, capsys, count):
    run = _run(tmp_path)
    payload = {
        "question_count": count,
        "answers": [{"key": "q1", "answer": "yes", "confidence": 1}],
    }
    path = run / "answers.json"
    _write_json(path, payload)
    before = path.read_bytes()
    assert main(["show", str(run)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "question_count does not match" in output.err
    assert path.read_bytes() == before


@pytest.mark.parametrize("artifact", ["fix.json", "report.json"])
@pytest.mark.parametrize(("green", "final"), [
    (True, {"passed": 3, "failed": 1, "errors": 0, "returncode": 1}),
    (True, {"passed": 3, "failed": 0, "errors": 1}),
    (True, {"passed": 0, "failed": 0, "errors": 0, "returncode": 0}),
    (True, {"passed": 3, "failed": 0, "errors": 0, "returncode": 2}),
    (False, {"passed": 3, "failed": 0, "errors": 0, "returncode": 0}),
    (True, {"passed": 3, "failed": 0, "errors": 0, "returncode": False}),
])
def test_show_rejects_inconsistent_repair_status(tmp_path, capsys, artifact, green, final):
    run = _run(tmp_path)
    repair = {"initial": {"passed": 2, "failed": 1, "errors": 0}, "final": final,
              "green": green, "accepted": [], "rejected": [], "applied": False}
    path = run / artifact
    _write_json(path, repair if artifact == "fix.json" else {"fix": repair})
    before = path.read_bytes()
    assert main(["show", str(run)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "repair green contradicts final test results" in output.err or "returncode must be an integer" in output.err
    assert path.read_bytes() == before


@pytest.mark.parametrize("returncode", [None, 1, -9])
def test_show_allows_failed_repair_with_clean_counts_and_unconfirmed_exit(tmp_path, capsys, returncode):
    run = _run(tmp_path)
    final = {"passed": 3, "failed": 0, "errors": 0}
    if returncode is not None:
        final["returncode"] = returncode
    _write_json(run / "fix.json", {"initial": final, "final": final, "green": False,
                                   "accepted": [], "rejected": [], "applied": False})
    assert main(["show", str(run)]) == 0
    assert "Repair: failed, not applied" in capsys.readouterr().out


@pytest.mark.parametrize(("artifact", "payload", "field"), [
    ("report.json", {"digest": "other"}, "digest"),
    ("report.json", {"module": "other"}, "module"),
    ("decomposition.json", {"module": "other"}, "module"),
    ("answers.json", {"module": "other", "answers": []}, "module"),
    ("report.json", {"questions": 9}, "questions count"),
])
def test_show_rejects_mixed_run_artifacts(tmp_path, capsys, artifact, payload, field):
    run = _run(tmp_path)
    _write_json(run / "contract.json", {"module": "sample", "digest": "abc"})
    _write_json(run / "answers.json", {"module": "sample", "answers": [], "question_count": 0})
    _write_json(run / artifact, payload)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    assert main(["show", str(run)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert f"{field} differs between run artifacts" in output.err
    assert {p.name: p.read_bytes() for p in run.iterdir()} == before
