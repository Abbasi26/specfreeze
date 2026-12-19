import json

import pytest

from specfreeze.cli import main


def test_shipped_catalogs_pass(capsys):
    assert main(["catalog", "check", "examples/portion/catalog.yaml", "src/specfreeze/data/catalogs/general.yaml"]) == 0
    out = capsys.readouterr().out
    assert out.count("ok   ") == 2 and "follow-ups" in out


def test_shipped_catalogs_ok_in_json(capsys):
    assert main(["catalog", "check", "examples/portion/catalog.yaml", "src/specfreeze/data/catalogs/general.yaml", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [f["ok"] for f in data["files"]] == [True, True]


def test_broken_catalog_fails(tmp_path, capsys):
    good = tmp_path / "good.yaml"
    good.write_text(
        "version: 1\nname: t\nquestions:\n  - id: q1\n    category: c\n    type: yes_no\n    ask: Is it?\n",
        encoding="utf-8",
    )
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\nname: t\nquestions: []\n", encoding="utf-8")
    assert main(["catalog", "check", str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert "ok   " in out and "FAIL" in out and "no `conservative`" in out


def test_broken_catalog_json(tmp_path, capsys):
    good = tmp_path / "good.yaml"
    good.write_text(
        "version: 1\nname: t\nquestions:\n  - id: q1\n    category: c\n    type: yes_no\n    ask: Is it?\n",
        encoding="utf-8",
    )
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\nname: t\nquestions: []\n", encoding="utf-8")
    assert main(["catalog", "check", str(good), str(bad), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    files = data["files"]
    assert files[0]["ok"] is True
    assert files[1]["ok"] is False
    assert "error" in files[1] and files[1]["error"]
    assert "duplicate_asks" not in files[1]


def test_json_fields(tmp_path, capsys):
    good = tmp_path / "good.yaml"
    good.write_text(
        "version: 1\nname: t\nquestions:\n  - id: q1\n    category: c\n    type: yes_no\n    ask: Is it?\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(good), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    entry = data["files"][0]
    for key in ("path", "ok", "name", "questions", "followups", "types", "categories", "with_conservative", "missing_conservative"):
        assert key in entry
    assert entry["ok"] is True
    assert entry["name"] == "t"
    assert entry["questions"] == 1


def test_print_round_trips(tmp_path, capsys):
    assert main(["catalog", "print"]) == 0
    path = tmp_path / "mine.yaml"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    assert main(["catalog", "check", str(path)]) == 0


def test_duplicate_ask_text_is_reported(tmp_path, capsys):
    path = tmp_path / "dup.yaml"
    path.write_text(
        "version: 1\nname: dup\nquestions:\n"
        "  - id: q1\n    category: c\n    type: yes_no\n    ask: Is it?\n    conservative: 'yes'\n"
        "  - id: q2\n    category: c\n    type: yes_no\n    ask: Is it?\n    conservative: 'yes'\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(path)]) == 0
    out = capsys.readouterr().out
    assert "warning" in out and "ask text(s)" in out and "Is it?" in out
    assert main(["catalog", "check", str(path), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    entry = json.loads(captured.out)["files"][0]
    assert entry["ok"] is True
    assert entry["duplicate_asks"] == [{"ask": "Is it?", "question_ids": ["q1", "q2"]}]


def test_distinct_ask_texts_are_silent(tmp_path, capsys):
    path = tmp_path / "ok.yaml"
    path.write_text(
        "version: 1\nname: ok\nquestions:\n"
        "  - id: q1\n    category: c\n    type: yes_no\n    ask: First?\n    conservative: 'yes'\n"
        "  - id: q2\n    category: c\n    type: yes_no\n    ask: Second?\n    conservative: 'yes'\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(path)]) == 0
    out = capsys.readouterr().out
    assert "warning" not in out and "ask text(s)" not in out
    assert main(["catalog", "check", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["files"][0]["duplicate_asks"] == []


def test_choice_list_token_collision_is_an_error(tmp_path, capsys):
    path = tmp_path / "ambiguous.yaml"
    path.write_text(
        "version: 1\nname: ambiguous\nquestions:\n"
        "  - id: q1\n    type: choice\n    ask: Which?\n"
        "    options: ['Read only', 'Read-only', 'Write']\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(path), "--json"]) == 1
    entry = json.loads(capsys.readouterr().out)["files"][0]
    assert entry["ok"] is False
    assert "question q1" in entry["error"]
    assert "option key 'read_only'" in entry["error"]
    assert "mapping with distinct keys" in entry["error"]


def test_followup_choice_collision_and_explicit_keys(tmp_path, capsys):
    path = tmp_path / "follow.yaml"
    prefix = (
        "version: 1\nname: follow\nquestions:\n"
        "  - id: parent\n    type: yes_no\n    ask: Continue?\n"
        "    followups:\n      - id: child\n        type: choice\n"
        "        ask: Which?\n        when_answer: yes\n"
    )
    path.write_text(prefix + "        options: [o1, '!', Other]\n", encoding="utf-8")
    assert main(["catalog", "check", str(path)]) == 1
    output = capsys.readouterr().out
    assert "follow-up parent.child" in output and "option key 'o1'" in output

    path.write_text(
        prefix + "        options: {read_a: 'Read only', read_b: 'Read-only', write: Write}\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(path)]) == 0
    assert "ok   " in capsys.readouterr().out


@pytest.mark.parametrize(
    ("version", "cap", "field"),
    [
        ("1.5", "10", "version"),
        ("1", "3.5", "max_per_function"),
        ("1", "0", "max_per_function"),
        ("1", "null", "max_per_function"),
    ],
)
def test_catalog_check_rejects_non_integer_or_out_of_range_options(tmp_path, capsys, version, cap, field):
    catalog = tmp_path / "options.yaml"
    catalog.write_text(
        f"version: {version}\nmax_per_function: {cap}\nname: t\nquestions:\n"
        "  - id: q1\n    category: c\n    type: yes_no\n    ask: Is it?\n",
        encoding="utf-8",
    )
    assert main(["catalog", "check", str(catalog), "--json"]) == 1
    entry = json.loads(capsys.readouterr().out)["files"][0]
    assert entry["ok"] is False
    assert field in entry["error"]


@pytest.mark.parametrize(("kind", "diagnostic"), [
    ("directory", "must be a regular file"),
    ("invalid UTF-8", "not valid UTF-8"),
    ("missing", "cannot inspect catalog"),
])
def test_unreadable_catalog_is_a_structured_finding(tmp_path, capsys, kind, diagnostic):
    path = tmp_path / "input.yaml"
    if kind == "directory":
        path.mkdir()
    elif kind == "invalid UTF-8":
        path.write_bytes(b"version: 1\nname: \xff\n")

    assert main(["catalog", "check", str(path), "--json"]) == 1
    row, = json.loads(capsys.readouterr().out)["files"]
    assert row["ok"] is False
    assert diagnostic in row["error"]
