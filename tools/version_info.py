"""Render the Windows version resource from the one APP_VERSION in text_viewer/__init__.py.

Used by tektribe_text_viewer.spec at build time (no hand-edited version_info.txt to forget).
Reads the file with a regex instead of importing the package, so it works before dependencies are installed.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_constants() -> dict:
    with open(os.path.join(ROOT, "text_viewer", "__init__.py"), encoding="utf-8") as fh:
        text = fh.read()
    out = {}
    for key in ("APP_NAME", "APP_VERSION"):
        m = re.search(rf'^{key}\s*=\s*"([^"]+)"', text, re.M)
        if not m:
            raise SystemExit(f"{key} not found in text_viewer/__init__.py")
        out[key] = m.group(1)
    return out


def render() -> str:
    c = read_constants()
    ver, name = c["APP_VERSION"], c["APP_NAME"]
    nums = [int(n) for n in re.findall(r"\d+", ver)[:4]]
    nums += [0] * (4 - len(nums))
    tup = ", ".join(str(n) for n in nums)
    return f"""# Generated at build time from text_viewer/__init__.py. Do not edit.
VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'TekTribe'),
      StringStruct('FileDescription', '{name} (read-only, offline)'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', 'TekTribeTextViewer'),
      StringStruct('LegalCopyright', 'MIT License, TekTribe / Napi\\u0161tu'),
      StringStruct('OriginalFilename', 'TekTribeTextViewer.exe'),
      StringStruct('ProductName', '{name}'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


if __name__ == "__main__":
    print(render())
