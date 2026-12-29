"""Local demo subprocess invoked by the CLI."""
import json
import os
import sys
import time
from pathlib import Path


def main():
    kind, fault = sys.argv[1:]
    if os.environ["CRONGHOST_ATTEMPT"] != "1":
        fault = "none"
    path = Path(os.environ["CRONGHOST_ARTIFACT"])
    time.sleep(1.6 if fault == "zombie-slowdown" else .20)
    if fault == "empty-output":
        path.write_bytes(b"")
    elif fault == "garbage-template":
        path.write_text("<html>Temporarily unavailable</html>" * 20, encoding="utf-8")
    elif kind == "json":
        path.write_text(json.dumps([{"sku": i, "price": 12} for i in range(100)]),
                        encoding="utf-8")
    elif kind == "csv":
        count = 10 if fault == "partial-sync" else 100
        path.write_text("id,value\n" + "".join(f"{i},complete\n" for i in range(count)),
                        encoding="utf-8")
    else:
        path.write_text("".join(f"INSERT INTO items VALUES ({i});\n" for i in range(100)),
                        encoding="utf-8")


if __name__ == "__main__":
    main()
