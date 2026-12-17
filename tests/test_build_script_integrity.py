import re
from pathlib import Path


def test_inno_setup_issig_hash_pattern_matches_publisher_format():
    script = Path(__file__).resolve().parents[1] / "build_windows.ps1"
    lines = script.read_text(encoding="utf-8-sig").splitlines()
    line = next(
        line for line in lines
        if ".issig" in line and "-ChecksumPattern" in line
    )
    argument = re.search(r"-ChecksumPattern\s+'([^']+)'", line)
    assert argument, "Use a single-quoted PowerShell regex to preserve its backslash."

    # .NET uses (?<name>...), while Python uses (?P<name>...).
    pattern = argument.group(1).replace("(?<hash>", "(?P<hash>")
    expected = "0123456789abcdef" * 4
    match = re.search(pattern, f"file-hash {expected}\nkey-id def02")
    assert match is not None
    assert match.group("hash") == expected
