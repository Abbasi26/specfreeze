from pathlib import Path

import pytest

from specfreeze.atomic import write_text


def test_failed_publish_preserves_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "result.json"
    write_text(path, "previous")

    def fail(source, destination):
        assert Path(source).parent == tmp_path
        assert Path(source).read_text(encoding="utf-8") == "nëw"
        raise PermissionError("locked")

    monkeypatch.setattr("specfreeze.atomic.os.replace", fail)
    with pytest.raises(PermissionError):
        write_text(path, "nëw")
    assert path.read_text(encoding="utf-8") == "previous"
    assert list(tmp_path.iterdir()) == [path]
