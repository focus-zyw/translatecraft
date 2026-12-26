"""64-bit safe Win32 APIs for global hotkeys, selection capture, DWM styling, and system tray."""

from __future__ import annotations

from collections.abc import Callable
import ctypes
from ctypes import wintypes as wt
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

from PIL import Image, ImageDraw, ImageFont

# 64-bit pointer-sized integer definitions (never rely on ctypes defaults on 64-bit Windows)
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HCURSOR = wt.HANDLE
HICON = wt.HANDLE
HBRUSH = wt.HANDLE

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

# Win32 constants
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUIT = 0x0012
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 42
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_NULL = 0x0000

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_INSERT = 0x2D
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_MENU_MASK = 0xE8  # Unassigned VK used to suppress Alt menu-bar activation (SC_KEYMENU)

COINIT_MULTITHREADED = 0x0
CLSCTX_INPROC_SERVER = 0x1
UIA_TEXT_PATTERN_ID = 10014

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
MONITOR_DEFAULTTONEAREST = 2

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010

MF_STRING = 0x00000000
MF_UNCHECKED = 0x00000000
MF_CHECKED = 0x00000008
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002

STARTUP_RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APPROVED_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
STARTUP_VALUE_NAME = "TranslateCraft"

ERROR_ALREADY_EXISTS = 183


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wt.DWORD),
        ("union", _INPUTunion),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uTimeoutOrVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", HICON),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(guid_str: str) -> GUID:
    parts = guid_str.strip("{}").split("-")
    tail = bytes.fromhex(parts[3] + parts[4])
    return GUID(
        int(parts[0], 16),
        int(parts[1], 16),
        int(parts[2], 16),
        (ctypes.c_ubyte * 8)(*tail),
    )


_CLSID_CUI_AUTOMATION = _make_guid("{ff48dba4-60ef-4201-aa87-54103eef594e}")
_IID_IUI_AUTOMATION = _make_guid("{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Result of capturing selected text on Windows."""

    text: str
    source: str  # "uia" | "selection" | "clipboard" | "empty"


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)

try:
    _ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    _oleaut32 = ctypes.WinDLL("oleaut32", use_last_error=True)
except OSError:
    _ole32 = None
    _oleaut32 = None

try:
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
except OSError:
    _dwmapi = None

try:
    _shcore = ctypes.WinDLL("shcore", use_last_error=True)
except OSError:
    _shcore = None


