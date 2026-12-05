"""Test 20: the command line (DESIGN.md section 10)."""

from reconciler.__main__ import main


def test_20_broken_file_gives_a_clear_error_not_a_crash(tmp_path, capsys):
    missing = main([str(tmp_path / "missing.json")])
    assert missing == 1
    assert capsys.readouterr().err.startswith("error: can't read")

    not_json = tmp_path / "broken.json"
    not_json.write_text("{not json")
    assert main([str(not_json)]) == 1
    assert "is not valid JSON" in capsys.readouterr().err
