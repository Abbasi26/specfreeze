import pytest

from specfreeze.cli import main


@pytest.mark.parametrize("stage", ["ask", "spec", "fix", "run"])
@pytest.mark.parametrize("value", ["nan", "inf", "-0.1", "1.1"])
def test_cli_rejects_invalid_confidence_before_touching_run(stage, value, tmp_path, capsys):
    run = tmp_path / "run"
    args = [stage, "--out", str(run), f"--threshold={value}"]
    if stage in {"ask", "run"}:
        args += ["--spec", str(tmp_path / "missing.md")]
    assert main(args) == 2
    assert "expected a confidence threshold between 0 and 1" in capsys.readouterr().err
    assert not run.exists()