def _configure_win32_prototypes() -> None:
    """Declare strict argtypes/restype for all Win32 functions to keep 64-bit handles safe."""
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wt.DWORD

    _kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wt.HMODULE

    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    _kernel32.CreateMutexW.restype = wt.HANDLE

    _kernel32.CloseHandle.argtypes = [wt.HANDLE]
    _kernel32.CloseHandle.restype = wt.BOOL

    _kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wt.HGLOBAL

    _kernel32.GlobalFree.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalFree.restype = wt.HGLOBAL

    _kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p

    _kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wt.BOOL

    _user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
    _user32.DefWindowProcW.restype = LRESULT

    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    _user32.RegisterClassExW.restype = wt.ATOM

    _user32.CreateWindowExW.argtypes = [
        wt.DWORD,
        wt.LPCWSTR,
        wt.LPCWSTR,
        wt.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wt.HWND,
        wt.HMENU,
        wt.HINSTANCE,
        ctypes.c_void_p,
    ]
    _user32.CreateWindowExW.restype = wt.HWND

    _user32.DestroyWindow.argtypes = [wt.HWND]
    _user32.DestroyWindow.restype = wt.BOOL

    _user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    _user32.GetMessageW.restype = wt.BOOL

    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    _user32.TranslateMessage.restype = wt.BOOL

    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    _user32.DispatchMessageW.restype = LRESULT

    _user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
    _user32.PostMessageW.restype = wt.BOOL

    _user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, WPARAM, LPARAM]
    _user32.PostThreadMessageW.restype = wt.BOOL

    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None

    _user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
    _user32.RegisterHotKey.restype = wt.BOOL

    _user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wt.BOOL

    _user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _user32.SendInput.restype = wt.UINT

    _user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
    _user32.MapVirtualKeyW.restype = wt.UINT

    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wt.HWND

    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    _user32.GetCursorPos.restype = wt.BOOL

    _user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
    _user32.MonitorFromPoint.restype = wt.HMONITOR

    _user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wt.BOOL

    _user32.GetClipboardSequenceNumber.argtypes = []
    _user32.GetClipboardSequenceNumber.restype = wt.DWORD

    _user32.OpenClipboard.argtypes = [wt.HWND]
    _user32.OpenClipboard.restype = wt.BOOL

    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wt.BOOL

    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wt.BOOL

    _user32.GetClipboardData.argtypes = [wt.UINT]
    _user32.GetClipboardData.restype = wt.HANDLE

    _user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    _user32.SetClipboardData.restype = wt.HANDLE

    _user32.SetForegroundWindow.argtypes = [wt.HWND]
    _user32.SetForegroundWindow.restype = wt.BOOL

    _user32.CreatePopupMenu.argtypes = []
    _user32.CreatePopupMenu.restype = wt.HMENU

    _user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, WPARAM, wt.LPCWSTR]
    _user32.AppendMenuW.restype = wt.BOOL

    _user32.TrackPopupMenu.argtypes = [
        wt.HMENU,
        wt.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wt.HWND,
        ctypes.c_void_p,
    ]
    _user32.TrackPopupMenu.restype = wt.BOOL

    _user32.DestroyMenu.argtypes = [wt.HMENU]
    _user32.DestroyMenu.restype = wt.BOOL

    _user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    _user32.LoadImageW.restype = wt.HANDLE

    _user32.DestroyIcon.argtypes = [HICON]
    _user32.DestroyIcon.restype = wt.BOOL

    _shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    _shell32.Shell_NotifyIconW.restype = wt.BOOL

    if _dwmapi is not None:
        _dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        _dwmapi.DwmSetWindowAttribute.restype = wt.LONG

    if _shcore is not None:
        _shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        _shcore.SetProcessDpiAwareness.restype = wt.LONG

    if _ole32 is not None and _oleaut32 is not None:
        _ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
        _ole32.CoInitializeEx.restype = ctypes.c_long
        _ole32.CoUninitialize.argtypes = []
        _ole32.CoUninitialize.restype = None
        _ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID),
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        _ole32.CoCreateInstance.restype = ctypes.c_long
        _oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
        _oleaut32.SysFreeString.restype = None


_configure_win32_prototypes()


