"""Shared hotkey parsing and icon rendering without loading native desktop APIs."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse a human-readable hotkey like ``Alt+Shift+Q`` into ``(modifiers, vk_code)``."""
    tokens = [part.strip().upper() for part in spec.split("+") if part.strip()]
    if not tokens:
        raise ValueError(f"Invalid empty hotkey specification: {spec!r}")

    mods = MOD_NOREPEAT
    key_token = tokens[-1]
    for mod in tokens[:-1]:
        if mod in ("ALT", "MENU"):
            mods |= MOD_ALT
        elif mod in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif mod == "SHIFT":
            mods |= MOD_SHIFT
        elif mod in ("WIN", "SUPER"):
            mods |= MOD_WIN
        else:
            raise ValueError(f"Unsupported modifier {mod!r} in hotkey {spec!r}")

    named_keys = {
        "SPACE": 0x20,
        "ENTER": 0x0D,
        "RETURN": 0x0D,
        "TAB": 0x09,
        "ESC": 0x1B,
        "ESCAPE": 0x1B,
        "INSERT": 0x2D,
        "DELETE": 0x2E,
        "HOME": 0x24,
        "END": 0x23,
    }
    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        vk = ord(key_token)
    elif key_token in named_keys:
        vk = named_keys[key_token]
    elif key_token.startswith("F") and key_token[1:].isdigit() and 1 <= int(key_token[1:]) <= 24:
        vk = 0x6F + int(key_token[1:])
    else:
        raise ValueError(f"Unsupported key {key_token!r} in hotkey {spec!r}")

    return (mods, vk)


def generate_tray_icon_file(output_path: Path) -> Path:
    """Generate a crisp 64x64 rounded-badge ``.ico`` file for the Windows system tray."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark obsidian rounded square + electric cyan border
    draw.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, fill=(19, 22, 28, 255))
    draw.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, outline=(56, 189, 248, 255), width=3)

    font: ImageFont.ImageFont | ImageFont.FreeTypeFont
    try:
        font = ImageFont.truetype("segoeuib.ttf", 28)
    except OSError:
        font = ImageFont.load_default()

    text = "TC"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((size - tw) // 2 - bbox[0], (size - th) // 2 - bbox[1] - 1), text, fill=(243, 244, 246, 255), font=font)

    img.save(output_path, format="ICO", sizes=[(64, 64), (32, 32), (16, 16)])
    return output_path
