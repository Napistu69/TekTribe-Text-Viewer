"""Invented sample files for tests and screenshots. Nothing here comes from a real person's files."""
from __future__ import annotations

import os
import random

PY = '''"""A tiny example module."""
import json
from dataclasses import dataclass


@dataclass
class Garden:
    name: str
    beds: int = 3

    def describe(self) -> str:
        # Plain words, so the colours are easy to see.
        return f"{self.name} has {self.beds} beds"


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


if __name__ == "__main__":
    print(Garden("Kitchen garden").describe(), 42, True, None)
'''

MD = '''# Seed Notes

A short list for the spring planting.

## To do

- Sort the **tomato** seeds
- Label the *herb* pots
- Read the `watering.txt` file

> Water in the morning, not at noon.

```python
beds = 3
print("beds:", beds)
```

See [the garden map](https://example.invalid/map) for the layout.
'''

RICH_MD = '''# Garden Planner

A small tool for planning a *kitchen garden*: **what** to plant, `when`, and where.

## Quick start

1. Add your beds
2. Pick the plants
   - herbs near the door
   - tomatoes in full sun
3. Run the planner

## The beds

| Bed      |   Sun   | Water (L/week) |
|:---------|:-------:|---------------:|
| Herbs    |  full   |              2 |
| Beans    | partial |              3 |
| Tomatoes |  full   |              4 |

> Water in the morning, not at noon.

```python
beds = load("beds.json")
print(len(beds), "beds planned")
```

---

- [x] Sort the seeds
- [ ] Label the pots

See the [project page](https://example.invalid/garden) and the plan: ![sketch of the garden](garden.png)

<div align="center">Raw HTML is shown as plain text, never run.</div>
'''

JSON = '''{
  "garden": "Kitchen garden",
  "beds": 3,
  "open": true,
  "tags": ["herbs", "tomatoes", "beans"],
  "notes": null,
  "size": {"width": 4.5, "length": 12}
}
'''

YAML = '''# Planting plan
garden: Kitchen garden
beds:
  - name: herbs
    sun: full
    water: 2
  - name: beans
    sun: partial
    water: 3
open: true
'''

LOG = '''2026-03-01 08:00:01 INFO  [planner] Starting the planting run
2026-03-01 08:00:02 DEBUG [planner] Loaded 3 beds from beds.json
2026-03-01 08:00:05 WARN  [water] Bed 2 is dry, retrying in 30 s
2026-03-01 08:00:35 INFO  [water] Bed 2 watered (10.0.0.7)
2026-03-01 08:01:10 ERROR [sensor] Could not read sensor 4: connection refused
2026-03-01 08:01:11 FATAL [planner] Giving up after 3 failures
'''

CSV = "bed,sun,water\nherbs,full,2\nbeans,partial,3\ntomatoes,full,4\n"


def build(folder: str) -> dict:
    """Write the sample files into `folder` and return {name: path}."""
    os.makedirs(folder, exist_ok=True)
    out = {}

    def put(name: str, data: bytes) -> str:
        path = os.path.join(folder, name)
        with open(path, "wb") as fh:
            fh.write(data)
        out[name] = path
        return path

    put("garden.py", PY.encode())
    put("notes.md", MD.encode())
    put("readme.md", RICH_MD.encode())
    put("garden.json", JSON.encode())
    put("plan.yaml", YAML.encode())
    put("run.log", LOG.encode())
    put("beds.csv", CSV.encode())
    put("plain.txt", b"Just some words.\nA second line.\n")
    put("bom.txt", b"\xef\xbb\xbf" + "Caf\u00e9 menu\nCr\u00e8me br\u00fbl\u00e9e\n".encode())
    put("utf16.txt", "Caf\u00e9 menu\nCr\u00e8me br\u00fbl\u00e9e\n".encode("utf-16"))
    put("utf16be.txt", b"\xfe\xff" + "Hello \u00e9\n".encode("utf-16-be"))
    put("old.txt", "Caf\u00e9 \u201cquoted\u201d \u20ac5\r\nsecond line\r\n".encode("cp1252"))
    put("crlf.txt", b"one\r\ntwo\r\nthree\r\n")
    put("mixed.txt", b"one\r\ntwo\nthree\rfour\n")
    put("empty.txt", b"")
    put("image.png", b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8)
    rnd = random.Random(7)
    put("noise.bin", bytes(rnd.randrange(256) for _ in range(4000)))
    put("emoji.txt", "plant \U0001F331 seeds\nsecond \U0001F33F line\n".encode())
    return out


def make_big_log(path: str, megabytes: int = 50) -> int:
    """A log of about `megabytes` MB with a varied mix of lines. Returns the line count."""
    rnd = random.Random(1)
    levels = ["INFO", "DEBUG", "WARN", "ERROR"]
    lines = 0
    target = megabytes * 1024 * 1024
    written = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        n = 0
        while written < target:
            n += 1
            block = []
            for _ in range(2000):
                n += 1
                block.append(f"2026-03-01 {n // 3600 % 24:02d}:{n // 60 % 60:02d}:{n % 60:02d} {rnd.choice(levels):5s} "
                             f"[worker-{n % 8}] request {n} handled in {rnd.randint(1, 900)} ms from 10.0.{n % 250}.{n % 200}\n")
            chunk = "".join(block)
            fh.write(chunk)
            written += len(chunk)
            lines += len(block)
    return lines