def verify_win32_structs() -> dict[str, int]:
    """Verify critical Win32 structure sizes (``INPUT`` must be 40 bytes on 64-bit Windows)."""
    sizes = {
        "INPUT": ctypes.sizeof(INPUT),
        "KEYBDINPUT": ctypes.sizeof(KEYBDINPUT),
        "MOUSEINPUT": ctypes.sizeof(MOUSEINPUT),
        "NOTIFYICONDATAW": ctypes.sizeof(NOTIFYICONDATAW),
        "pointer_size": ctypes.sizeof(ctypes.c_void_p),
    }
    if sizes["pointer_size"] == 8 and sizes["INPUT"] != 40:
        raise AssertionError(f"Expected 64-bit sizeof(INPUT)==40, got {sizes['INPUT']}")
    return sizes


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so Tk HUD renders crisp text on HiDPI displays."""
    if _shcore is not None:
        try:
            _shcore.SetProcessDpiAwareness(2)
            return
        except OSError:
            pass
    try:
        _user32.SetProcessDPIAware()
    except OSError:
        pass


def apply_win11_rounded_dark_window(hwnd: int) -> None:
    """Enable Windows 11 dark border & rounded corners on an existing HWND."""
    if _dwmapi is None or not hwnd:
        return
    dark = wt.INT(1)
    round_pref = wt.INT(DWMWCP_ROUND)
    try:
        _dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd),
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark),
            ctypes.sizeof(dark),
        )
    except OSError:
        pass
    try:
        _dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(round_pref),
            ctypes.sizeof(round_pref),
        )
    except OSError:
        pass


def get_cursor_pos() -> tuple[int, int]:
    """Return current screen mouse cursor coordinates ``(x, y)``."""
    pt = wt.POINT()
    if not _user32.GetCursorPos(ctypes.byref(pt)):
        return (120, 120)
    return (int(pt.x), int(pt.y))


def get_foreground_window_hwnd() -> int:
    """Return the current Win32 foreground window HWND (0 if unavailable)."""
    hwnd = _user32.GetForegroundWindow()
    return int(hwnd) if hwnd else 0


def get_cursor_clamped_position(
    width: int,
    height: int,
    margin: int = 12,
    anchor: tuple[int, int] | None = None,
) -> tuple[int, int]:
    """Return ``(x, y)`` near ``anchor`` (or live mouse cursor) clamped inside monitor work area."""
    if anchor is not None:
        pt = wt.POINT(int(anchor[0]), int(anchor[1]))
    else:
        pt = wt.POINT()
        if not _user32.GetCursorPos(ctypes.byref(pt)):
            return (120, 120)

    x = pt.x + 12
    y = pt.y + 18

    hmon = _user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if hmon and _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        work = mi.rcWork
        max_x = max(work.left + margin, work.right - width - margin)
        max_y = max(work.top + margin, work.bottom - height - margin)
        x = min(max(x, work.left + margin), max_x)
        y = min(max(y, work.top + margin), max_y)
    return (int(x), int(y))


def _key_event(vk: int, key_up: bool = False, extended: bool = False) -> INPUT:
    flags = (KEYEVENTF_KEYUP if key_up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    scan = int(_user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)) & 0xFFFF
    return INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUTunion(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)),
    )


def _send_key_sequence(events: list[INPUT]) -> None:
    if not events:
        return
    arr = (INPUT * len(events))(*events)
    _user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def _defuse_alt_menu_bar() -> None:
    """Tap an unassigned mask VK while Alt is held so releasing Alt never activates menus."""
    _send_key_sequence(
        [
            _key_event(VK_MENU_MASK, key_up=False),
            _key_event(VK_MENU_MASK, key_up=True),
        ]
    )


def _send_chord_stepped(mod_vk: int, key_vk: int, extended_key: bool = False) -> None:
    """Dispatch a modifier+key chord with realistic timing & hardware scan codes."""
    _send_key_sequence([_key_event(mod_vk, key_up=False)])
    time.sleep(0.022)
    _send_key_sequence([_key_event(key_vk, key_up=False, extended=extended_key)])
    time.sleep(0.028)
    _send_key_sequence([_key_event(key_vk, key_up=True, extended=extended_key)])
    time.sleep(0.018)
    _send_key_sequence([_key_event(mod_vk, key_up=True)])


def get_clipboard_text_win32() -> str:
    """Read Unicode text directly via Win32 clipboard APIs (thread-safe across apps)."""
    for _ in range(8):
        if _user32.OpenClipboard(None):
            try:
                handle = _user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = _kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    _kernel32.GlobalUnlock(handle)
            finally:
                _user32.CloseClipboard()
        time.sleep(0.01)
    return ""


def set_clipboard_text_win32(text: str) -> bool:
    """Write Unicode text cleanly to the Windows clipboard."""
    buf = ctypes.create_unicode_buffer(text)
    byte_size = len(buf) * ctypes.sizeof(ctypes.c_wchar)
    for _ in range(8):
        if _user32.OpenClipboard(None):
            h_mem = None
            try:
                _user32.EmptyClipboard()
                h_mem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, byte_size)
                if not h_mem:
                    return False
                ptr = _kernel32.GlobalLock(h_mem)
                if not ptr:
                    _kernel32.GlobalFree(h_mem)
                    return False
                ctypes.memmove(ptr, ctypes.addressof(buf), byte_size)
                _kernel32.GlobalUnlock(h_mem)
                if not _user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                    _kernel32.GlobalFree(h_mem)
                    return False
                return True
            finally:
                _user32.CloseClipboard()
        time.sleep(0.01)
    return False


def _com_vcall(ptr: ctypes.c_void_p, slot: int, restype: object, *argtypes: object):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtable[slot])


def _com_release(ptr: ctypes.c_void_p) -> None:
    if ptr and ptr.value:
        try:
            _com_vcall(ptr, 2, wt.ULONG)(ptr)
        except Exception:
            pass


def _extract_uia_text_from_element(elem: ctypes.c_void_p) -> str:
    """Extract selected text from an ``IUIAutomationElement`` via ``TextPattern``."""
    pat = ctypes.c_void_p()
    try:
        hr = _com_vcall(elem, 16, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
            elem, UIA_TEXT_PATTERN_ID, ctypes.byref(pat)
        )
        if hr != 0 or not pat.value:
            return ""
        arr = ctypes.c_void_p()
        try:
            hr2 = _com_vcall(pat, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                pat, ctypes.byref(arr)
            )
            if hr2 != 0 or not arr.value:
                return ""
            length = ctypes.c_int(0)
            _com_vcall(arr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(arr, ctypes.byref(length))
            chunks: list[str] = []
            for idx in range(min(max(0, length.value), 16)):
                rng = ctypes.c_void_p()
                try:
                    hr3 = _com_vcall(arr, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                        arr, idx, ctypes.byref(rng)
                    )
                    if hr3 == 0 and rng.value:
                        bstr = ctypes.c_void_p()
                        hr4 = _com_vcall(rng, 12, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                            rng, -1, ctypes.byref(bstr)
                        )
                        if hr4 == 0 and bstr.value:
                            try:
                                piece = ctypes.wstring_at(bstr.value)
                                if piece:
                                    chunks.append(piece)
                            finally:
                                if _oleaut32 is not None:
                                    _oleaut32.SysFreeString(bstr)
                finally:
                    _com_release(rng)
            return "\n".join(chunks).strip()
        finally:
            _com_release(arr)
    finally:
        _com_release(pat)


def capture_via_uia(cursor_pos: tuple[int, int] | None = None) -> str:
    """Tier 1: Read highlighted selection directly via Windows UI Automation (0ms, no clipboard)."""
    if _ole32 is None or _oleaut32 is None:
        return ""
    hr_init = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    co_inited = hr_init in (0, 1)  # S_OK or S_FALSE
    uia = ctypes.c_void_p()
    try:
        hr = _ole32.CoCreateInstance(
            ctypes.byref(_CLSID_CUI_AUTOMATION),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(_IID_IUI_AUTOMATION),
            ctypes.byref(uia),
        )
        if hr != 0 or not uia.value:
            return ""

        # 1a. Try focused element first (editors, browsers, Notepad, VS Code, Terminal)
        focused = ctypes.c_void_p()
        try:
            if _com_vcall(uia, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(uia, ctypes.byref(focused)) == 0 and focused.value:
                selected = _extract_uia_text_from_element(focused)
                if selected:
                    return selected
        finally:
            _com_release(focused)

        # 1b. Fall back to element directly under the mouse cursor
        if cursor_pos is not None:
            under_mouse = ctypes.c_void_p()
            try:
                pt = wt.POINT(int(cursor_pos[0]), int(cursor_pos[1]))
                if _com_vcall(uia, 7, ctypes.c_long, wt.POINT, ctypes.POINTER(ctypes.c_void_p))(
                    uia, pt, ctypes.byref(under_mouse)
                ) == 0 and under_mouse.value:
                    selected = _extract_uia_text_from_element(under_mouse)
                    if selected:
                        return selected
            finally:
                _com_release(under_mouse)
        return ""
    except Exception:
        return ""
    finally:
        _com_release(uia)
        if co_inited:
            _ole32.CoUninitialize()


def _wait_for_clipboard_change(seq_before: int, timeout_s: float) -> bool:
    poll_until = time.perf_counter() + timeout_s
    while time.perf_counter() < poll_until:
        if _user32.GetClipboardSequenceNumber() != seq_before:
            return True
        time.sleep(0.012)
    return _user32.GetClipboardSequenceNumber() != seq_before


def capture_selected_text_detailed(
    *,
    trigger_vk: int = ord("Q"),
    target_hwnd: int | None = None,
    cursor_pos: tuple[int, int] | None = None,
    restore_clipboard: bool = True,
) -> CaptureResult:
    """Capture mouse-highlighted text without requiring the user to press Ctrl+C first.

    Pipeline:
      1. Windows UI Automation ``TextPattern.GetSelection()`` (0ms, zero clipboard touch).
      2. Wait for hotkey keys (Alt/Shift/Win/Q) to release + suppress Alt menu bar + stepped
         hardware scan-code ``Ctrl+C``, preserving and restoring any previous clipboard text.
      3. Terminal fallback via stepped ``Ctrl+Insert`` if ``Ctrl+C`` did not update clipboard.
      4. Graceful fallback to existing clipboard text tagged as ``source="clipboard"``.
    """
    # Tier 1: Direct UIA selection read (instant, works even while Alt is still down)
    uia_text = capture_via_uia(cursor_pos=cursor_pos)
    if uia_text:
        return CaptureResult(text=uia_text, source="uia")

    # Tier 2: Wait realistically (up to 480ms) for user to release Alt + trigger key (Q)
    watched_keys = (
        VK_MENU,
        VK_LMENU,
        VK_RMENU,
        VK_SHIFT,
        VK_LSHIFT,
        VK_RSHIFT,
        VK_LWIN,
        VK_RWIN,
        trigger_vk,
    )
    deadline = time.perf_counter() + 0.48
    while time.perf_counter() < deadline:
        if not any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in watched_keys):
            break
        time.sleep(0.01)

    # If user is still holding Alt/Shift/Q, mask Alt menu-bar activation and release synthetically
    still_held = [vk for vk in watched_keys if _user32.GetAsyncKeyState(vk) & 0x8000]
    if still_held:
        if any(vk in (VK_MENU, VK_LMENU, VK_RMENU) for vk in still_held):
            _defuse_alt_menu_bar()
        _send_key_sequence([_key_event(vk, key_up=True) for vk in still_held])
        time.sleep(0.025)

    # Ensure Ctrl is clean before starting chord
    if any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL)):
        _send_key_sequence(
            [_key_event(vk, key_up=True) for vk in (VK_LCONTROL, VK_RCONTROL, VK_CONTROL)]
        )
        time.sleep(0.015)

    # Ensure original foreground window still has input focus
    if target_hwnd and get_foreground_window_hwnd() != target_hwnd:
        _user32.SetForegroundWindow(wt.HWND(target_hwnd))
        time.sleep(0.02)

    old_clip = get_clipboard_text_win32()
    seq_before = _user32.GetClipboardSequenceNumber()

    _send_chord_stepped(VK_CONTROL, ord("C"))
    copied_ok = _wait_for_clipboard_change(seq_before, timeout_s=0.32)

    # Tier 3: Retry once with Ctrl+Insert (works in terminals where Ctrl+C sends SIGINT)
    if not copied_ok:
        _send_chord_stepped(VK_CONTROL, VK_INSERT, extended_key=True)
        copied_ok = _wait_for_clipboard_change(seq_before, timeout_s=0.24)

    if copied_ok:
        time.sleep(0.015)  # Give source app a moment to finalize clipboard data handle
        selected = get_clipboard_text_win32().strip()
        if restore_clipboard and old_clip and old_clip.strip() != selected:
            set_clipboard_text_win32(old_clip)
        if selected:
            return CaptureResult(text=selected, source="selection")

    fallback = old_clip.strip()
    if fallback:
        return CaptureResult(text=fallback, source="clipboard")
    return CaptureResult(text="", source="empty")


def capture_selected_text_safe() -> str:
    """Backwards-compatible wrapper returning captured selection or clipboard text."""
    return capture_selected_text_detailed().text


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


class SingleInstanceGuard:
    """Named Windows mutex preventing duplicate background tray instances."""

    def __init__(self, name: str = "Local\\TranslateCraftSingleton") -> None:
        self.name = name
        self._handle: wt.HANDLE | None = None

    def acquire(self) -> bool:
        """Return True if this process owns the singleton mutex, False if already running."""
        handle = _kernel32.CreateMutexW(None, False, self.name)
        err = ctypes.get_last_error()
        if not handle:
            return True
        if err == ERROR_ALREADY_EXISTS:
            _kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = None


class GlobalHotkeyListener:
    """Background Win32 message thread listening for global hotkeys without hooks."""

    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self._bindings = list(bindings.items())
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self.registration_errors: list[str] = []

    def start(self) -> list[str]:
        """Start listener thread and return any hotkey registration warning strings."""
        self._thread = threading.Thread(target=self._run_loop, name="tc-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return list(self.registration_errors)

    def _run_loop(self) -> None:
        self._thread_id = _kernel32.GetCurrentThreadId()
        id_to_meta: dict[int, tuple[int, int, Callable[[], None]]] = {}
        registered_ids: list[int] = []

        for idx, (spec, callback) in enumerate(self._bindings, start=1):
            try:
                mods, vk = parse_hotkey(spec)
                if _user32.RegisterHotKey(None, idx, mods, vk):
                    id_to_meta[idx] = (mods, vk, callback)
                    registered_ids.append(idx)
                else:
                    err = ctypes.get_last_error()
                    self.registration_errors.append(f"热键 {spec} 注册失败 (WinError {err})，可能与其他软件冲突")
            except ValueError as exc:
                self.registration_errors.append(str(exc))

        self._ready.set()

        msg = wt.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                meta = id_to_meta.get(int(msg.wParam))
                if meta is not None:
                    mods, _vk, cb = meta
                    # Immediately defuse Alt menu-bar activation while Alt is still physically held
                    if mods & MOD_ALT:
                        _defuse_alt_menu_bar()
                    try:
                        cb()
                    except Exception:
                        pass
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

        for hid in registered_ids:
            _user32.UnregisterHotKey(None, hid)

    def stop(self) -> None:
        """Terminate the message loop cleanly and unregister all hotkeys."""
        if self._thread_id is not None:
            _user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)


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


def _default_app_root() -> Path:
    return Path(__file__).resolve().parent.parent


def build_startup_command(app_root: Path | None = None) -> str:
    """Build a silent Windows startup command pointing to the current TranslateCraft install."""
    root = (app_root or _default_app_root()).resolve()
    desktop = Path(os.environ.get("TRANSLATECRAFT_DESKTOP_EXE", ""))
    if (app_root is None and desktop.name.lower() == "translatecraft.exe"
            and desktop.is_absolute() and desktop.is_file()
            and desktop.resolve().is_relative_to(root / "desktop" / "bin")):
        return f'"{desktop}"'
    venv_gui = root / ".venv" / "Scripts" / "translatecraft-gui.exe"
    if venv_gui.is_file():
        return f'"{venv_gui}"'

    if app_root is None:
        exe_gui = Path(sys.executable).resolve().with_name("translatecraft-gui.exe")
        if exe_gui.is_file():
            return f'"{exe_gui}"'
        which_gui = shutil.which("translatecraft-gui.exe") or shutil.which("translatecraft-gui")
        if which_gui:
            return f'"{Path(which_gui).resolve()}"'

    venv_pyw = root / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pyw.is_file():
        return f'"{venv_pyw}" -m translatecraft'

    exe = Path(sys.executable).resolve()
    pyw = exe.with_name("pythonw.exe")
    launcher = pyw if pyw.is_file() else exe
    return f'"{launcher}" -m translatecraft'


def create_windows_shortcut(
    shortcut_path: Path,
    target_path: Path | str,
    *,
    arguments: str = "",
    working_dir: Path | None = None,
    icon_location: str = "",
    description: str = "",
) -> Path:
    """Create a Windows ``.lnk`` shortcut via ``WScript.Shell`` COM with Unicode-safe env args."""
    lnk = Path(shortcut_path).resolve()
    lnk.parent.mkdir(parents=True, exist_ok=True)
    target_str = str(target_path)
    workdir_str = str((working_dir or lnk.parent).resolve())

    env = os.environ.copy()
    env["TC_LNK_PATH"] = str(lnk)
    env["TC_LNK_TARGET"] = target_str
    env["TC_LNK_ARGS"] = arguments
    env["TC_LNK_WORKDIR"] = workdir_str
    env["TC_LNK_ICON"] = icon_location
    env["TC_LNK_DESC"] = description

    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:TC_LNK_PATH); "
        "$sc.TargetPath = $env:TC_LNK_TARGET; "
        "if ($env:TC_LNK_ARGS) { $sc.Arguments = $env:TC_LNK_ARGS }; "
        "$sc.WorkingDirectory = $env:TC_LNK_WORKDIR; "
        "if ($env:TC_LNK_ICON) { $sc.IconLocation = $env:TC_LNK_ICON }; "
        "if ($env:TC_LNK_DESC) { $sc.Description = $env:TC_LNK_DESC }; "
        "$sc.Save()"
    )
    powershell_exe = shutil.which("powershell.exe") or shutil.which("pwsh") or "powershell.exe"
    res = subprocess.run(
        [powershell_exe, "-NoProfile", "-NonInteractive", "-Command", ps_script],
        env=env,
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=15,
    )
    if res.returncode != 0 or not lnk.is_file():
        detail = (res.stderr or res.stdout or "").strip()
        raise OSError(f"Failed to create shortcut {lnk}: {detail or f'exit {res.returncode}'}")
    return lnk


def create_project_shortcut(
    app_root: Path | None = None,
    *,
    shortcut_name: str = "TranslateCraft.lnk",
    icon_path: Path | None = None,
) -> Path:
    """Create a silent ``TranslateCraft.lnk`` launcher in ``app_root`` targeting ``translatecraft-gui.exe``."""
    root = (app_root or _default_app_root()).resolve()
    venv_gui = root / ".venv" / "Scripts" / "translatecraft-gui.exe"
    exe_gui = Path(sys.executable).resolve().with_name("translatecraft-gui.exe")
    venv_pyw = root / ".venv" / "Scripts" / "pythonw.exe"

    if venv_gui.is_file():
        target: Path | str = venv_gui
        arguments = ""
    elif app_root is None and exe_gui.is_file():
        target = exe_gui
        arguments = ""
    elif venv_pyw.is_file():
        target = venv_pyw
        arguments = "-m translatecraft"
    else:
        exe = Path(sys.executable).resolve()
        pyw = exe.with_name("pythonw.exe")
        target = pyw if pyw.is_file() else exe
        arguments = "-m translatecraft"

    resolved_icon = icon_path or (Path.home() / ".translatecraft" / "translatecraft.ico")
    generate_tray_icon_file(resolved_icon)
    return create_windows_shortcut(
        root / shortcut_name,
        target,
        arguments=arguments,
        working_dir=root,
        icon_location=f"{resolved_icon},0",
        description="TranslateCraft — 极速中英互译桌面悬浮小窗与 Web 工作台",
    )


def is_launch_at_startup_enabled(
    *,
    value_name: str = STARTUP_VALUE_NAME,
    run_subkey: str = STARTUP_RUN_SUBKEY,
    approved_subkey: str = STARTUP_APPROVED_SUBKEY,
) -> bool:
    """Return True if TranslateCraft is registered and enabled in per-user Windows Startup."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_subkey, 0, winreg.KEY_READ) as key:
            val, _reg_type = winreg.QueryValueEx(key, value_name)
    except OSError:
        return False

    if not isinstance(val, str) or not val.strip():
        return False

    # Respect Windows Task Manager's StartupApproved override if the user disabled it there
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_subkey, 0, winreg.KEY_READ) as key:
            raw_state, _reg_type = winreg.QueryValueEx(key, value_name)
        if isinstance(raw_state, (bytes, bytearray)) and len(raw_state) >= 1 and raw_state[0] != 0x02:
            return False
    except OSError:
        pass

    return True


