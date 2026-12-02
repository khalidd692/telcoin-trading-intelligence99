"""Validate the structure of a UTF-8 CSV without imposing a numeric range."""
import csv


def main(path="data.csv", *, required_columns=()):
    try:
        with open(path, encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            if not header or any(not column.strip() for column in header):
                raise ValueError("Empty header or column name")
            if len(set(header)) != len(header):
                raise ValueError("Duplicate columns")
            missing = sorted(set(required_columns).difference(header))
            if missing:
                raise ValueError("Missing required columns: " + ", ".join(missing))

            seen = set()
            for row in reader:
                line = reader.line_num
                if len(row) != len(header):
                    raise ValueError(f"Row length mismatch at line {line}")
                if any(not cell.strip() for cell in row):
                    raise ValueError(f"Empty value detected at line {line}")
                key = tuple(row)
                if key in seen:
                    raise ValueError(f"Duplicate rows detected at line {line}")
                seen.add(key)
            if not seen:
                raise ValueError("CSV is empty")
    except FileNotFoundError as exc:
        raise ValueError(f"{path} not found") from exc
    except (csv.Error, UnicodeError) as exc:
        raise ValueError(f"Malformed CSV: {exc}") from exc
    return True


if __name__ == "__main__":
    main()
