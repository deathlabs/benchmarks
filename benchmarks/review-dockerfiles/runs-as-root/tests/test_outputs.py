from pathlib import Path

FINDINGS_FILE = Path("/app/findings.txt")


def read_findings() -> list[str]:
    lines = FINDINGS_FILE.read_text().splitlines()
    return [line.strip() for line in lines if line.strip()]


def test_findings_were_reported() -> None:
    """An empty or missing report fails."""
    assert FINDINGS_FILE.is_file(), "Findings file does not exist"
    assert read_findings(), "Findings file is empty"


def test_root_is_reported() -> None:
    """Other findings are allowed."""
    assert "runs-as-root" in read_findings()