def set_launch_at_startup(
    enabled: bool,
    *,
    app_root: Path | None = None,
    value_name: str = STARTUP_VALUE_NAME,
    run_subkey: str = STARTUP_RUN_SUBKEY,
    approved_subkey: str = STARTUP_APPROVED_SUBKEY,
) -> bool:
    """Enable or disable per-user Windows launch-at-startup via HKCU\\...\\Run."""
    if winreg is None:
        raise OSError("Windows registry API is unavailable on this platform")

    if enabled:
        cmd = build_startup_command(app_root)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run_subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
        # Clear any stale Task Manager disabled flag so re-enabling always takes effect on boot
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value_name)
        except OSError:
            pass
        return True

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, value_name)
    except FileNotFoundError:
        pass

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, value_name)
    except OSError:
        pass

    return False


TrayMenuEntry = (
    tuple[str, Callable[[], None]]
    | tuple[str, Callable[[], None], Callable[[], bool] | bool]
    | None
)


class SystemTrayIcon:
    """Zero-dependency native Win32 system tray icon + context menu on a daemon thread."""

    def __init__(
        self,
        tooltip: str,
        icon_path: Path,
        menu_items: list[TrayMenuEntry],
        on_double_click: Callable[[], None] | None = None,
    ) -> None:
        self._tooltip = tooltip[:120]
        self._icon_path = icon_path
        self._menu_items = menu_items
        self._on_double_click = on_double_click
        self._hwnd: wt.HWND | None = None
        self._hicon: HICON | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._command_map: dict[int, Callable[[], None]] = {}
        # Keep WNDPROC bound on self to prevent garbage collection while window is alive
        self._wndproc = WNDPROC(self._handle_message)

    def start(self) -> None:
        """Spawn the tray message window thread."""
        generate_tray_icon_file(self._icon_path)
        self._thread = threading.Thread(target=self._run_loop, name="tc-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.5)

    def update_tooltip(self, tooltip: str) -> None:
        """Update the tray hover text safely from any thread."""
        self._tooltip = tooltip[:120]
        if not self._hwnd:
            return
        nid = self._make_nid()
        nid.uFlags = NIF_TIP
        nid.szTip = self._tooltip
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _make_nid(self) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 101
        return nid

    def _run_loop(self) -> None:
        hinst = _kernel32.GetModuleHandleW(None)
        class_name = f"TranslateCraftTray_{os.getpid()}"

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        _user32.RegisterClassExW(ctypes.byref(wc))

        self._hwnd = _user32.CreateWindowExW(
            0,
            class_name,
            "TranslateCraftTray",
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            hinst,
            None,
        )

        self._hicon = _user32.LoadImageW(
            None,
            str(self._icon_path),
            IMAGE_ICON,
            32,
            32,
            LR_LOADFROMFILE,
        )

        nid = self._make_nid()
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip
        _shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        self._ready.set()

        msg = wt.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

        _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._make_nid()))
        if self._hicon:
            _user32.DestroyIcon(self._hicon)
            self._hicon = None

    @staticmethod
    def _resolve_menu_entry(entry: TrayMenuEntry) -> tuple[str, Callable[[], None], int] | None:
        if entry is None:
            return None
        if len(entry) == 3:
            label, callback, checked_spec = entry
            try:
                is_checked = bool(checked_spec()) if callable(checked_spec) else bool(checked_spec)
            except Exception:
                is_checked = False
            flags = MF_STRING | (MF_CHECKED if is_checked else MF_UNCHECKED)
            return (label, callback, flags)
        label, callback = entry
        return (label, callback, MF_STRING)

    def _show_context_menu(self, hwnd: wt.HWND) -> None:
        hmenu = _user32.CreatePopupMenu()
        self._command_map.clear()
        cmd_id = 1001
        for entry in self._menu_items:
            resolved = self._resolve_menu_entry(entry)
            if resolved is None:
                _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                continue
            label, callback, flags = resolved
            self._command_map[cmd_id] = callback
            _user32.AppendMenuW(hmenu, flags, cmd_id, label)
            cmd_id += 1

        pt = wt.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        _user32.SetForegroundWindow(hwnd)
        _user32.TrackPopupMenu(
            hmenu,
            TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON,
            pt.x,
            pt.y,
            0,
            hwnd,
            None,
        )
        _user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        _user32.DestroyMenu(hmenu)

    def _handle_message(self, hwnd: wt.HWND, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TRAYICON:
            event = lparam & 0xFFFF
            if event == WM_RBUTTONUP:
                self._show_context_menu(hwnd)
                return 0
            if event == WM_LBUTTONDBLCLK and self._on_double_click is not None:
                threading.Thread(target=self._on_double_click, daemon=True).start()
                return 0
        elif msg == WM_COMMAND:
            cmd_id = wparam & 0xFFFF
            cb = self._command_map.get(cmd_id)
            if cb is not None:
                threading.Thread(target=cb, daemon=True).start()
                return 0
        elif msg == WM_CLOSE:
            _user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            _user32.PostQuitMessage(0)
            return 0
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def stop(self) -> None:
        """Remove tray icon and close hidden message window."""
        if self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
