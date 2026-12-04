"""WCAG 2.2 AA design tokens, contrast math, and 4x supersampled Tkinter UI controls."""

from __future__ import annotations

from collections.abc import Callable
import tkinter as tk
from tkinter import font as tkfont
import weakref

from PIL import Image, ImageDraw, ImageTk

# --- Bilingual Typesetter's Instrument Design Tokens ---
BG_HOUSING = "#0D1017"
BG_SHEET = "#151A24"
BG_ELEVATED = "#1E2533"
BG_HOVER = "#283245"
BG_CODE = "#222D40"

BORDER_SUBTLE = "#2B3548"
BORDER_CONTROL = "#647494"

INK_PRIMARY = "#F1F5F9"
INK_SECONDARY = "#B0BDD0"
INK_SUBTLE = "#8E9EB8"

SIGNAL_G1 = "#4CC2FF"
SIGNAL_G1_INK = "#07131D"
SIGNAL_G2 = "#F7B955"
SIGNAL_G2_INK = "#1C1204"
SIGNAL_EN2ZH = "#C084FC"
CODE_INK = "#93C5FD"

STATUS_OK = "#4ADE80"
STATUS_WARN = "#FBBF24"
STATUS_ERR = "#FCA5A5"
FOCUS_RING = "#7DD3FC"

