import argparse
import json
import re
from pathlib import Path

EVIDENCE = (
    "CHECKLIST_001_055_EVIDENCE.md",
    "CHECKLIST_056_112_EVIDENCE.md",
    "CHECKLIST_113_158_EVIDENCE.md",
)
STATUSES = ("VERIFIED", "PARTIAL", "MISSING")
EVIDENCE_ROW = re.compile(r"^\s*\|\s*(\d+)(?:\s*[-–—]\s*(\d+))?\s*\|\s*([^|]*)\|")
STATUS_CELL = re.compile(r"(VERIFIED|PARTIAL|MISSING)(?:\s*\([^)]*\))?", re.I)
MASTER_ROW = re.compile(r"^\s*(\d+)\.\s+\[([ xX])\](?=\s|$)")


def reconcile(root: Path) -> dict:
    rows, checkboxes, errors = {}, {}, []

    def lines(name):
        try:
            return enumerate((root / "docs" / name).read_text(encoding="utf-8-sig").splitlines(), 1)
        except (OSError, UnicodeError) as exc:
            errors.append(f"docs/{name}: {exc}")
            return ()

    for name in EVIDENCE:
        for line_no, line in lines(name):
            match = EVIDENCE_ROW.match(line)
            if not match:
                continue
            first, last, cell = match.groups()
            start, end = int(first), int(last or first)
            status = STATUS_CELL.fullmatch(cell.replace("**", "").strip())
            if not 1 <= start <= end <= 158 or status is None:
                errors.append(f"{name}:{line_no}: invalid evidence range or status")
                continue
            for number in range(start, end + 1):
                row_id = str(number)
                if row_id in rows:
                    errors.append(f"{name}:{line_no}: duplicate evidence row {row_id}")
                else:
                    rows[row_id] = status[1].upper()

    master = "PLAYER_LIFE_MASTER_CHECKLIST.md"
    for line_no, line in lines(master):
        match = MASTER_ROW.match(line)
        if not match:
            continue
        number = int(match[1])
        row_id = str(number)
        if not 1 <= number <= 158 or row_id in checkboxes:
            errors.append(f"{master}:{line_no}: duplicate or out-of-range row {row_id}")
        else:
            checkboxes[row_id] = match[2].lower() == "x"

    for number in range(1, 159):
        row_id = str(number)
        if row_id not in rows:
            errors.append(f"missing evidence row {row_id}")
        if row_id not in checkboxes:
            errors.append(f"missing master row {row_id}")
        if row_id in rows and row_id in checkboxes:
            if checkboxes[row_id] != (rows[row_id] == "VERIFIED"):
                errors.append(f"row {row_id}: checkbox mismatch for {rows[row_id]}")

    counts = {status: sum(value == status for value in rows.values()) for status in STATUSES}
    return {"counts": counts, "rows": rows, "errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reconcile World Engine checklist evidence.")
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parents[1])
    result = reconcile(parser.parse_args().root)
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result["errors"]))
