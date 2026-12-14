"""User-selectable appearance for the reviewed PDF and Word documents."""

import os
from pathlib import Path
import re
from typing import Literal

from pydantic import field_validator

from .contracts import Contract

FONTS = {
    "Arial": ("arial.ttf", "arialbd.ttf"),
    "Calibri": ("calibri.ttf", "calibrib.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf"),
}


def font_paths(family: str) -> tuple[Path, Path]:
    directory = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    regular, bold = FONTS[family]
    return directory / regular, directory / bold


def installed_fonts() -> list[str]:
    return [family for family in FONTS if font_paths(family)[0].is_file()]


class ResumeStyle(Contract):
    font: Literal["Arial", "Calibri", "Georgia", "Times New Roman"] = "Arial"
    heading_color: str | None = None
    body_color: str | None = None

    @field_validator("heading_color", "body_color")
    @classmethod
    def readable_color(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("Choose a six-digit text color.")
        rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        brightness = sum(component * weight for component, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
        if 1.05 / (brightness + 0.05) < 4.5:
            raise ValueError("Choose a darker text color so it is readable on white.")
        return value.upper()


DEFAULT_RESUME_STYLE = ResumeStyle()
