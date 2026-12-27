import json
import subprocess
import sys

import pytest

from specfreeze.cli import main
from specfreeze.contract import dump_contract
from specfreeze.demo import run_demo
from specfreeze.verify import render_json, render_markdown, render_text, verify_file, verify_source


@pytest.fixture(scope="module")
def demo_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("verify") / "demo"
    assert run_demo(out, apply=True, quiet=True) == 0
    return out


def _contract(run):
    return json.loads((run / "contract.json").read_text(encoding="utf-8"))


def _kinds(result):
    return sorted({p.kind for p in result.problems})


def test_demo_module_passes(demo_run):
    result = verify_file(demo_run / "portion.py", demo_run)
    assert result.ok, result.problems
    assert result.functions == 2 and result.constants == 1


def test_contract_file_path_works(demo_run):
    assert verify_file(demo_run / "portion.py", demo_run / "contract.json").ok


def test_signature_drift_is_reported(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    source = source.replace("def format_shares(shares: list[int])", "def format_shares(shares: list[int], sep: str = ',')")
    assert "signature" in _kinds(verify_source(source, _contract(demo_run)))


def test_changed_and_missing_constant(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    changed = source.replace('SEPARATOR = ", "', 'SEPARATOR = ";"')
    result = verify_source(changed, _contract(demo_run))
    assert any("different value" in p.message for p in result.problems)
    missing = source.replace('SEPARATOR = ", "', "")
    result = verify_source(missing, _contract(demo_run))
    assert any("missing" in p.message for p in result.problems)


def test_reassigned_constant(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8") + '\nSEPARATOR = ", "\n'
    result = verify_source(source, _contract(demo_run))
    assert any("assigned 2 times" in p.message for p in result.problems)


def test_extra_public_but_private_helpers_ok(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    assert verify_source(source + "\ndef _helper():\n    return 1\n", _contract(demo_run)).ok
    result = verify_source(source + "\ndef helper():\n    return 1\n", _contract(demo_run))
    assert _kinds(result) == ["extra_public"]


def test_bad_call_and_syntax(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    bad_call = source + "\ndef _use():\n    return split_cents(10)\n"
    assert "call" in _kinds(verify_source(bad_call, _contract(demo_run)))
    assert _kinds(verify_source("def (:\n", _contract(demo_run))) == ["syntax"]


def test_cli_exit_codes_and_json(demo_run, tmp_path, capsys):
    assert main(["verify", str(demo_run / "portion.py"), "--contract", str(demo_run)]) == 0
    assert "OK:" in capsys.readouterr().out
    bad = tmp_path / "bad.py"
    bad.write_text((demo_run / "portion.py").read_text(encoding="utf-8") + "\ndef extra():\n    pass\n", encoding="utf-8")
    assert main(["verify", str(bad), "--contract", str(demo_run), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False and data["problems"][0]["kind"] == "extra_public"
    assert main(["verify", str(bad), "--contract", str(demo_run), "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == data
    assert main(["verify", str(tmp_path / "missing.py"), "--contract", str(demo_run)]) == 2


def test_tampered_contract_is_refused(demo_run, tmp_path, capsys):
    contract = _contract(demo_run)
    contract["functions"][0]["signature"] = "def split_cents(total: int) -> list[int]:"
    path = tmp_path / "contract.json"
    path.write_text(dump_contract(contract), encoding="utf-8")
    assert main(["verify", str(demo_run / "portion.py"), "--contract", str(path)]) == 2
    assert "digest" in capsys.readouterr().err


def test_unfrozen_contract_is_a_problem(demo_run):
    contract = _contract(demo_run)
    contract["frozen"] = False
    result = verify_source((demo_run / "portion.py").read_text(encoding="utf-8"), contract)
    assert _kinds(result) == ["not_frozen"]


def test_render_markdown_ok(demo_run):
    result = verify_file(demo_run / "portion.py", demo_run)
    md = render_markdown(result, "portion.py")
    assert "# specfreeze verify: passed" in md
    assert "No problems found." in md
    assert "| Kind | Message |" not in md


def test_render_markdown_problems(demo_run, tmp_path):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    bad = source + "\ndef extra():\n    pass\n"
    bad_path = tmp_path / "bad.py"
    bad_path.write_text(bad, encoding="utf-8")
    result = verify_file(bad_path, demo_run)
    md = render_markdown(result, "bad.py")
    assert "# specfreeze verify: failed" in md
    assert "| Kind | Message |" in md
    assert "extra_public" in md
    assert "extra" in md


def test_cli_markdown_format(demo_run, tmp_path, capsys):
    assert main(["verify", str(demo_run / "portion.py"), "--contract", str(demo_run), "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    assert "# specfreeze verify: passed" in out
    bad = tmp_path / "bad.py"
    bad.write_text((demo_run / "portion.py").read_text(encoding="utf-8") + "\ndef extra():\n    pass\n", encoding="utf-8")
    assert main(["verify", str(bad), "--contract", str(demo_run), "--format", "markdown"]) == 1
    out = capsys.readouterr().out
    assert "# specfreeze verify: failed" in out
    assert "| Kind | Message |" in out


def test_problems_include_source_lines():
    contract = {
        "module": "sample",
        "digest": "",
        "frozen": True,
        "header": "LIMIT = 3\n",
        "constants": [{"name": "LIMIT", "code": "LIMIT = 3"}],
        "functions": [
            {"name": "target", "signature": "def target(value: int) -> int:"}
        ],
    }
    source = (
        "LIMIT = 4\n\n"
        "def target(value: str) -> int:\n"
        "    return target()\n\n"
        "class Public:\n"
        "    pass\n"
    )

    result = verify_source(source, contract)

    assert {(problem.kind, problem.line) for problem in result.problems} == {
        ("signature", 3),
        ("constant", 1),
        ("call", 4),
        ("extra_public", 6),
    }
    assert "[call] line 4:" in render_text(result, "sample.py")
    assert json.loads(render_json(result))["problems"][0]["line"] == 3


def test_verify_markdown_for_several_pairs(demo_run, capsys):
    pair = f"{demo_run / 'portion.py'}={demo_run}"
    assert main(["verify", "--pair", pair, "--pair", pair, "--format", "markdown"]) == 0
    assert capsys.readouterr().out.count("# specfreeze verify: passed") == 2


def test_verify_several_pairs(demo_run, tmp_path, capsys):
    good = f"{demo_run / 'portion.py'}={demo_run}"
    assert main(["verify", "--pair", good, "--pair", f"{demo_run / 'portion.py'}={demo_run / 'contract.json'}"]) == 0
    out = capsys.readouterr().out
    assert out.count("OK:") == 2
    assert "2 of 2 module(s) match" in out

    bad = tmp_path / "bad.py"
    bad.write_text((demo_run / "portion.py").read_text(encoding="utf-8") + "\ndef extra():\n    pass\n", encoding="utf-8")
    assert main(["verify", "--pair", good, "--pair", f"{bad}={demo_run}", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert [entry["ok"] for entry in data["results"]] == [True, False]
    assert [entry["module_path"] for entry in data["results"]] == [str(demo_run / "portion.py"), str(bad)]
    assert data["results"][1]["problems"][0]["kind"] == "extra_public"


def test_verify_pair_usage_errors(demo_run, capsys):
    module = str(demo_run / "portion.py")
    assert main(["verify", "--pair", "no-separator"]) == 2
    assert "MODULE=CONTRACT" in capsys.readouterr().err
    assert main(["verify", "--pair", f"{module}="]) == 2
    assert main(["verify", module, "--contract", str(demo_run), "--pair", f"{module}={demo_run}"]) == 2
    assert "not both" in capsys.readouterr().err
    assert main(["verify", module]) == 2
    assert main(["verify", "--pair", f"{demo_run / 'missing.py'}={demo_run}"]) == 2


@pytest.mark.parametrize(
    ("header", "encoding"),
    [("# coding: latin-1\n", "latin-1"), ("", "utf-8-sig"), ("", "utf-8")],
)
def test_verify_cli_reads_python_source_encoding(demo_run, tmp_path, capsys, header, encoding):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    module = tmp_path / "module.py"
    module.write_bytes((header + "# example: café\n" + source).encode(encoding))
    assert main(["verify", str(module), "--contract", str(demo_run), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True and data["problems"] == []

    module.write_bytes((header + "# example: café\n" + source + "\ndef extra():\n    pass\n").encode(encoding))
    assert main(["verify", str(module), "--contract", str(demo_run), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert [(p["kind"], p["line"]) for p in data["problems"]] == [
        ("extra_public", (header + "# example: café\n" + source + "\n").count("\n") + 1)
    ]


@pytest.mark.parametrize(
    "contents",
    [b"# coding: no-such-encoding\n", b"\xef\xbb\xbf# coding: latin-1\n", b"# comment\n\xff"],
)
def test_verify_cli_unreadable_source_is_input_error(demo_run, tmp_path, capsys, contents):
    module = tmp_path / "module.py"
    module.write_bytes(contents)
    assert main(["verify", str(module), "--contract", str(demo_run), "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot read Python source" in captured.err
    assert "module.py" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        (None, "JSON object"),
        ({"schema_version": {}}, "schema_version"),
        ({"module": []}, "module must be a string"),
        ({"functions": 1}, "functions must be a non-empty list"),
        ({"functions": [None]}, "functions must be a non-empty list"),
        ({"constants": {"LIMIT": 3}}, "constants must be a list"),
        ({"header": [42]}, "header must be a string"),
    ],
)
def test_cli_malformed_contract_explains_the_bad_field(demo_run, tmp_path, capsys, updates, expected):
    contract = None if updates is None else _contract(demo_run) | updates
    target = tmp_path / "contract.json"
    target.write_text(json.dumps(contract), encoding="utf-8")

    assert main(["verify", str(demo_run / "portion.py"), "--contract", str(tmp_path), "--json"]) == 2

    output = capsys.readouterr()
    assert output.out == ""
    assert str(target) in output.err
    assert expected in output.err
    assert "Traceback" not in output.err


def test_cli_invalid_contract_encoding_names_the_file(demo_run, tmp_path, capsys):
    target = tmp_path / "contract.json"
    target.write_bytes(b"\xff")

    assert main(["verify", str(demo_run / "portion.py"), "--contract", str(target)]) == 2

    assert f"cannot read contract {target}" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("suffix", "message", "line_offset", "expected_status"),
    [
        ("return 1\n", "outside function", 1, 1),
        ("break\n", "outside loop", 1, 1),
        ("def _helper():\n    nonlocal missing\n", "no binding for nonlocal", 2, 1),
        ('raise RuntimeError("never execute this module")\n', "", 0, 0),
    ],
)
def test_cli_checks_compile_errors_without_executing_module(
    demo_run, tmp_path, suffix, message, line_offset, expected_status,
):
    source = (demo_run / "portion.py").read_text(encoding="utf-8").rstrip("\n") + "\n"
    module = tmp_path / "edited.py"
    module.write_text(source + suffix, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-m", "specfreeze", "verify", str(module), "--contract", str(demo_run), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == expected_status, run.stdout + run.stderr
    report = json.loads(run.stdout)
    assert report["ok"] is (expected_status == 0)
    assert run.stderr == ""
    if expected_status:
        problem, = report["problems"]
        assert problem["kind"] == "syntax"
        assert message in problem["message"]
        assert problem["line"] == source.count("\n") + line_offset


@pytest.mark.parametrize("suffix", [
    "format_shares = None", "format_shares: object = None", "format_shares += 1",
    "format_shares, _other = None, 1", "[_other, *format_shares] = [1, 2]",
    "del format_shares", "import math as format_shares",
    "from math import ceil as format_shares", "class format_shares: pass",
])
def test_direct_function_rebinding_fails_cli(demo_run, tmp_path, capsys, suffix):
    source = (demo_run / "portion.py").read_text(encoding="utf-8").rstrip("\n") + "\n"
    edited = tmp_path / "edited.py"
    edited.write_text(source + suffix + "\n", encoding="utf-8")
    assert main(["verify", str(edited), "--contract", str(demo_run), "--json"]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["ok"] is False and captured.err == ""
    assert any(p["kind"] == "signature" and p["line"] == source.count("\n") + 1
               and "rebound or deleted" in p["message"] for p in result["problems"])


def test_local_name_shadowing_and_bare_annotation_are_not_rebindings(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    source += "\nformat_shares: object\ndef _helper():\n    format_shares = None\n    return format_shares\n"
    assert verify_source(source, _contract(demo_run)).ok


def test_extra_binding_before_definition_is_also_contract_drift(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    prefix, sep, body = source.partition("def format_shares(")
    assert sep
    result = verify_source(prefix + "format_shares = None\n" + sep + body, _contract(demo_run))
    assert any(p.kind == "signature" and p.line == prefix.count("\n") + 1 and "rebound or deleted" in p.message
               for p in result.problems)


def test_duplicate_frozen_definition_still_fails(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    result = verify_source(source + "\ndef format_shares(shares: list[int]) -> str:\n    return ''\n",
                           _contract(demo_run))
    assert any(p.kind == "signature" and "defined 2 times" in p.message for p in result.problems)


@pytest.mark.parametrize("suffix", [
    "del SEPARATOR",
    "del (SEPARATOR, _other)",
    "import math as SEPARATOR",
    "from math import ceil as SEPARATOR",
    "SEPARATOR, _other = ';', 1",
    "[_other, *SEPARATOR] = [1, 2]",
    "SEPARATOR += ';'",
    "class SEPARATOR: pass",
    "def SEPARATOR(): pass",
    "async def SEPARATOR(): pass",
])
def test_direct_constant_rebinding_fails_cli(demo_run, tmp_path, capsys, suffix):
    source = (demo_run / "portion.py").read_text(encoding="utf-8").rstrip("\n") + "\n"
    edited = tmp_path / "edited.py"
    edited.write_text(source + suffix + "\n", encoding="utf-8")
    assert main(["verify", str(edited), "--contract", str(demo_run), "--json"]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["ok"] is False and captured.err == ""
    assert any(p["kind"] == "constant" and p["line"] == source.count("\n") + 1
               and "rebound or deleted" in p["message"] for p in result["problems"])


def test_constant_local_shadowing_and_bare_annotation_are_not_rebindings(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    source += "\nSEPARATOR: str\ndef _helper():\n    SEPARATOR = ';'\n    return SEPARATOR\n"
    assert verify_source(source, _contract(demo_run)).ok


def test_constant_extra_binding_before_assignment_fails(demo_run):
    source = (demo_run / "portion.py").read_text(encoding="utf-8")
    prefix, sep, body = source.partition('SEPARATOR = ", "')
    assert sep
    result = verify_source(prefix + "import math as SEPARATOR\n" + sep + body, _contract(demo_run))
    assert any(p.kind == "constant" and p.line == prefix.count("\n") + 1
               and "rebound or deleted" in p.message for p in result.problems)
