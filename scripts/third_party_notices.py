"""Collect the license files from the Windows runtime and bundled dependencies."""

from importlib.metadata import distribution
from pathlib import Path
import sys


PACKAGES = (
    "annotated-types", "charset-normalizer", "lxml", "pillow", "pydantic",
    "pydantic-core", "pyinstaller", "pypdf", "python-docx", "reportlab", "typing-extensions",
)


def notices(package: str) -> list[str]:
    installed = distribution(package)
    found = []
    for item in installed.files or ():
        if "licenses" in item.parts or item.name.casefold().startswith(("license", "licence", "copying", "notice")):
            path = Path(installed.locate_file(item))
            if path.is_file() and path.suffix.casefold() in {"", ".txt", ".md", ".rst"}:
                found.append(f"{item.name}\n{path.read_text(encoding='utf-8', errors='replace').strip()}")
    if not found:
        found.append(installed.metadata.get("License") or installed.metadata.get("License-Expression") or "")
    if not any(found):
        raise ValueError(f"No license information was found for {package}.")
    return [f"{package} {installed.version}", *dict.fromkeys(found)]


def main(destination: Path) -> None:
    python = (Path(sys.base_prefix) / "LICENSE.txt").read_text(encoding="utf-8", errors="replace").strip()
    blocks = ["Resume Tailor Windows runtime notices", f"Python {sys.version.split()[0]}\n{python}"]
    for package in PACKAGES:
        blocks.append("\n\n".join(notices(package)))
    destination.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
