"""Frameless dark Ghost HUD desktop UI with supersampled controls and WCAG 2.2 AA polish."""

from __future__ import annotations

from collections.abc import Callable
import ctypes
from pathlib import Path
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from . import practice
from .engine import TranslationEngine
from .desktop_speech import DesktopSpeech
from .speech import azure_available, warm_azure
from .speech_config import RATES, load_rate, save_rate
from .cache import TranslationResult
from .config import AppConfig
from .prompts import detect_direction, parse_gear2_output
from .ui_kit import (
    BG_CODE,
    BG_ELEVATED,
    BG_HOUSING,
    BG_HOVER,
    BG_SHEET,
    BORDER_CONTROL,
    BORDER_SUBTLE,
    CODE_INK,
    FOCUS_RING,
    INK_PRIMARY,
    INK_SECONDARY,
    INK_SUBTLE,
    REGISTER_BARS,
    SIGNAL_EN2ZH,
    SIGNAL_G1,
    SIGNAL_G1_INK,
    SIGNAL_G2,
    SIGNAL_G2_INK,
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    HudIconButton,
    HudPillButton,
    render_rounded_pill,
)
from .win32_integration import (
    CaptureResult,
    apply_win11_rounded_dark_window,
    capture_selected_text_detailed,
    get_cursor_clamped_position,
    get_cursor_pos,
    get_foreground_window_hwnd,
    parse_hotkey,
    set_clipboard_text_win32,
)

HUD_WIDTH = 564
HUD_MIN_HEIGHT = 230
HUD_MAX_HEIGHT = 700
HUD_MAX_HEIGHT_TUTOR = 900

TUTOR_QUICK_ASKS: tuple[tuple[str, str], ...] = (
    ("大白话讲透", "用大白话把这句话的意思和逻辑讲透。"),
    ("修饰关系", "这句话里最容易看错的修饰关系是哪个？为什么？"),
    ("同结构例句", "模仿这句的句型结构，给我两个技术场景下的例句并附中文。"),
)

_MD_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)$")
_MD_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?$")
_MD_HR_RE = re.compile(r"^[ \t]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_MD_QUOTE_RE = re.compile(r"^[ \t]{0,3}> ?(.*)$")
_MD_LIST_RE = re.compile(r"^([ \t]*)([-*+]|\d+\.)[ \t]+(.*)$")
_MD_TASK_RE = re.compile(r"^\[([ xX])\][ \t]+(.*)$")
_MD_ALERT_RE = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*$", re.IGNORECASE)
_MD_INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|\*(?!\s)[^*\n]+?(?<!\s)\*|\[[^\]\n]+\]\([^)\n]+\))"
)


