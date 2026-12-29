from pathlib import Path


def read_findings() -> list[str]:
    findings_file = Path("/app/findings.txt")
    contents = findings_file.read_text()
    lines = contents.splitlines()
    findings: list[str] = []
    for line in lines:
        finding = line.strip()
        if finding:
            findings.append(finding)
    return findings


def test_findings_file_exists() -> None:
    """Test that the agent created a findings file."""
    assert Path("/app/findings.txt").is_file(), "Findings file does not exist"


def test_finding_ids_are_sorted_and_unique() -> None:
    """Test that findings use the required line format."""
    findings = read_findings()
    assert findings == sorted(set(findings)), "Findings must be unique and alphabetical"


def test_expected_findings_are_reported() -> None:
    """Test that the report matches the expected findings."""
    assert read_findings() == ["runs-as-root"]