REGISTER_BARS = (SIGNAL_G1, STATUS_OK, SIGNAL_G2)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex_to_rgb(hex_color)
    return (r, g, b, alpha)


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.x relative luminance in [0.0, 1.0]."""
    r, g, b = _hex_to_rgb(hex_color)

    def _channel(val: int) -> float:
        srgb = val / 255.0
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.x contrast ratio between two hex colors."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


# Per-Tk-root PhotoImage cache so destroyed test interpreters never leak stale image handles
_ROOT_IMAGE_CACHES: weakref.WeakKeyDictionary[tk.Misc, dict[tuple, ImageTk.PhotoImage]] = (
    weakref.WeakKeyDictionary()
)


def _root_cache(widget: tk.Misc) -> dict[tuple, ImageTk.PhotoImage]:
    root = widget.winfo_toplevel()
    cache = _ROOT_IMAGE_CACHES.get(root)
    if cache is None:
        cache = {}
        _ROOT_IMAGE_CACHES[root] = cache
    return cache


def render_rounded_pill(
    widget: tk.Misc,
    width: int,
    height: int,
    radius: int,
    fill: str,
    outline: str | None = None,
    outline_width: int = 1,
    inner_highlight: bool = False,
) -> ImageTk.PhotoImage:
    """Render a 4x supersampled anti-aliased rounded pill cached per Tk root."""
    key = ("pill", width, height, radius, fill, outline, outline_width, inner_highlight)
    cache = _root_cache(widget)
    cached = cache.get(key)
    if cached is not None:
        return cached

    scale = 4
    w, h = max(4, width) * scale, max(4, height) * scale
    rad = min(radius * scale, min(w, h) // 2)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, outline_width * scale // 2)
    rect = (pad, pad, w - pad - 1, h - pad - 1)
    draw.rounded_rectangle(
        rect,
        radius=rad,
        fill=_hex_to_rgba(fill),
        outline=_hex_to_rgba(outline) if outline else None,
        width=outline_width * scale if outline else 0,
    )
    if inner_highlight and width >= 24 and height >= 16:
        draw.line(
            [(pad + rad, pad + scale), (w - pad - rad, pad + scale)],
            fill=(255, 255, 255, 24),
            width=scale,
        )

    downsampled = img.resize((max(1, width), max(1, height)), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(downsampled, master=widget.winfo_toplevel())
    cache[key] = photo
    return photo


def render_icon(
    widget: tk.Misc,
    name: str,
    size: int = 16,
    color: str = INK_SECONDARY,
) -> ImageTk.PhotoImage:
    """Render a crisp 4x supersampled vector icon cached per Tk root."""
    key = ("icon", name, size, color)
    cache = _root_cache(widget)
    cached = cache.get(key)
    if cached is not None:
        return cached

    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    rgba = _hex_to_rgba(color)
    lw = max(scale, int(round(size * 0.12)) * scale)

    def p(fx: float, fy: float) -> tuple[float, float]:
        return (fx * s, fy * s)

    if name == "swap":
        # Top right arrow
        draw.line([p(0.18, 0.34), p(0.82, 0.34)], fill=rgba, width=lw)
        draw.line([p(0.64, 0.18), p(0.82, 0.34), p(0.64, 0.50)], fill=rgba, width=lw, joint="curve")
        # Bottom left arrow
        draw.line([p(0.82, 0.66), p(0.18, 0.66)], fill=rgba, width=lw)
        draw.line([p(0.36, 0.50), p(0.18, 0.66), p(0.36, 0.82)], fill=rgba, width=lw, joint="curve")
    elif name in ("pin", "pin_active"):
        filled = name == "pin_active"
        head = [p(0.30, 0.18), p(0.70, 0.18), p(0.62, 0.52), p(0.76, 0.60), p(0.24, 0.60), p(0.38, 0.52)]
        if filled:
            draw.polygon(head, fill=rgba)
        else:
            draw.polygon(head, outline=rgba, width=lw)
        draw.line([p(0.50, 0.60), p(0.50, 0.88)], fill=rgba, width=lw)
    elif name == "studio":
        # External window box + diagonal arrow
        draw.line([p(0.46, 0.22), p(0.20, 0.22), p(0.20, 0.80), p(0.78, 0.80), p(0.78, 0.54)], fill=rgba, width=lw)
        draw.line([p(0.52, 0.48), p(0.82, 0.18)], fill=rgba, width=lw)
        draw.line([p(0.58, 0.18), p(0.82, 0.18), p(0.82, 0.42)], fill=rgba, width=lw)
    elif name == "copy":
        draw.rounded_rectangle([p(0.34, 0.30), p(0.82, 0.84)], radius=int(0.1 * s), outline=rgba, width=lw)
        draw.line([p(0.20, 0.64), p(0.20, 0.18), p(0.66, 0.18)], fill=rgba, width=lw)
    elif name == "check":
        draw.line([p(0.18, 0.52), p(0.42, 0.76), p(0.84, 0.26)], fill=rgba, width=lw + scale, joint="curve")
    elif name == "close":
        draw.line([p(0.24, 0.24), p(0.76, 0.76)], fill=rgba, width=lw)
        draw.line([p(0.76, 0.24), p(0.24, 0.76)], fill=rgba, width=lw)
    elif name == "spark":
        star = [
            p(0.50, 0.10),
            p(0.61, 0.39),
            p(0.90, 0.50),
            p(0.61, 0.61),
            p(0.50, 0.90),
            p(0.39, 0.61),
            p(0.10, 0.50),
            p(0.39, 0.39),
        ]
        draw.polygon(star, fill=rgba)
    elif name == "edit":
        draw.line([p(0.22, 0.78), p(0.72, 0.28)], fill=rgba, width=lw + scale)
        draw.line([p(0.64, 0.20), p(0.80, 0.36)], fill=rgba, width=lw)
        draw.line([p(0.18, 0.82), p(0.34, 0.82)], fill=rgba, width=lw)
    elif name == "refresh":
        draw.arc([p(0.18, 0.18), p(0.82, 0.82)], start=35, end=330, fill=rgba, width=lw)
        draw.line([p(0.64, 0.16), p(0.84, 0.18), p(0.82, 0.38)], fill=rgba, width=lw, joint="curve")

    downsampled = img.resize((size, size), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(downsampled, master=widget.winfo_toplevel())
    cache[key] = photo
    return photo


class HudTooltip:
    """Lightweight delayed hover tooltip for frameless dark Tk HUD controls."""

    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = 420) -> None:
        self._widget = widget
        self._text = text
        self._delay_ms = delay_ms
        self._after_id: str | None = None
        self._win: tk.Toplevel | None = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<FocusOut>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _schedule(self, _event: tk.Event | None = None) -> None:
        self.hide()
        if not self._text:
            return
        try:
            self._after_id = self._widget.after(self._delay_ms, self._show)
        except tk.TclError:
            self._after_id = None

    def _show(self) -> None:
        self._after_id = None
        try:
            if not self._widget.winfo_exists() or not self._widget.winfo_viewable():
                return
            x = self._widget.winfo_rootx()
            y = self._widget.winfo_rooty() + self._widget.winfo_height() + 6
            win = tk.Toplevel(self._widget)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=BORDER_CONTROL)
            lbl = tk.Label(
                win,
                text=self._text,
                bg=BG_ELEVATED,
                fg=INK_PRIMARY,
                font=("Microsoft YaHei UI", 8),
                padx=8,
                pady=4,
            )
            lbl.pack(padx=1, pady=1)
            win.geometry(f"+{x}+{y}")
            self._win = win
        except tk.TclError:
            self._win = None

    def hide(self, _event: tk.Event | None = None) -> None:
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


class HudPillButton(tk.Canvas):
    """Keyboard-focusable, WCAG-accessible rounded pill button with hover and focus ring."""

    def __init__(
        self,
        master: tk.Misc,
        text: str = "",
        command: Callable[[], None] | None = None,
        *,
        icon: str | None = None,
        icon_size: int = 14,
        font: tkfont.Font | tuple | None = None,
        bg_parent: str = BG_HOUSING,
        fill: str = BG_ELEVATED,
        hover_fill: str = BG_HOVER,
        fg: str = INK_PRIMARY,
        outline: str = BORDER_CONTROL,
        active: bool = False,
        active_fill: str = SIGNAL_G1,
        active_fg: str = SIGNAL_G1_INK,
        radius: int = 8,
        pad_x: int = 10,
        min_height: int = 28,
        min_width: int = 28,
        tooltip: str = "",
    ) -> None:
        self._text = text
        self._command = command
        self._icon_name = icon
        self._icon_size = icon_size
        self._font = font or ("Microsoft YaHei UI", 9)
        self._bg_parent = bg_parent
        self._fill = fill
        self._hover_fill = hover_fill
        self._fg = fg
        self._outline = outline
        self._active = active
        self._active_fill = active_fill
        self._active_fg = active_fg
        self._radius = radius
        self._pad_x = pad_x
        self._min_height = max(28, min_height)
        self._min_width = max(28, min_width)
        self._hovered = False
        self._focused = False
        self._pill_img: ImageTk.PhotoImage | None = None
        self._icon_img: ImageTk.PhotoImage | None = None

        w, h = self._measure_size()
        super().__init__(
            master,
            width=w,
            height=h,
            bg=bg_parent,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._redraw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key_activate)
        self.bind("<space>", self._on_key_activate)
        self._tooltip = HudTooltip(self, tooltip) if tooltip else None

    def _measure_size(self) -> tuple[int, int]:
        tk_font = self._font if isinstance(self._font, tkfont.Font) else tkfont.Font(font=self._font)
        text_w = tk_font.measure(self._text) if self._text else 0
        icon_w = self._icon_size if self._icon_name else 0
        gap = 6 if (self._text and self._icon_name) else 0
        width = max(self._min_width, text_w + icon_w + gap + self._pad_x * 2 + 4)
        height = max(self._min_height, tk_font.metrics("linespace") + 10)
        return (int(width), int(height))

    def configure_state(
        self,
        *,
        text: str | None = None,
        icon: str | None = None,
        active: bool | None = None,
        fg: str | None = None,
        fill: str | None = None,
        active_fill: str | None = None,
        active_fg: str | None = None,
    ) -> None:
        """Update button visuals cleanly and resize if text changed."""
        if text is not None:
            self._text = text
        if icon is not None:
            self._icon_name = icon
        if active is not None:
            self._active = active
        if fg is not None:
            self._fg = fg
        if fill is not None:
            self._fill = fill
        if active_fill is not None:
            self._active_fill = active_fill
        if active_fg is not None:
            self._active_fg = active_fg

        w, h = self._measure_size()
        self.configure(width=w, height=h)
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = int(self["width"])
        h = int(self["height"])

        if self._active:
            bg = self._active_fill
            fg = self._active_fg
            outline = FOCUS_RING if self._focused else self._active_fill
            ow = 2 if self._focused else 1
        else:
            bg = self._hover_fill if self._hovered else self._fill
            fg = self._fg
            outline = FOCUS_RING if self._focused else self._outline
            ow = 2 if self._focused else 1

        self._pill_img = render_rounded_pill(
            self,
            w,
            h,
            self._radius,
            fill=bg,
            outline=outline,
            outline_width=ow,
            inner_highlight=not self._active,
        )
        self.create_image(0, 0, anchor="nw", image=self._pill_img)

        tk_font = self._font if isinstance(self._font, tkfont.Font) else tkfont.Font(font=self._font)
        text_w = tk_font.measure(self._text) if self._text else 0
        icon_w = self._icon_size if self._icon_name else 0
        gap = 6 if (self._text and self._icon_name) else 0
        total_w = icon_w + gap + text_w
        cursor_x = (w - total_w) / 2.0
        center_y = h / 2.0

        if self._icon_name:
            self._icon_img = render_icon(self, self._icon_name, size=self._icon_size, color=fg)
            self.create_image(cursor_x + icon_w / 2.0, center_y, anchor="center", image=self._icon_img)
            cursor_x += icon_w + gap

        if self._text:
            self.create_text(
                cursor_x + text_w / 2.0,
                center_y,
                text=self._text,
                fill=fg,
                font=self._font,
                anchor="center",
            )

    def _on_enter(self, _event: tk.Event) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hovered = False
        self._redraw()

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._redraw()

    def _on_click(self, _event: tk.Event) -> None:
        if self._command is not None:
            self._command()

    def _on_key_activate(self, _event: tk.Event) -> str:
        if self._command is not None:
            self._command()
        return "break"


class HudIconButton(HudPillButton):
    """Square 28x28px+ accessible icon-only button with crisp vector glyph."""

    def __init__(
        self,
        master: tk.Misc,
        icon: str,
        command: Callable[[], None] | None = None,
        *,
        icon_size: int = 15,
        bg_parent: str = BG_HOUSING,
        fill: str = BG_HOUSING,
        hover_fill: str = BG_HOVER,
        fg: str = INK_SECONDARY,
        outline: str = BG_HOUSING,
        active: bool = False,
        active_fill: str = BG_ELEVATED,
        active_fg: str = SIGNAL_G1,
        tooltip: str = "",
    ) -> None:
        super().__init__(
            master,
            text="",
            command=command,
            icon=icon,
            icon_size=icon_size,
            bg_parent=bg_parent,
            fill=fill,
            hover_fill=hover_fill,
            fg=fg,
            outline=outline,
            active=active,
            active_fill=active_fill,
            active_fg=active_fg,
            radius=7,
            pad_x=6,
            min_height=28,
            min_width=28,
            tooltip=tooltip,
        )