class GhostHudApp:
    """Tray-hosted floating translation HUD with single-threaded Tk queue dispatch."""

    def __init__(
        self,
        config: AppConfig,
        engine: TranslationEngine,
        icon_path: Path | None = None,
        on_exit_request: Callable[[], None] | None = None,
        on_open_workbench: Callable[[], None] | None = None,
        on_open_materials: Callable[[], None] | None = None,
    ) -> None:
        self.config = config
        self.engine = engine
        self.icon_path = icon_path
        self.on_exit_request = on_exit_request
        self.on_open_workbench = on_open_workbench
        self.on_open_materials = on_open_materials

        self._ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._speech = DesktopSpeech(self._ui_queue)
        self._speech_provider = "local"
        self._speech_rate = load_rate() or 1
        self._rate_timer = None
        self._editor_snapshot = ""
        self._visible = False
        self._pinned = False
        self._source_expanded = False
        self._shown_at = 0.0
        self._request_seq = 0
        self._seq_lock = threading.Lock()
        self._drag_origin: tuple[int, int] = (0, 0)

        self._current_source = ""
        self._current_direction = "auto"
        self._effective_direction = "zh2en"
        self._current_gear = 1
        self._markdown_rendered = True
        self._last_streaming_text = ""
        self._current_result: TranslationResult | None = None
        self._history_cursor = -1
        self._pending_anchor: tuple[int, int] | None = None
        try:
            self._selection_vk = parse_hotkey(config.hotkey_selection)[1]
        except ValueError:
            self._selection_vk = ord("Q")
        self._toast_after_id: str | None = None
        self._focus_after_id: str | None = None
        self._exit_after_id: str | None = None
        self._copy_reset_after_id: str | None = None
        self._badge_img = None

        # Reading Tutor (manual grammar breakdown + in-place context Q&A)
        self._tutor_visible = False
        self._tutor_seq = 0
        self._tutor_busy = False
        self._tutor_context_key = ""
        self._tutor_analysis = ""
        self._tutor_turns: list[dict[str, str]] = []
        self._tutor_pending: tuple[str, str, str] | None = None  # (kind, question, partial)

        self.root = tk.Tk()
        self._setup_window()
        self._build_widgets()
        self._bind_events()

    def _setup_window(self) -> None:
        self.root.title("TranslateCraft")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BORDER_CONTROL)
        if self.icon_path and self.icon_path.exists():
            try:
                self.root.iconbitmap(str(self.icon_path))
            except tk.TclError:
                pass
        self.root.withdraw()

        self.font_brand = tkfont.Font(family="Microsoft YaHei UI", size=10, weight="bold")
        self.font_ui = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.font_small = tkfont.Font(family="Microsoft YaHei UI", size=9)
        self.font_output = tkfont.Font(family="Microsoft YaHei UI", size=11)
        self.font_h1 = tkfont.Font(family="Microsoft YaHei UI", size=13, weight="bold")
        self.font_h2 = tkfont.Font(family="Microsoft YaHei UI", size=12, weight="bold")
        self.font_h3 = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
        self.font_bold = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
        self.font_italic = tkfont.Font(family="Microsoft YaHei UI", size=11, slant="italic")
        self.font_strike = tkfont.Font(family="Microsoft YaHei UI", size=11, overstrike=True)
        self.font_link = tkfont.Font(family="Microsoft YaHei UI", size=11, underline=True)
        self.font_mono = tkfont.Font(family="Consolas", size=9)
        self.font_code = tkfont.Font(family="Consolas", size=10)

    def _build_widgets(self) -> None:
        self.outer = tk.Frame(self.root, bg=BG_HOUSING, padx=16, pady=14)
        self.outer.pack(fill="both", expand=True, padx=1, pady=1)

        # --- Row 1: Top Instrument Header (Draggable) ---
        self.header = tk.Frame(self.outer, bg=BG_HOUSING, cursor="fleur")
        self.header.pack(fill="x", pady=(0, 10))

        self.brand_badge = tk.Canvas(
            self.header,
            width=26,
            height=26,
            bg=BG_HOUSING,
            highlightthickness=0,
            bd=0,
        )
        self._badge_img = render_rounded_pill(
            self.brand_badge,
            26,
            26,
            radius=7,
            fill=BG_ELEVATED,
            outline=SIGNAL_G1,
            outline_width=1,
        )
        self.brand_badge.create_image(0, 0, anchor="nw", image=self._badge_img)
        self.brand_badge.create_text(13, 13, text="TC", fill=SIGNAL_G1, font=self.font_mono)
        self.brand_badge.pack(side="left", padx=(0, 8))

        self.brand_lbl = tk.Label(
            self.header,
            text="TranslateCraft",
            bg=BG_HOUSING,
            fg=INK_PRIMARY,
            font=self.font_brand,
        )
        self.brand_lbl.pack(side="left")

        self.status_lbl = tk.Label(
            self.header,
            text="  ◌ 预热中...",
            bg=BG_HOUSING,
            fg=STATUS_WARN,
            font=self.font_small,
        )
        self.status_lbl.pack(side="left", padx=(6, 0))

        # Right icon actions (all >=28x28px WCAG AA targets with crisp vector icons)
        self.close_btn = HudIconButton(
            self.header,
            icon="close",
            command=self.hide,
            fg=INK_SECONDARY,
            tooltip="收起悬浮窗 (Esc)",
        )
        self.close_btn.pack(side="right", padx=(4, 0))

        self.pin_btn = HudIconButton(
            self.header,
            icon="pin",
            command=self._toggle_pin,
            fg=INK_SECONDARY,
            active_fg=SIGNAL_G1,
            tooltip="固定窗口，复制后不自动收起 (Ctrl+P)",
        )
        self.pin_btn.pack(side="right", padx=(4, 0))

        self.studio_btn = HudPillButton(
            self.header,
            text="工作台",
            icon="studio",
            command=self._open_workbench,
            font=self.font_small,
            bg_parent=BG_HOUSING,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=INK_SECONDARY,
            outline=BORDER_SUBTLE,
            pad_x=8,
            tooltip="打开本地 Web 翻译工作台",
        )
        self.studio_btn.pack(side="right", padx=(6, 2))

        self.dir_btn = HudPillButton(
            self.header,
            text="中 → 英",
            icon="swap",
            command=self._flip_direction,
            font=self.font_small,
            bg_parent=BG_HOUSING,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=SIGNAL_G1,
            outline=BORDER_CONTROL,
            pad_x=9,
            tooltip="切换翻译方向并重译 (Alt+D)",
        )
        self.dir_btn.pack(side="right", padx=(4, 0))

        # --- Row 2: Tactile Segmented Gear Shifter + Telemetry ---
        self.gear_bar = tk.Frame(self.outer, bg=BG_HOUSING)
        self.gear_bar.pack(fill="x", pady=(0, 10))

        self.shifter_shell = tk.Frame(
            self.gear_bar,
            bg=BG_SHEET,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            padx=3,
            pady=3,
        )
        self.shifter_shell.pack(side="left")

        self.gear1_pill = HudPillButton(
            self.shifter_shell,
            text="1档 · 极速直译",
            command=lambda: self._switch_gear(1),
            font=self.font_small,
            bg_parent=BG_SHEET,
            fill=BG_SHEET,
            hover_fill=BG_HOVER,
            fg=INK_SECONDARY,
            outline=BG_SHEET,
            active=True,
            active_fill=SIGNAL_G1,
            active_fg=SIGNAL_G1_INK,
            radius=6,
            pad_x=10,
        )
        self.gear1_pill.pack(side="left", padx=(0, 3))

        self.gear2_pill = HudPillButton(
            self.shifter_shell,
            text="2档 · 三版精修",
            icon="spark",
            icon_size=13,
            command=lambda: self._switch_gear(2),
            font=self.font_small,
            bg_parent=BG_SHEET,
            fill=BG_SHEET,
            hover_fill=BG_HOVER,
            fg=INK_SECONDARY,
            outline=BG_SHEET,
            active=False,
            active_fill=SIGNAL_G2,
            active_fg=SIGNAL_G2_INK,
            radius=6,
            pad_x=10,
        )
        self.gear2_pill.pack(side="left")

        self.retranslate_btn = HudIconButton(
            self.gear_bar,
            icon="refresh",
            command=self._force_retranslate,
            fg=INK_SECONDARY,
            tooltip="跳过缓存强制重译 (Ctrl+R)",
        )
        self.retranslate_btn.pack(side="right", padx=(4, 0))

        self.md_mode_btn = HudPillButton(
            self.gear_bar,
            text="MD 渲染",
            command=self._toggle_markdown_view,
            font=self.font_small,
            bg_parent=BG_HOUSING,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=SIGNAL_G1,
            outline=BORDER_SUBTLE,
            radius=6,
            pad_x=8,
            tooltip="切换 Markdown 渲染/源码视图 (Alt+M)",
        )
        self.md_mode_btn.pack(side="right", padx=(6, 0))

        self.tutor_btn = HudPillButton(
            self.gear_bar,
            text="解读",
            command=self._toggle_tutor,
            font=self.font_small,
            bg_parent=BG_HOUSING,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=SIGNAL_G2,
            outline=BORDER_SUBTLE,
            active=False,
            active_fill=SIGNAL_G2,
            active_fg=SIGNAL_G2_INK,
            radius=6,
            pad_x=8,
            tooltip="长难句语法拆解 + 就原文追问 AI (Alt+A)",
        )
        self.tutor_btn.pack(side="right", padx=(6, 0))

        self.meta_lbl = tk.Label(
            self.gear_bar,
            text="",
            bg=BG_HOUSING,
            fg=INK_SUBTLE,
            font=self.font_mono,
        )
        self.meta_lbl.pack(side="right", padx=(6, 0))

        # --- Row 3: Source Folio (Accent Strip + Compact Preview or Editable Box) ---
        self.source_card = tk.Frame(
            self.outer,
            bg=BG_SHEET,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
        )
        self.source_card.pack(fill="x", pady=(0, 10))

        self.source_accent = tk.Frame(self.source_card, bg=SIGNAL_G1, width=3)
        self.source_accent.pack(side="left", fill="y")

        self.source_inner = tk.Frame(self.source_card, bg=BG_SHEET, padx=11, pady=8)
        self.source_inner.pack(side="left", fill="both", expand=True)

        # Compact preview row
        self.source_preview_row = tk.Frame(self.source_inner, bg=BG_SHEET)
        self.source_preview_row.pack(fill="x")

        self.source_preview_lbl = tk.Label(
            self.source_preview_row,
            text="选中文本按 Alt+Q，或点击编辑输入待翻译内容",
            bg=BG_SHEET,
            fg=INK_SECONDARY,
            font=self.font_small,
            anchor="w",
            justify="left",
            wraplength=HUD_WIDTH - 138,
            cursor="hand2",
        )
        self.source_preview_lbl.pack(side="left", fill="x", expand=True)

        self.edit_source_btn = HudPillButton(
            self.source_preview_row,
            text="编辑",
            icon="edit",
            icon_size=13,
            command=self._toggle_source_expanded,
            font=self.font_small,
            bg_parent=BG_SHEET,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=INK_SECONDARY,
            outline=BORDER_SUBTLE,
            pad_x=8,
        )
        self.edit_source_btn.pack(side="right", padx=(8, 0))

        # Expanded editable composer
        self.source_input_frame = tk.Frame(self.source_inner, bg=BG_SHEET)
        self.source_box_border = tk.Frame(
            self.source_input_frame,
            bg=BG_HOUSING,
            highlightthickness=1,
            highlightbackground=BORDER_CONTROL,
            highlightcolor=FOCUS_RING,
            padx=8,
            pady=6,
        )
        self.source_box_border.pack(fill="x")

        self.source_text = tk.Text(
            self.source_box_border,
            height=3,
            bg=BG_HOUSING,
            fg=INK_PRIMARY,
            insertbackground=SIGNAL_G1,
            selectbackground="#1E40AF",
            relief="flat",
            font=self.font_ui,
            wrap="word",
            borderwidth=0,
            spacing1=2,
            spacing2=4,
            spacing3=2,
        )
        self.source_text.pack(fill="x", expand=True)

        self.input_action_row = tk.Frame(self.source_input_frame, bg=BG_SHEET)
        self.input_action_row.pack(fill="x", pady=(8, 0))

        self.char_count_lbl = tk.Label(
            self.input_action_row,
            text="0 字 · Enter 翻译 · Shift+Enter 换行",
            bg=BG_SHEET,
            fg=INK_SUBTLE,
            font=self.font_small,
        )
        self.char_count_lbl.pack(side="left")

        self.translate_btn = HudPillButton(
            self.input_action_row,
            text="翻译 ↵",
            command=self._submit_input_box,
            font=self.font_small,
            bg_parent=BG_SHEET,
            active=True,
            active_fill=SIGNAL_G1,
            active_fg=SIGNAL_G1_INK,
            radius=7,
            pad_x=12,
        )
        self.translate_btn.pack(side="right")

        # --- Row 4: Output Container (Gear 1 Sheet OR Gear 2 Register Folios) ---
        self.output_container = tk.Frame(self.outer, bg=BG_HOUSING)
        self.output_container.pack(fill="both", expand=True)

        # Gear 1 editorial output sheet
        self.gear1_frame = tk.Frame(
            self.output_container,
            bg=BG_SHEET,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            padx=14,
            pady=12,
        )
        self.gear1_text_wrap = tk.Frame(self.gear1_frame, bg=BG_SHEET)
        self.gear1_text_wrap.pack(fill="both", expand=True)

        self.gear1_scroll = tk.Scrollbar(
            self.gear1_text_wrap,
            orient="vertical",
            width=10,
            bg=BG_ELEVATED,
            troughcolor=BG_HOUSING,
            activebackground=BORDER_CONTROL,
            highlightthickness=0,
            bd=0,
        )
        self.gear1_text = tk.Text(
            self.gear1_text_wrap,
            height=3,
            bg=BG_SHEET,
            fg=INK_PRIMARY,
            relief="flat",
            font=self.font_output,
            wrap="word",
            borderwidth=0,
            selectbackground="#1E40AF",
            cursor="xterm",
            spacing1=3,
            spacing2=5,
            spacing3=4,
            yscrollcommand=self.gear1_scroll.set,
        )
        self.gear1_scroll.configure(command=self.gear1_text.yview)
        self._configure_markdown_tags(self.gear1_text)
        self.gear1_text.pack(side="left", fill="both", expand=True)
        self.gear1_text.configure(state="disabled")

        self.naming_row = tk.Frame(self.gear1_frame, bg=BG_SHEET)

        self.copy_g1_row = tk.Frame(self.gear1_frame, bg=BG_SHEET)
        self.copy_g1_row.pack(fill="x", pady=(10, 0))

        self.g1_model_lbl = tk.Label(
            self.copy_g1_row,
            text=self.config.gear1_model,
            bg=BG_SHEET,
            fg=INK_SUBTLE,
            font=self.font_mono,
        )
        self.g1_model_lbl.pack(side="left")

        self.copy_g1_btn = HudPillButton(
            self.copy_g1_row,
            text="复制译文 (Enter)",
            icon="copy",
            icon_size=14,
            command=self._copy_primary_and_maybe_close,
            font=self.font_small,
            bg_parent=BG_SHEET,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=INK_PRIMARY,
            outline=BORDER_CONTROL,
            pad_x=10,
        )
        self.copy_g1_btn.pack(side="right")

        # Gear 2 three register folio cards + note
        self.gear2_frame = tk.Frame(self.output_container, bg=BG_HOUSING)
        self._variant_cards: list[dict] = []
        for idx in range(1, 4):
            accent_color = REGISTER_BARS[idx - 1]
            card = tk.Frame(
                self.gear2_frame,
                bg=BG_SHEET,
                highlightthickness=1,
                highlightbackground=BORDER_SUBTLE,
                highlightcolor=FOCUS_RING,
                takefocus=1,
                cursor="hand2",
            )
            card.pack(fill="x", pady=(0, 7))

            stripe = tk.Frame(card, bg=accent_color, width=3)
            stripe.pack(side="left", fill="y")

            inner = tk.Frame(card, bg=BG_SHEET, padx=11, pady=8, cursor="hand2")
            inner.pack(side="left", fill="both", expand=True)

            hdr_row = tk.Frame(inner, bg=BG_SHEET, cursor="hand2")
            hdr_row.pack(fill="x")

            keycap = tk.Label(
                hdr_row,
                text=f" {idx} ",
                bg=BG_ELEVATED,
                fg=accent_color,
                font=self.font_mono,
                highlightthickness=1,
                highlightbackground=BORDER_CONTROL,
            )
            keycap.pack(side="left", padx=(0, 7))

            hdr = tk.Label(
                hdr_row,
                text="等待精修...",
                bg=BG_SHEET,
                fg=INK_SECONDARY,
                font=self.font_small,
                anchor="w",
                cursor="hand2",
            )
            hdr.pack(side="left", fill="x", expand=True)

            hint = tk.Label(
                hdr_row,
                text=f"按 {idx} 复制",
                bg=BG_SHEET,
                fg=INK_SUBTLE,
                font=self.font_small,
                cursor="hand2",
            )
            hint.pack(side="right")

            body = tk.Text(
                inner,
                height=2,
                bg=BG_SHEET,
                fg=INK_PRIMARY,
                relief="flat",
                font=self.font_ui,
                wrap="word",
                borderwidth=0,
                highlightthickness=0,
                cursor="hand2",
                spacing1=2,
                spacing2=4,
                spacing3=2,
            )
            self._configure_markdown_tags(body)
            body.configure(state="disabled")
            body.pack(fill="x", pady=(5, 0))

            self._variant_cards.append(
                {
                    "index": idx,
                    "card": card,
                    "inner": inner,
                    "hdr_row": hdr_row,
                    "hdr": hdr,
                    "hint": hint,
                    "body": body,
                }
            )

        self.note_card = tk.Frame(
            self.gear2_frame,
            bg="#121722",
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
        )
        self.note_card.pack(fill="x", pady=(1, 0))
        tk.Frame(self.note_card, bg=BORDER_CONTROL, width=3).pack(side="left", fill="y")
        self.note_lbl = tk.Label(
            self.note_card,
            text="",
            bg="#121722",
            fg=INK_SECONDARY,
            font=self.font_small,
            anchor="w",
            justify="left",
            wraplength=HUD_WIDTH - 76,
            padx=10,
            pady=7,
        )
        self.note_lbl.pack(side="left", fill="x", expand=True)

        # --- Row 4b: Reading Tutor Panel (hidden until Alt+A / 解读) ---
        self._build_tutor_panel()

        bar = tk.Frame(self.outer, bg=BG_HOUSING)
        bar.pack(fill="x", pady=(8, 0))

        def control(text, command, tooltip, parent=bar):
            button = HudPillButton(parent, text=text, command=command, tooltip=tooltip,
                                   font=self.font_small, pad_x=8)
            button.pack(side="left", padx=(0, 5))
            return button

        control("读原文", lambda: self._speak(False), "朗读当前原文")
        control("读译文", lambda: self._speak(True), "朗读译文，精修时读第一版")
        control("停止", self._stop_speech, "停止朗读")
        self.rate_btn = control(f"{self._speech_rate:g}×", self._cycle_rate, "切换语速并同步到工作台和扩展")
        self.voice_btn = control("本机", self._cycle_provider, "切换到 Azure 后，朗读文本会发送到微软云端")
        self.practice_btn = control("跟读", self._toggle_practice, "展开双语跟读和听力循环")
        self.collect_btn = control("收藏", self._toggle_collect, "收藏到工作台个人材料库")
        self.collect_bar = tk.Frame(self.outer, bg=BG_HOUSING)
        self._collect_version = 0
        self._collecting = False
        self.collect_version_btn = control("第 1 版", self._cycle_collect_version, "切换要收藏的译文版本",
                                           self.collect_bar)
        self.collect_version_btn.pack_forget()
        for kind, name in (("word", "生词本"), ("sentence", "例句本"), ("expression", "表达库")):
            control(name, lambda k=kind: self._collect(k), "优先收录选中的英文，否则收录当前英文和对应中文",
                    self.collect_bar)
        if self.on_open_materials:
            control("打开材料库", lambda: threading.Thread(target=self.on_open_materials, daemon=True).start(),
                    "在工作台中管理个人材料", self.collect_bar)
        self.collect_note = tk.Label(self.collect_bar, bg=BG_HOUSING, fg=INK_SECONDARY, font=self.font_small, wraplength=140,
                                     text="优先收录英文选区")
        self.collect_note.pack(side="left")
        self.speech_label = tk.Label(bar, bg=BG_HOUSING, fg=INK_SECONDARY,
                                     font=self.font_small, wraplength=135, justify="left")
        self.speech_label.pack(side="left", fill="x", expand=True)
        self.practice_bar = tk.Frame(self.outer, bg=BG_HOUSING)
        self.practice_options = {}
        self._resume_offer = None
        self._practice_buttons = {}
        self._training = False

        def option(key, choices, tooltip):
            def cycle():
                self._stop_speech()
                value = self.practice_options[key]
                keys = list(choices)
                value = keys[(keys.index(value) + 1) % len(keys)]
                self.practice_options[key] = value
                button.configure_state(text=choices[value])
                self._refresh_practice({key: value})

            self.practice_options[key] = next(iter(choices))
            button = control(next(iter(choices.values())), cycle, tooltip, self.practice_bar)
            self._practice_buttons[key] = (button, choices)
            return button

        self.order_btn = option("order", {"both": "原文→译文", "reverse": "译文→原文",
                                           "source": "只听原文", "target": "只听译文"}, "循环切换训练顺序")
        self.rounds_btn = option("rounds", {n: f"{n} 轮" for n in (2, 3, 5, 1)}, "切换训练轮数")
        self.gap_btn = option("gap", {"auto": "自动留白", 0: "不留白", 2: "留白 2 秒",
                                      4: "留白 4 秒", 6: "留白 6 秒"}, "自动留白约等于每段时长，限制在 2 至 20 秒")
        self.train_btn = control("开始训练", self._start_practice, "按当前顺序循环播放，不录音", self.practice_bar)
        self.resume_btn = control("继续", lambda: self._start_practice(True), "从未完成的原文或译文继续", self.practice_bar)
        self.resume_btn.pack_forget()
        self.gap_controls = tk.Frame(self.practice_bar, bg=BG_HOUSING)
        self.pause_gap_btn = control("暂停", self._speech.pause_gap, "暂停或继续跟读留白", self.gap_controls)
        self.skip_gap_btn = control("跳过", self._speech.skip_gap, "跳过本次跟读留白", self.gap_controls)

        # --- Row 5: Accessible Footer Bar ---
        self.footer = tk.Frame(self.outer, bg=BG_HOUSING)
        self.footer.pack(fill="x", pady=(10, 0))
        self.footer_lbl = tk.Label(
            self.footer,
            text="Enter 复制关闭 · Tab 换档 · Ctrl+R 重译 · Alt+←/→ 历史 · Esc 收起",
            bg=BG_HOUSING,
            fg=INK_SUBTLE,
            font=self.font_small,
            anchor="w",
        )
        self.footer_lbl.pack(side="left")

        self.toast_lbl = tk.Label(
            self.footer,
            text="",
            bg=BG_HOUSING,
            fg=STATUS_OK,
            font=self.font_small,
            anchor="e",
        )
        self.toast_lbl.pack(side="right")

        self._show_gear1_panel()

    def _stop_speech(self):
        self._speech.stop()
        self._training = False
        self.gap_controls.pack_forget()
        self.speech_label.configure(text="")
        self._refresh_practice()

    def _toggle_collect(self):
        if self.collect_bar.winfo_manager():
            self.collect_bar.pack_forget()
        else:
            self.collect_bar.pack(fill="x", pady=(6, 0), before=self.footer)
        self.collect_btn.configure_state(active=bool(self.collect_bar.winfo_manager()))
        self._apply_dwm_and_position(reposition=False)

    def _cycle_collect_version(self):
        res = self._current_result
        if res and res.variants:
            self._collect_version = (self._collect_version + 1) % len(res.variants)
            self.collect_version_btn.configure_state(text=f"第 {self._collect_version + 1} 版")

    def _collection_pair(self) -> tuple[str, str]:
        source, target = self._tutor_context()
        res = self._current_result
        matches = res is not None and source == res.source_text.strip()
        direction = res.direction if matches else detect_direction(source, override=self._current_direction)
        if matches and res.variants:
            target = str(res.variants[self._collect_version]["text"])
        english, chinese = (source, target) if direction == "en2zh" else (target, source)
        selection = self.source_text if direction == "en2zh" and self._source_expanded else None
        if matches and direction == "zh2en" and res.gear == 1:
            selection = self.gear1_text
        if selection is not None and selection.tag_ranges("sel"):
            excerpt = selection.get("sel.first", "sel.last").strip()
            if excerpt and excerpt != english:
                return excerpt, ""
        return english, chinese

    def _collect(self, kind):
        if self._collecting:
            return
        store = self.engine.store
        if not store or not store.db_path:
            self.collect_note.configure(text="临时模式无法收藏", fg=STATUS_WARN)
            return
        english, chinese = self._collection_pair()
        if not english:
            self.collect_note.configure(text="请先输入或译出英文", fg=STATUS_WARN)
            return
        self._collecting = True
        self.collect_note.configure(text="正在收藏…", fg=INK_SECONDARY)

        def worker():
            try:
                created = store.collect_material(dict(kind=kind, english=english, chinese=chinese), "hud")
                feedback = ("已收藏" if created else "已有条目，已保留", STATUS_OK)
            except ValueError as exc:
                feedback = (str(exc), STATUS_WARN)
            except (OSError, sqlite3.Error):
                feedback = ("保存失败，请重试", STATUS_WARN)
            self._ui_queue.put(("collected", feedback))

        threading.Thread(target=worker, name="tc-collect", daemon=True).start()

    def _practice_material(self):
        source, target = self._tutor_context()
        direction = self._effective_direction if source == self._current_source else detect_direction(source, override="auto")
        lang = "zh-CN" if direction == "zh2en" else "en-US"
        return source, target, lang, practice.material_id(lang, source, target)

    def _refresh_practice(self, patch=None):
        self._resume_offer = None
        if self._training or not self.practice_bar.winfo_manager():
            return 0
        key = self._practice_material()[-1]
        self.resume_btn.pack_forget()
        try:
            data = practice.exchange({"key": key, **({"prefs": patch} if patch else {})})
        except (OSError, sqlite3.Error, ValueError):
            self.speech_label.configure(text="训练记录不可用")
            return 0
        for name, value in data["prefs"].items():
            if value != self.practice_options[name]:
                self.practice_options[name] = value
                button, choices = self._practice_buttons[name]
                button.configure_state(text=choices[value])
        saved = data["progress"]
        if saved and all(saved[name] == self.practice_options[name] for name in ("order", "rounds")):
            done = saved["done"]
            total = practice.total(saved["order"], saved["rounds"])
            if 0 < done < total:
                self._resume_offer = (key, data["session"], done, saved["order"], saved["rounds"])
                self.resume_btn.configure_state(text=f"继续 {done}/{total}")
                self.resume_btn.pack(side="left")
                return done
        return 0

    def _toggle_practice(self):
        if self.practice_bar.winfo_manager():
            self._stop_speech()
            self.practice_bar.pack_forget()
        else:
            self.practice_bar.pack(fill="x", pady=(6, 0), before=self.footer)
            self._refresh_practice()
        self.practice_btn.configure_state(active=bool(self.practice_bar.winfo_manager()))
        self._apply_dwm_and_position(reposition=False)

    def _start_practice(self, resume=False):
        offered = self._resume_offer
        self._refresh_rate()
        self._stop_speech()
        source, target, lang, key = self._practice_material()
        if not source:
            self.speech_label.configure(text="请先输入原文")
            return
        if not target and self.practice_options["order"] != "source":
            self.speech_label.configure(text="请先翻译或选只听原文")
            return
        # _stop_speech refreshed the visible offer. Do not silently substitute
        # another window's run, even when the displayed count is identical.
        if resume and (not offered or offered != self._resume_offer or offered[0] != key):
            self.speech_label.configure(text="训练进度已更新，请核对后继续")
            return
        offset = offered[2] if resume else 0
        options = self.practice_options.copy()
        checkpoint = practice.desktop_checkpoint(
            key, options, offset, offered[1] if resume else None,
            lambda: self._ui_queue.put(("practice_error", None)))
        self.resume_btn.pack_forget()
        self._training = True
        self._speech.practice(source, target, lang, self._speech_provider, self._speech_rate,
                              offset=offset, checkpoint=checkpoint, **options)

    def _refresh_rate(self):
        rate = load_rate()
        if rate and rate != self._speech_rate:
            self._speech_rate = rate
            self.rate_btn.configure_state(text=f"{rate:g}×")

    def _cycle_rate(self):
        self._stop_speech()
        self._refresh_rate()
        self._speech_rate = RATES[(RATES.index(self._speech_rate) + 1) % len(RATES)]
        self.rate_btn.configure_state(text=f"{self._speech_rate}×")
        try:
            save_rate(self._speech_rate)
        except OSError:
            self.speech_label.configure(text="语速未能同步到本机")

    def _cycle_provider(self):
        self._stop_speech()
        if self._speech_provider == "local":
            if not azure_available():
                self.speech_label.configure(text="请先配置 Azure 语音")
                return
            self._speech_provider = "azure"
            warm_azure()
            self.speech_label.configure(text="云端朗读将预取下一段")
        else:
            self._speech_provider = "local"
        self.voice_btn.configure_state(text="Azure 云端" if self._speech_provider == "azure" else "本机")

    def _speak(self, translated):
        self._refresh_rate()
        self._stop_speech()
        source, target = self._tutor_context()
        text = target if translated else source
        if not text:
            self.speech_label.configure(text="请先翻译当前原文" if translated else "请先输入原文")
            return
        direction = self._effective_direction
        if source != self._current_source:
            direction = detect_direction(source, override="auto")
        lang = "zh-CN" if (direction == "zh2en") != translated else "en-US"
        self._speech.start(text, lang, self._speech_provider, self._speech_rate)

    def _build_tutor_panel(self) -> None:
        self.tutor_frame = tk.Frame(
            self.outer,
            bg=BG_SHEET,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
        )
        tk.Frame(self.tutor_frame, bg=SIGNAL_G2, width=3).pack(side="left", fill="y")
        inner = tk.Frame(self.tutor_frame, bg=BG_SHEET, padx=11, pady=8)
        inner.pack(side="left", fill="both", expand=True)

        hdr = tk.Frame(inner, bg=BG_SHEET)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text="长难句解读 · 追问",
            bg=BG_SHEET,
            fg=SIGNAL_G2,
            font=self.font_small,
        ).pack(side="left")
        self.tutor_close_btn = HudIconButton(
            hdr,
            icon="close",
            command=self._hide_tutor_panel,
            bg_parent=BG_SHEET,
            fill=BG_SHEET,
            outline=BG_SHEET,
            fg=INK_SECONDARY,
            tooltip="收起解读面板 (Alt+A)",
        )
        self.tutor_close_btn.pack(side="right")
        self.tutor_reanalyze_btn = HudPillButton(
            hdr,
            text="重新拆解",
            command=lambda: self._start_tutor_analyze(bypass_cache=True),
            font=self.font_small,
            bg_parent=BG_SHEET,
            fill=BG_ELEVATED,
            hover_fill=BG_HOVER,
            fg=INK_SECONDARY,
            outline=BORDER_SUBTLE,
            radius=6,
            pad_x=7,
        )
        self.tutor_reanalyze_btn.pack(side="right", padx=(0, 4))
        self.tutor_meta_lbl = tk.Label(hdr, text="", bg=BG_SHEET, fg=INK_SUBTLE, font=self.font_mono)
        self.tutor_meta_lbl.pack(side="right", padx=(0, 6))

        wrap = tk.Frame(inner, bg=BG_SHEET)
        wrap.pack(fill="both", expand=True, pady=(6, 0))
        self.tutor_scroll = tk.Scrollbar(
            wrap,
            orient="vertical",
            width=10,
            bg=BG_ELEVATED,
            troughcolor=BG_HOUSING,
            activebackground=BORDER_CONTROL,
            highlightthickness=0,
            bd=0,
        )
        self.tutor_text = tk.Text(
            wrap,
            height=3,
            bg=BG_SHEET,
            fg=INK_PRIMARY,
            relief="flat",
            font=self.font_ui,
            wrap="word",
            borderwidth=0,
            highlightthickness=0,
            selectbackground="#1E40AF",
            cursor="xterm",
            spacing1=2,
            spacing2=4,
            spacing3=3,
            yscrollcommand=self.tutor_scroll.set,
        )
        self.tutor_scroll.configure(command=self.tutor_text.yview)
        self._configure_markdown_tags(self.tutor_text)
        self.tutor_text.pack(side="left", fill="both", expand=True)
        self.tutor_text.configure(state="disabled")

        chips = tk.Frame(inner, bg=BG_SHEET)
        chips.pack(fill="x", pady=(8, 0))
        for label, question in TUTOR_QUICK_ASKS:
            HudPillButton(
                chips,
                text=label,
                command=lambda q=question: self._start_tutor_ask(q),
                font=self.font_small,
                bg_parent=BG_SHEET,
                fill=BG_ELEVATED,
                hover_fill=BG_HOVER,
                fg=INK_SECONDARY,
                outline=BORDER_SUBTLE,
                radius=6,
                pad_x=8,
            ).pack(side="left", padx=(0, 6))

        ask_row = tk.Frame(inner, bg=BG_SHEET)
        ask_row.pack(fill="x", pady=(8, 0))
        entry_border = tk.Frame(
            ask_row,
            bg=BG_HOUSING,
            highlightthickness=1,
            highlightbackground=BORDER_CONTROL,
            highlightcolor=FOCUS_RING,
            padx=8,
            pady=5,
        )
        entry_border.pack(side="left", fill="x", expand=True)
        self.tutor_entry = tk.Entry(
            entry_border,
            bg=BG_HOUSING,
            fg=INK_PRIMARY,
            insertbackground=SIGNAL_G2,
            selectbackground="#1E40AF",
            relief="flat",
            font=self.font_ui,
            borderwidth=0,
        )
        self.tutor_entry.pack(fill="x")
        self.tutor_ask_btn = HudPillButton(
            ask_row,
            text="提问 ↵",
            command=lambda: self._start_tutor_ask(self.tutor_entry.get()),
            font=self.font_small,
            bg_parent=BG_SHEET,
            active=True,
            active_fill=SIGNAL_G2,
            active_fg=SIGNAL_G2_INK,
            radius=7,
            pad_x=12,
        )
        self.tutor_ask_btn.pack(side="right", padx=(8, 0))

    def _bind_events(self) -> None:
        for widget in (self.header, self.brand_badge, self.brand_lbl, self.status_lbl, self.meta_lbl):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)

        self.source_preview_lbl.bind("<Button-1>", lambda _e: self._toggle_source_expanded())
        self.source_text.bind("<KeyRelease>", self._on_source_modified)

        for info in self._variant_cards:
            idx = info["index"]
            card = info["card"]
            hover_targets = (info["inner"], info["hdr_row"], info["hdr"], info["hint"], info["body"])

            def _set_card_bg(bg: str, c: tk.Frame = card, targets: tuple = hover_targets) -> None:
                c.configure(bg=bg)
                for w in targets:
                    w.configure(bg=bg)

            for w in (card, *hover_targets):
                w.bind("<Button-1>", lambda _e, i=idx: self._copy_variant(i))
                w.bind("<Enter>", lambda _e, fn=_set_card_bg: fn(BG_HOVER))
                w.bind("<Leave>", lambda _e, fn=_set_card_bg: fn(BG_SHEET))
            card.bind("<FocusIn>", lambda _e, c=card: c.configure(highlightthickness=2, highlightbackground=FOCUS_RING))
            card.bind("<FocusOut>", lambda _e, c=card: c.configure(highlightthickness=1, highlightbackground=BORDER_SUBTLE))
            card.bind("<Return>", lambda _e, i=idx: (self._copy_variant(i), "break")[1])
            card.bind("<space>", lambda _e, i=idx: (self._copy_variant(i), "break")[1])

        self.root.bind("<Escape>", lambda _e: self.hide())
        self.root.bind("<Tab>", self._on_tab_key)
        self.root.bind("<Return>", self._on_return_key)
        self.root.bind("<Control-e>", lambda _e: self._toggle_source_expanded())
        self.root.bind("<Control-E>", lambda _e: self._toggle_source_expanded())
        self.root.bind("<Alt-d>", lambda _e: self._flip_direction())
        self.root.bind("<Alt-D>", lambda _e: self._flip_direction())
        self.root.bind("<Alt-m>", lambda _e: self._toggle_markdown_view())
        self.root.bind("<Alt-M>", lambda _e: self._toggle_markdown_view())
        self.root.bind("<Control-r>", lambda _e: self._force_retranslate())
        self.root.bind("<Control-R>", lambda _e: self._force_retranslate())
        self.root.bind("<Control-p>", lambda _e: (self._toggle_pin(), "break")[1])
        self.root.bind("<Control-P>", lambda _e: (self._toggle_pin(), "break")[1])
        self.gear1_text.bind(
            "<MouseWheel>",
            lambda e: (self.gear1_text.yview_scroll(int(-1 * (e.delta / 120)), "units"), "break")[1],
        )
        self.root.bind("<Alt-Left>", lambda _e: self._step_history(1))
        self.root.bind("<Alt-Right>", lambda _e: self._step_history(-1))
        self.root.bind("<Alt-a>", lambda _e: (self._toggle_tutor(), "break")[1])
        self.root.bind("<Alt-A>", lambda _e: (self._toggle_tutor(), "break")[1])
        self.tutor_entry.bind("<Return>", lambda _e: (self._start_tutor_ask(self.tutor_entry.get()), "break")[1])
        self.tutor_entry.bind("<Tab>", lambda _e: "break")
        self.tutor_text.bind(
            "<MouseWheel>",
            lambda e: (self.tutor_text.yview_scroll(int(-1 * (e.delta / 120)), "units"), "break")[1],
        )
        for num in ("1", "2", "3"):
            self.root.bind(num, self._on_number_key)

        self.source_text.bind("<Return>", self._on_source_return)
        self.source_text.bind("<Shift-Return>", lambda _e: None)
        self.source_text.bind("<Control-Return>", lambda _e: (self._submit_input_box(), "break")[1])
        self.source_text.bind("<Tab>", self._on_tab_key)

        self.root.bind("<FocusOut>", self._on_focus_out)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)

    # --- Thread-safe UI Queue API ---

    def post_status(self, state: str, detail: str) -> None:
        self._ui_queue.put(("status", (state, detail)))

    def post_selection_hotkey(self) -> None:
        # Snapshot foreground HWND & mouse position IMMEDIATELY on the hotkey thread
        target_hwnd = get_foreground_window_hwnd()
        cursor_pos = get_cursor_pos()
        self._ui_queue.put(("hotkey_selection", (target_hwnd, cursor_pos)))

    def post_input_hotkey(self) -> None:
        self._ui_queue.put(("hotkey_input", get_cursor_pos()))

    def post_warning(self, message: str) -> None:
        self._ui_queue.put(("warning", message))

    def post_quit(self) -> None:
        self._ui_queue.put(("quit", None))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                self._handle_queue_event(kind, payload)
                if kind == "quit":
                    return
        except queue.Empty:
            pass
        self.root.after(16, self._poll_queue)

    def _handle_queue_event(self, kind: str, payload: object) -> None:
        if kind == "collected":
            self._collecting = False
            message, color = payload
            self.collect_note.configure(text=message, fg=color)
        elif kind == "practice_error":
            self._show_toast("训练进度未保存", color=STATUS_WARN)
        elif kind in ("speech", "speech_gap", "speech_end"):
            token, message, *extra = payload
            if token == self._speech.generation:
                if kind == "speech_gap":
                    self.pause_gap_btn.configure_state(text="继续" if extra[0] else "暂停")
                    self.gap_controls.pack(side="left")
                else:
                    self.gap_controls.pack_forget()
                self.speech_label.configure(text=message)
                if kind == "speech_end":
                    self._training = False
                    self._refresh_practice()
                if self._visible:
                    self._apply_dwm_and_position(reposition=False)
        elif kind == "status":
            state, detail = payload  # type: ignore[misc]
            self._render_status(str(state), str(detail))
        elif kind == "hotkey_selection":
            target_hwnd, cursor_pos = payload if isinstance(payload, tuple) else (0, None)
            self._handle_selection_trigger(int(target_hwnd), cursor_pos)
        elif kind == "hotkey_input":
            self._pending_anchor = payload if isinstance(payload, tuple) else None
            self._open_input_hud()
        elif kind == "warning":
            self._open_input_hud(prefill_warning=str(payload))
        elif kind == "delta":
            req_id, gear, text = payload  # type: ignore[misc]
            if req_id == self._current_seq():
                self._render_streaming_delta(int(gear), str(text))
        elif kind == "result":
            req_id, res = payload  # type: ignore[misc]
            if req_id == self._current_seq():
                self._render_result(res)  # type: ignore[arg-type]
        elif kind == "error":
            req_id, msg = payload  # type: ignore[misc]
            if req_id == self._current_seq():
                self._render_error(str(msg))
        elif kind == "tutor_delta":
            seq, text = payload  # type: ignore[misc]
            if seq == self._tutor_seq and self._tutor_pending is not None:
                kind_, question, _old = self._tutor_pending
                self._tutor_pending = (kind_, question, str(text))
                self._render_tutor(scroll_end=True)
        elif kind == "tutor_done":
            seq, mode, question, text, meta = payload  # type: ignore[misc]
            if seq == self._tutor_seq:
                self._finish_tutor(str(mode), str(question), str(text), str(meta))
        elif kind == "tutor_error":
            seq, msg = payload  # type: ignore[misc]
            if seq == self._tutor_seq:
                self._finish_tutor("error", "", str(msg), "▲ 错误")
        elif kind == "quit":
            self._quit_immediately()

    # --- Window Lifecycle & Positioning ---

    def _apply_dwm_and_position(self, reposition: bool) -> None:
        self.root.update_idletasks()
        max_h = HUD_MAX_HEIGHT
        if self._tutor_visible:
            max_h = min(HUD_MAX_HEIGHT_TUTOR, max(HUD_MAX_HEIGHT, self.root.winfo_screenheight() - 80))
        req_h = min(max_h, max(HUD_MIN_HEIGHT, self.outer.winfo_reqheight() + 4))
        if reposition:
            x, y = get_cursor_clamped_position(HUD_WIDTH, req_h, anchor=self._pending_anchor)
            self._pending_anchor = None
            self.root.geometry(f"{HUD_WIDTH}x{req_h}+{x}+{y}")
        else:
            x = self.root.winfo_x()
            y = self.root.winfo_y()
            self.root.geometry(f"{HUD_WIDTH}x{req_h}+{x}+{y}")

        hwnd = self.root.winfo_id()
        parent_hwnd = ctypes.windll.user32.GetParent(hwnd)
        apply_win11_rounded_dark_window(parent_hwnd or hwnd)

    def _watch_rate(self):
        self._rate_timer = None
        if self._visible:
            self._refresh_rate()
            self._refresh_practice()
            self._rate_timer = self.root.after(2000, self._watch_rate)

    def show(self, focus_input: bool = False) -> None:
        reposition = not self._visible
        self._visible = True
        if self._rate_timer is None:
            self._watch_rate()
        self._shown_at = time.monotonic()
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self._apply_dwm_and_position(reposition=reposition)
        self.root.focus_force()
        if focus_input:
            self.source_text.focus_set()
        else:
            self.outer.focus_set()

    def hide(self) -> None:
        self._stop_speech()
        if self._rate_timer is not None:
            self.root.after_cancel(self._rate_timer)
            self._rate_timer = None
        self._visible = False
        if self._focus_after_id is not None:
            self.root.after_cancel(self._focus_after_id)
            self._focus_after_id = None
        self._cancel_pending()
        self._cancel_tutor()
        self.root.withdraw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        if not self._visible or self._pinned:
            return
        if self._focus_after_id is None:
            self._focus_after_id = self.root.after(80, self._check_focus_loss)

    def _check_focus_loss(self) -> None:
        self._focus_after_id = None
        if not self._visible or self._pinned:
            return
        if time.monotonic() - self._shown_at < 0.45:
            return
        if self.root.focus_displayof() is None:
            self.hide()

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag(self, event: tk.Event) -> None:
        nx = event.x_root - self._drag_origin[0]
        ny = event.y_root - self._drag_origin[1]
        self.root.geometry(f"+{nx}+{ny}")

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        self.pin_btn.configure_state(
            icon="pin_active" if self._pinned else "pin",
            active=self._pinned,
        )
        self._update_footer_hint()
        self._show_toast("✓ 已固定窗口" if self._pinned else "已取消固定")

    def _update_footer_hint(self) -> None:
        if not hasattr(self, "footer_lbl"):
            return
        if self._current_gear == 2:
            hint = (
                "按 1/2/3 复制对应版本 · Tab 回1档 · Ctrl+P 取消固定"
                if self._pinned
                else "按 1/2/3 复制并收起 · Tab 回1档 · Ctrl+R 重译 · Esc 收起"
            )
        else:
            hint = (
                "Enter 复制译文 · Tab 升2档 · Ctrl+P 取消固定 · Alt+←/→ 历史"
                if self._pinned
                else "Enter 复制并收起 · Tab 升2档 · Ctrl+R 重译 · Alt+←/→ 历史 · Esc 收起"
            )
        self.footer_lbl.configure(text=hint)

    def _open_workbench(self) -> None:
        if self.on_open_workbench is not None:
            threading.Thread(target=self.on_open_workbench, name="tc-open-web", daemon=True).start()
            self._show_toast("✓ 已打开 Web 工作台")
        else:
            self._show_toast("Web 工作台未启用", color=STATUS_WARN)

    # --- Hotkey & Translation Flow ---

    def _handle_selection_trigger(
        self,
        target_hwnd: int = 0,
        cursor_pos: tuple[int, int] | None = None,
    ) -> None:
        def _capture_worker() -> None:
            result = capture_selected_text_detailed(
                trigger_vk=self._selection_vk,
                target_hwnd=target_hwnd or None,
                cursor_pos=cursor_pos,
                restore_clipboard=True,
            )
            self.root.after(0, lambda: self._on_selection_captured(result, cursor_pos))

        threading.Thread(target=_capture_worker, name="tc-capture", daemon=True).start()

    def _on_selection_captured(
        self,
        captured: CaptureResult,
        cursor_pos: tuple[int, int] | None = None,
    ) -> None:
        self._pending_anchor = cursor_pos
        if not captured.text:
            self._open_input_hud(prefill_warning="未检测到选中文本或剪贴板内容，请直接输入后按 Enter")
            return
        self._current_direction = "auto"
        self._set_source_expanded(False)
        self._start_translation(captured.text, gear=1, focus_input=False)
        if captured.source == "clipboard":
            self._show_toast("未检测到新选区，已回退翻译剪贴板", color=STATUS_WARN)

    def _open_input_hud(self, prefill_warning: str = "") -> None:
        self._stop_speech()
        self._current_result = None
        self._current_direction = "auto"
        self._set_source_expanded(True)
        self.source_text.delete("1.0", "end")
        if self._current_source and not prefill_warning:
            self.source_text.insert("1.0", self._current_source)
            self.source_text.tag_add("sel", "1.0", "end")
        self._on_source_modified()
        self._show_gear1_panel()
        self._set_gear1_text(prefill_warning or "输入中英文片段或代码注释，按 Enter 极速互译；Tab 切换 2 档三版精修。")
        self.meta_lbl.configure(text="")
        self.show(focus_input=True)

    def _set_source_expanded(self, expanded: bool) -> None:
        self._source_expanded = expanded
        if expanded:
            self.source_preview_row.pack_forget()
            self.source_input_frame.pack(fill="x")
            self._on_source_modified()
        else:
            self.source_input_frame.pack_forget()
            self.source_preview_row.pack(fill="x")

    def _toggle_source_expanded(self) -> str:
        new_state = not self._source_expanded
        self._set_source_expanded(new_state)
        if new_state:
            self.source_text.delete("1.0", "end")
            self.source_text.insert("1.0", self._current_source)
            self._on_source_modified()
            self.source_text.focus_set()
        else:
            self.outer.focus_set()
        self._apply_dwm_and_position(reposition=False)
        return "break"

    def _on_source_modified(self, _event: tk.Event | None = None) -> None:
        raw = self.source_text.get("1.0", "end").strip()
        if raw != self._editor_snapshot:
            self._stop_speech()
            self._editor_snapshot = raw
        self.char_count_lbl.configure(text=f"{len(raw)} 字 · Enter 翻译 · Shift+Enter 换行")
        if raw:
            self._current_direction = "auto"
            self._effective_direction = detect_direction(raw, override="auto")
            self._update_direction_pill()

    def _submit_input_box(self) -> None:
        text = self.source_text.get("1.0", "end").strip()
        if not text:
            self._show_toast("请先输入待翻译文本", color=STATUS_WARN)
            return
        self._current_direction = "auto"
        self._start_translation(text, gear=self._current_gear, focus_input=False)
        self.outer.focus_set()

    def _next_seq(self) -> int:
        with self._seq_lock:
            self._request_seq += 1
            return self._request_seq

    def _current_seq(self) -> int:
        with self._seq_lock:
            return self._request_seq

    def _cancel_pending(self) -> None:
        with self._seq_lock:
            self._request_seq += 1

    def _switch_gear(self, target_gear: int) -> None:
        text = (
            self.source_text.get("1.0", "end").strip()
            if self._source_expanded
            else self._current_source
        )
        self._current_gear = target_gear
        if not text:
            if target_gear == 1:
                self._show_gear1_panel()
            else:
                self._show_gear2_panel()
            self._apply_dwm_and_position(reposition=False)
            return
        self._start_translation(text, gear=target_gear, focus_input=False)

    def _start_translation(
        self,
        text: str,
        gear: int,
        focus_input: bool = False,
        bypass_cache: bool = False,
    ) -> None:
        cleaned = text.strip()
        if not cleaned:
            return

        self._stop_speech()
        self._current_source = cleaned
        self._current_gear = gear
        self._current_result = None
        self._history_cursor = -1
        if cleaned != self._tutor_context_key:
            self._reset_tutor(collapse=True)
        self._effective_direction = detect_direction(cleaned, override=self._current_direction)
        self._update_direction_pill()

        preview = cleaned.replace("\n", " ↵ ")
        if len(preview) > 120:
            preview = preview[:117] + "..."
        self.source_preview_lbl.configure(text=preview)

        if gear == 1:
            self._show_gear1_panel()
            self._set_gear1_text("▍ 正在高速翻译...")
            self._render_naming_chips(())
            self.meta_lbl.configure(text="1档 · 响应中")
        else:
            self._show_gear2_panel()
            for info in self._variant_cards:
                info["hdr"].configure(text="正在生成语域变体...")
                self._insert_formatted_text(info["body"], "▍", max_lines=5)
            self.note_lbl.configure(text="措辞点拨：正在通过高阶模型生成多语气对照...")
            self.meta_lbl.configure(text="2档 · 精修中")

        self.show(focus_input=focus_input)
        req_id = self._next_seq()
        direction_override = self._current_direction

        def _worker() -> None:
            try:
                res = self.engine.translate(
                    cleaned,
                    gear=gear,
                    direction_override=direction_override,
                    on_delta=lambda partial: self._ui_queue.put(("delta", (req_id, gear, partial))),
                    is_cancelled=lambda: req_id != self._current_seq(),
                    bypass_cache=bypass_cache,
                )
                self._ui_queue.put(("result", (req_id, res)))
            except Exception as exc:
                self._ui_queue.put(("error", (req_id, str(exc))))

        threading.Thread(target=_worker, name=f"tc-req-{req_id}", daemon=True).start()

    # --- Rendering ---

    def _render_status(self, state: str, detail: str) -> None:
        if state == "ready":
            self.status_lbl.configure(text=f"  ● {detail}", fg=STATUS_OK)
        elif state == "warming":
            self.status_lbl.configure(text=f"  ◌ {detail}", fg=STATUS_WARN)
        elif state == "error":
            self.status_lbl.configure(text="  ▲ CLI 异常", fg=STATUS_ERR)
        else:
            self.status_lbl.configure(text=f"  ○ {detail}", fg=INK_SUBTLE)

    def _update_direction_pill(self) -> None:
        is_zh2en = self._effective_direction == "zh2en"
        arrow = "中→英" if is_zh2en else "英→中"
        label = f"自动 {arrow}" if self._current_direction == "auto" else f"手动 {arrow}"
        accent = SIGNAL_G1 if is_zh2en else SIGNAL_EN2ZH
        self.dir_btn.configure_state(text=label, fg=accent)
        self.source_accent.configure(bg=accent)

    def _show_gear1_panel(self) -> None:
        self.gear2_frame.pack_forget()
        self.gear1_frame.pack(fill="both", expand=True)
        self.gear1_pill.configure_state(active=True)
        self.gear2_pill.configure_state(active=False)
        self._update_footer_hint()

    def _show_gear2_panel(self) -> None:
        self.gear1_frame.pack_forget()
        self.gear2_frame.pack(fill="both", expand=True)
        self.gear1_pill.configure_state(active=False)
        self.gear2_pill.configure_state(active=True)
        self._update_footer_hint()

    def _configure_markdown_tags(self, widget: tk.Text) -> None:
        widget.tag_configure("h1", font=self.font_h1, foreground=INK_PRIMARY, spacing1=8, spacing3=4)
        widget.tag_configure("h2", font=self.font_h2, foreground=INK_PRIMARY, spacing1=7, spacing3=3)
        widget.tag_configure("h3", font=self.font_h3, foreground=SIGNAL_G1, spacing1=6, spacing3=2)
        widget.tag_configure("bold", font=self.font_bold, foreground=INK_PRIMARY)
        widget.tag_configure("italic", font=self.font_italic, foreground=INK_SECONDARY)
        widget.tag_configure("strike", font=self.font_strike, foreground=INK_SUBTLE)
        widget.tag_configure("code", font=self.font_code, background=BG_CODE, foreground=CODE_INK)
        widget.tag_configure(
            "code_block",
            font=self.font_mono,
            background=BG_HOUSING,
            foreground=INK_PRIMARY,
            lmargin1=12,
            lmargin2=12,
            rmargin=10,
            spacing1=1,
            spacing3=1,
        )
        widget.tag_configure(
            "code_lang",
            font=self.font_mono,
            background="#101520",
            foreground=INK_SUBTLE,
            lmargin1=12,
            lmargin2=12,
            spacing1=5,
            spacing3=2,
        )
        widget.tag_configure("quote_bar", font=self.font_bold, foreground=SIGNAL_G1, lmargin1=8, lmargin2=18)
        widget.tag_configure("quote", font=self.font_italic, foreground=INK_SECONDARY, lmargin1=8, lmargin2=18)
        widget.tag_configure("list_bullet", font=self.font_bold, foreground=SIGNAL_G1, lmargin1=8, lmargin2=22)
        widget.tag_configure("list_body", lmargin1=8, lmargin2=22)
        widget.tag_configure("task_done", font=self.font_bold, foreground=STATUS_OK, lmargin1=8, lmargin2=24)
        widget.tag_configure("task_todo", font=self.font_bold, foreground=INK_SUBTLE, lmargin1=8, lmargin2=24)
        widget.tag_configure(
            "table",
            font=self.font_mono,
            background=BG_HOUSING,
            foreground=INK_SECONDARY,
            lmargin1=8,
            lmargin2=8,
        )
        widget.tag_configure("link", font=self.font_link, foreground=SIGNAL_G1)
        widget.tag_configure("hr", font=self.font_mono, foreground=INK_SUBTLE, spacing1=4, spacing3=4)
        widget.tag_configure("raw_md", font=self.font_mono, foreground=INK_PRIMARY)

    def _insert_inline_markdown(self, widget: tk.Text, text: str, base_tags: tuple[str, ...] = ()) -> None:
        for token in _MD_INLINE_TOKEN_RE.split(text):
            if not token:
                continue
            if token.startswith("`") and token.endswith("`") and len(token) >= 2:
                widget.insert("end", f" {token[1:-1]} ", (*base_tags, "code"))
            elif (
                (token.startswith("**") and token.endswith("**"))
                or (token.startswith("__") and token.endswith("__"))
            ) and len(token) >= 4:
                widget.insert("end", token[2:-2], (*base_tags, "bold"))
            elif token.startswith("~~") and token.endswith("~~") and len(token) >= 4:
                widget.insert("end", token[2:-2], (*base_tags, "strike"))
            elif token.startswith("*") and token.endswith("*") and len(token) >= 2:
                widget.insert("end", token[1:-1], (*base_tags, "italic"))
            elif token.startswith("[") and "](" in token and token.endswith(")"):
                split_idx = token.find("](")
                label = token[1:split_idx]
                widget.insert("end", label or token[split_idx + 2 : -1], (*base_tags, "link"))
            else:
                widget.insert("end", token, base_tags)

    def _insert_formatted_text(self, widget: tk.Text, text: str, max_lines: int = 16) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")

        normalized = text.replace("\r\n", "\n")
        if not self._markdown_rendered:
            widget.insert("end", normalized, ("raw_md",))
            visual_lines = sum(max(1, len(ln) // 48 + 1) for ln in normalized.splitlines() or [""])
            widget.configure(height=max(2, min(max_lines, visual_lines)), state="disabled")
            self._sync_gear1_scrollbar(widget, visual_lines > max_lines)
            return

        lines = normalized.split("\n")
        in_fence = False
        fence_char = ""
        fence_len = 0
        visual_lines = 0

        for idx, line in enumerate(lines):
            if idx > 0:
                widget.insert("end", "\n")

            if in_fence:
                if re.match(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", line):
                    in_fence = False
                    continue
                widget.insert("end", f"  {line}", ("code_block",))
                visual_lines += max(1, len(line) // 48 + 1)
                continue

            fm = _MD_FENCE_RE.match(line)
            if fm and not (fm.group(1).startswith("`") and "`" in fm.group(2)):
                in_fence = True
                fence_char = fm.group(1)[0]
                fence_len = len(fm.group(1))
                lang = fm.group(2).strip().split()[0] if fm.group(2).strip() else "code"
                widget.insert("end", f" {lang} ", ("code_lang",))
                visual_lines += 1
                continue

            hm = _MD_HEADING_RE.match(line)
            if hm:
                level = len(hm.group(1))
                tag = "h1" if level == 1 else ("h2" if level == 2 else "h3")
                self._insert_inline_markdown(widget, hm.group(2).strip(), (tag,))
                visual_lines += max(1, len(hm.group(2)) // 34 + 1)
                continue

            if _MD_HR_RE.match(line):
                widget.insert("end", "─" * 38, ("hr",))
                visual_lines += 1
                continue

            qm = _MD_QUOTE_RE.match(line)
            if qm:
                qbody = qm.group(1).strip()
                am = _MD_ALERT_RE.match(qbody)
                widget.insert("end", "│ ", ("quote_bar",))
                if am:
                    widget.insert("end", f"[{am.group(1).upper()}]", ("bold",))
                else:
                    self._insert_inline_markdown(widget, qbody, ("quote",))
                visual_lines += max(1, len(qbody) // 40 + 1)
                continue

            lm = _MD_LIST_RE.match(line)
            if lm:
                indent_spaces = len(lm.group(1).replace("\t", "  "))
                prefix_pad = " " * min(6, indent_spaces)
                marker = lm.group(2)
                body_str = lm.group(3)
                tm = _MD_TASK_RE.match(body_str)
                if tm:
                    checked = tm.group(1).lower() == "x"
                    widget.insert(
                        "end",
                        f"{prefix_pad}{'☑' if checked else '☐'} ",
                        ("task_done" if checked else "task_todo",),
                    )
                    self._insert_inline_markdown(widget, tm.group(2), ("list_body",))
                else:
                    bullet = "•" if marker in ("-", "*", "+") else marker
                    widget.insert("end", f"{prefix_pad}{bullet} ", ("list_bullet",))
                    self._insert_inline_markdown(widget, body_str, ("list_body",))
                visual_lines += max(1, len(body_str) // 40 + 1)
                continue

            if "|" in line and line.strip().startswith("|") and line.strip().endswith("|"):
                widget.insert("end", line.strip(), ("table",))
                visual_lines += max(1, len(line) // 48 + 1)
                continue

            self._insert_inline_markdown(widget, line)
            visual_lines += max(1, len(line) // 42 + 1)

        widget.configure(height=max(2, min(max_lines, visual_lines)), state="disabled")
        self._sync_gear1_scrollbar(widget, visual_lines > max_lines)

    def _sync_gear1_scrollbar(self, widget: tk.Text, show: bool) -> None:
        if widget is self.gear1_text:
            scroll = self.gear1_scroll
        elif widget is getattr(self, "tutor_text", None):
            scroll = self.tutor_scroll
        else:
            return
        if show:
            if not scroll.winfo_ismapped():
                scroll.pack(side="right", fill="y", padx=(6, 0))
        elif scroll.winfo_ismapped():
            scroll.pack_forget()

    def _set_gear1_text(self, text: str) -> None:
        self._insert_formatted_text(self.gear1_text, text, max_lines=16)

    def _toggle_markdown_view(self) -> str:
        self._markdown_rendered = not self._markdown_rendered
        self.md_mode_btn.configure_state(
            text="MD 渲染" if self._markdown_rendered else "MD 源码",
            fg=SIGNAL_G1 if self._markdown_rendered else SIGNAL_G2,
        )
        if self._current_result is not None:
            self._render_result(self._current_result)
        elif self._last_streaming_text:
            self._render_streaming_delta(self._current_gear, self._last_streaming_text)
        if self._tutor_visible:
            self._render_tutor()
        self._show_toast("✓ 已切换为 Markdown 渲染视图" if self._markdown_rendered else "✓ 已切换为 Markdown 源码视图")
        return "break"

    def _render_naming_chips(self, suggestions: tuple[str, ...]) -> None:
        for child in self.naming_row.winfo_children():
            child.destroy()
        if not suggestions:
            self.naming_row.pack_forget()
            return
        self.naming_row.pack(fill="x", pady=(10, 0), before=self.copy_g1_row)
        tk.Label(
            self.naming_row,
            text="命名建议",
            bg=BG_SHEET,
            fg=INK_SUBTLE,
            font=self.font_small,
        ).pack(side="left", padx=(0, 8))
        for item in suggestions[:3]:
            chip = HudPillButton(
                self.naming_row,
                text=item,
                command=lambda val=item: self._copy_text(val, close_after=False),
                font=self.font_mono,
                bg_parent=BG_SHEET,
                fill=BG_CODE,
                hover_fill=BG_HOVER,
                fg=CODE_INK,
                outline=BORDER_CONTROL,
                radius=6,
                pad_x=8,
            )
            chip.pack(side="left", padx=(0, 6))

    def _render_streaming_delta(self, gear: int, partial: str) -> None:
        self._last_streaming_text = partial
        if gear == 1:
            preview = partial.split("NAMING:")[0].strip()
            self._set_gear1_text((preview or "...") + " ▍")
        else:
            parsed = parse_gear2_output(partial)
            variants = parsed.get("variants") or []
            for idx, info in enumerate(self._variant_cards):
                if idx < len(variants):
                    v = variants[idx]
                    info["hdr"].configure(text=str(v["label"]))
                    self._insert_formatted_text(info["body"], str(v["text"]) or "▍", max_lines=6)
            if parsed.get("note"):
                self.note_lbl.configure(text=f"措辞点拨：{parsed['note']}")
        self._apply_dwm_and_position(reposition=False)

    def _render_result(self, result: TranslationResult) -> None:
        self._current_result = result
        self._collect_version = 0
        self.collect_version_btn.pack_forget()
        if len(result.variants) > 1:
            self.collect_version_btn.configure_state(text="第 1 版")
            self.collect_version_btn.pack(side="left", padx=(0, 5), before=self.collect_bar.pack_slaves()[0])
        if not self._collecting:
            self.collect_note.configure(text="优先收录英文选区", fg=INK_SECONDARY)
        self._last_streaming_text = ""
        badge = "0ms 缓存命中" if result.cached else f"{result.duration_ms / 1000:.2f}s"
        md_tag = " · MD" if result.is_markdown else ""
        self.meta_lbl.configure(text=f"{result.gear}档{md_tag} · {badge}")

        if result.gear == 1:
            self._show_gear1_panel()
            self._set_gear1_text(result.translation)
            self._render_naming_chips(result.naming_suggestions)
            self.g1_model_lbl.configure(text=result.model)
            self.copy_g1_btn.configure_state(
                icon="copy",
                text="复制 Markdown (Enter)" if result.is_markdown else "复制译文 (Enter)",
            )
            if self.config.auto_copy_gear1:
                set_clipboard_text_win32(result.translation)
                self._show_toast("✓ 已自动复制")
        else:
            self._show_gear2_panel()
            for idx, info in enumerate(self._variant_cards):
                if idx < len(result.variants):
                    v = result.variants[idx]
                    info["hdr"].configure(text=str(v["label"]))
                    self._insert_formatted_text(info["body"], str(v["text"]), max_lines=6)
                else:
                    info["hdr"].configure(text="—")
                    self._insert_formatted_text(info["body"], "", max_lines=2)
            self.note_lbl.configure(
                text=f"措辞点拨：{result.note}" if result.note else "措辞点拨：已生成三版语域对照"
            )

        self._apply_dwm_and_position(reposition=False)

    def _render_error(self, msg: str) -> None:
        self._show_gear1_panel()
        self._set_gear1_text(f"调用 Codex CLI 失败：\n{msg}")
        self.meta_lbl.configure(text="▲ 错误")
        self._apply_dwm_and_position(reposition=False)

    # --- Shortcuts & Clipboard ---

    def _flip_direction(self) -> str:
        if not self._current_source:
            self._effective_direction = "en2zh" if self._effective_direction == "zh2en" else "zh2en"
            self._current_direction = self._effective_direction
            self._update_direction_pill()
            return "break"
        self._current_direction = "en2zh" if self._effective_direction == "zh2en" else "zh2en"
        self._start_translation(self._current_source, gear=self._current_gear)
        return "break"

    def _force_retranslate(self) -> str:
        text = (
            self.source_text.get("1.0", "end").strip()
            if self._source_expanded
            else self._current_source
        )
        if not text:
            return "break"
        self._show_toast("正在跳过缓存强制重译...")
        self._start_translation(text, gear=self._current_gear, bypass_cache=True)
        return "break"

    def _step_history(self, delta: int) -> str:
        records = self.engine.history(limit=30)
        if not records:
            self._show_toast("暂无历史记录", color=STATUS_WARN)
            return "break"
        next_idx = max(0, min(len(records) - 1, self._history_cursor + delta))
        self._history_cursor = next_idx
        rec = records[next_idx]
        self._stop_speech()
        self._cancel_pending()
        self._set_source_expanded(False)
        self._current_source = str(rec["source_text"])
        self._current_gear = int(rec["gear"])
        self._effective_direction = str(rec["direction"])
        self._current_direction = "auto"
        self._update_direction_pill()
        preview = self._current_source.replace("\n", " ↵ ")
        self.source_preview_lbl.configure(text=preview[:117] + "..." if len(preview) > 120 else preview)
        reconstructed = TranslationResult(
            source_text=self._current_source,
            direction=self._effective_direction,
            gear=self._current_gear,
            model=str(rec.get("model", "")),
            raw_output=str(rec.get("raw_output", rec.get("translation", ""))),
            translation=str(rec.get("translation", "")),
            naming_suggestions=tuple(rec.get("naming_suggestions") or ()),
            variants=tuple(rec.get("variants") or ()),
            note=str(rec.get("note", "")),
            duration_ms=int(rec.get("duration_ms", 0)),
            cached=True,
            is_markdown=bool(rec.get("is_markdown", False)),
        )
        self._render_result(reconstructed)
        self._show_toast(f"历史记录 ({next_idx + 1}/{len(records)})")
        return "break"

    def _on_tab_key(self, _event: tk.Event) -> str:
        next_gear = 2 if self._current_gear == 1 else 1
        self._switch_gear(next_gear)
        return "break"

    def _on_source_return(self, event: tk.Event) -> str | None:
        if event.state & 0x0001:
            return None
        self._submit_input_box()
        return "break"

    def _on_return_key(self, _event: tk.Event) -> str | None:
        focused = self.root.focus_get()
        if focused in (self.source_text, self.tutor_entry) or isinstance(focused, HudPillButton):
            return None
        self._copy_primary_and_maybe_close()
        return "break"

    def _on_number_key(self, event: tk.Event) -> str | None:
        if self.root.focus_get() in (self.source_text, self.tutor_entry):
            return None
        if self._current_gear == 2 and event.char in ("1", "2", "3"):
            self._copy_variant(int(event.char))
            return "break"
        return None

    def _copy_primary_and_maybe_close(self) -> None:
        if self._current_result is None:
            return
        self.copy_g1_btn.configure_state(icon="check", text="已复制")
        if self._copy_reset_after_id is not None:
            try:
                self.root.after_cancel(self._copy_reset_after_id)
            except tk.TclError:
                pass
        reset_label = "复制 Markdown (Enter)" if self._current_result.is_markdown else "复制译文 (Enter)"
        self._copy_reset_after_id = self.root.after(
            1400,
            lambda lbl=reset_label: self.copy_g1_btn.configure_state(icon="copy", text=lbl),
        )
        self._copy_text(self._current_result.translation, close_after=not self._pinned)

    def _copy_variant(self, index: int) -> None:
        if self._current_result is None:
            return
        for variant in self._current_result.variants:
            if str(variant.get("index")) == str(index):
                self._copy_text(variant.get("text", ""), close_after=not self._pinned)
                return

    def _copy_text(self, value: str, close_after: bool) -> None:
        if not value:
            return
        set_clipboard_text_win32(value)
        if close_after:
            self.hide()
        else:
            preview = value if len(value) <= 20 else value[:17] + "..."
            self._show_toast(f"✓ 已复制：{preview}")

    def _show_toast(self, message: str, color: str = STATUS_OK) -> None:
        if self._toast_after_id is not None:
            try:
                self.root.after_cancel(self._toast_after_id)
            except tk.TclError:
                pass
        self.toast_lbl.configure(text=message, fg=color)
        self._toast_after_id = self.root.after(2200, lambda: self.toast_lbl.configure(text=""))

    # --- Reading Tutor: grammar breakdown + in-place Q&A ---

    def _tutor_context(self) -> tuple[str, str]:
        source = (
            self.source_text.get("1.0", "end").strip()
            if self._source_expanded
            else self._current_source
        )
        translation = ""
        res = self._current_result
        if res is not None and res.source_text.strip() == source.strip():
            translation = res.variants[0]["text"] if res.gear == 2 and res.variants else res.translation
        return source.strip(), str(translation or "").strip()

    def _reset_tutor(self, collapse: bool = False) -> None:
        self._cancel_tutor()
        self._tutor_context_key = ""
        self._tutor_analysis = ""
        self._tutor_turns = []
        self._tutor_pending = None
        if hasattr(self, "tutor_meta_lbl"):
            self.tutor_meta_lbl.configure(text="")
        if collapse and self._tutor_visible:
            self._hide_tutor_panel(reflow=False)

    def _cancel_tutor(self) -> None:
        self._tutor_seq += 1
        self._tutor_busy = False
        if self._tutor_pending is not None:
            kind, question, partial = self._tutor_pending
            if kind == "ask" and partial:
                self._tutor_turns.append({"q": question, "a": partial + "\n\n（已中止）"})
            self._tutor_pending = None

    def _toggle_tutor(self) -> None:
        if self._tutor_visible:
            self._hide_tutor_panel()
            return
        self._show_tutor_panel()
        if not self._tutor_analysis and self._tutor_pending is None:
            self._start_tutor_analyze()
        else:
            self.tutor_entry.focus_set()

    def _show_tutor_panel(self) -> None:
        self._tutor_visible = True
        self.tutor_frame.pack(fill="both", expand=False, pady=(10, 0), before=self.footer)
        self.tutor_btn.configure_state(active=True)
        self._render_tutor()
        if not self._visible:
            self.show()

    def _hide_tutor_panel(self, reflow: bool = True) -> None:
        self._tutor_visible = False
        self.tutor_frame.pack_forget()
        self.tutor_btn.configure_state(active=False)
        if reflow and self._visible:
            self.outer.focus_set()
            self._apply_dwm_and_position(reposition=False)

    def _compose_tutor_markdown(self) -> str:
        blocks: list[str] = []
        pending = self._tutor_pending
        if self._tutor_analysis:
            blocks.append(self._tutor_analysis)
        elif pending is not None and pending[0] == "analyze":
            blocks.append((pending[2] or "正在拆解句子结构...") + " ▍")
        for turn in self._tutor_turns:
            blocks.append(f"**问：{turn['q']}**\n\n{turn['a']}")
        if pending is not None and pending[0] == "ask":
            blocks.append(f"**问：{pending[1]}**\n\n{(pending[2] or '思考中...')} ▍")
        if not blocks:
            return "在下方输入问题，或点「重新拆解」对当前英文做语法拆解。"
        return "\n\n---\n\n".join(blocks)

    def _render_tutor(self, scroll_end: bool = False) -> None:
        if not self._tutor_visible:
            return
        self._insert_formatted_text(self.tutor_text, self._compose_tutor_markdown(), max_lines=14)
        if scroll_end or self._tutor_turns or (self._tutor_pending and self._tutor_pending[0] == "ask"):
            self.tutor_text.see("end")
        self._apply_dwm_and_position(reposition=False)

    def _begin_tutor_request(self, kind: str, question: str = "") -> tuple[int, str, str] | None:
        source, translation = self._tutor_context()
        if not source:
            self._show_toast("请先选中或输入要解读的英文", color=STATUS_WARN)
            return None
        if source != self._tutor_context_key:
            self._tutor_context_key = source
            self._tutor_analysis = ""
            self._tutor_turns = []
        self._cancel_tutor()
        self._tutor_busy = True
        if kind == "analyze":
            self._tutor_analysis = ""
        self._tutor_pending = (kind, question, "")
        if not self._tutor_visible:
            self._show_tutor_panel()
        self.tutor_meta_lbl.configure(text="拆解中..." if kind == "analyze" else "思考中...")
        self._render_tutor(scroll_end=kind == "ask")
        return self._tutor_seq, source, translation

    def _start_tutor_analyze(self, bypass_cache: bool = False) -> None:
        begun = self._begin_tutor_request("analyze")
        if begun is None:
            return
        seq, source, translation = begun
        direction_override = self._current_direction

        def _worker() -> None:
            try:
                res = self.engine.analyze(
                    source,
                    translation=translation,
                    direction_override=direction_override,
                    on_delta=lambda p: self._ui_queue.put(("tutor_delta", (seq, p))),
                    is_cancelled=lambda: seq != self._tutor_seq,
                    bypass_cache=bypass_cache,
                )
                meta = "拆解 · 0ms 缓存" if res.cached else f"拆解 · {res.duration_ms / 1000:.2f}s"
                self._ui_queue.put(("tutor_done", (seq, "analyze", "", res.translation, meta)))
            except Exception as exc:
                self._ui_queue.put(("tutor_error", (seq, str(exc))))

        threading.Thread(target=_worker, name=f"tc-tutor-a{seq}", daemon=True).start()

    def _start_tutor_ask(self, question: str) -> None:
        q = (question or "").strip()
        if not q:
            self.tutor_entry.focus_set()
            return
        begun = self._begin_tutor_request("ask", q)
        if begun is None:
            return
        seq, source, translation = begun
        self.tutor_entry.delete(0, "end")
        self.tutor_entry.focus_set()
        history = [dict(t) for t in self._tutor_turns[-6:]]

        def _worker() -> None:
            try:
                res = self.engine.ask(
                    source,
                    q,
                    translation=translation,
                    history=history,
                    on_delta=lambda p: self._ui_queue.put(("tutor_delta", (seq, p))),
                    is_cancelled=lambda: seq != self._tutor_seq,
                )
                meta = f"回答 · {res['duration_ms'] / 1000:.2f}s"
                self._ui_queue.put(("tutor_done", (seq, "ask", q, res["answer"], meta)))
            except Exception as exc:
                self._ui_queue.put(("tutor_error", (seq, str(exc))))

        threading.Thread(target=_worker, name=f"tc-tutor-q{seq}", daemon=True).start()

    def _finish_tutor(self, mode: str, question: str, text: str, meta: str) -> None:
        pending = self._tutor_pending
        self._tutor_pending = None
        self._tutor_busy = False
        if mode == "analyze":
            self._tutor_analysis = text
        elif mode == "ask":
            self._tutor_turns.append({"q": question, "a": text})
        else:  # error
            if pending is not None and pending[0] == "ask":
                self._tutor_turns.append({"q": pending[1], "a": f"（调用失败：{text}）"})
            elif not self._tutor_analysis:
                self._tutor_analysis = f"语法拆解失败：{text}"
        self.tutor_meta_lbl.configure(text=meta)
        self._render_tutor(scroll_end=mode != "analyze")

    def _quit_immediately(self) -> None:
        self._stop_speech()
        self._visible = False
        self._cancel_pending()
        self._cancel_tutor()
        for timer in (self._focus_after_id, self._exit_after_id, self._toast_after_id, self._copy_reset_after_id):
            if timer is not None:
                try:
                    self.root.after_cancel(timer)
                except tk.TclError:
                    pass
        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass
        if self.on_exit_request:
            self.on_exit_request()

    def run(self, auto_exit_ms: int | None = None) -> None:
        self.root.after(16, self._poll_queue)
        if auto_exit_ms is not None:
            self._exit_after_id = self.root.after(auto_exit_ms, self.post_quit)
        self.root.mainloop()
