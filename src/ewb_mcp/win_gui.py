"""Native Win32 backend for driving Electronics Workbench 5.12 on Windows 10/11.

The upstream project controlled EWB inside a Wine virtual desktop using
Hyprland (``hyprctl``) + ``grim``/Xvfb.  On Windows EWB runs natively, so this
module replaces that plumbing with plain ``ctypes`` calls into ``user32`` /
``gdi32``:

* window discovery by PID, process image (``WEWB32.EXE``), or title;
* foreground activation and keyboard shortcuts via ``keybd_event``;
* client-area PNG screenshots via ``PrintWindow`` (works when occluded) with a
  ``BitBlt`` fallback, encoded with :mod:`zlib` so no Pillow is required.

Everything degrades to a clear ``RuntimeError`` on non-Windows platforms so the
module remains importable for tests/docs on Linux.
"""

from __future__ import annotations

import ctypes
import os
import pathlib
import re
import struct
import sys
import time
import zlib
from typing import Any

IS_WINDOWS = sys.platform == "win32"

BOOL = ctypes.c_int
BYTE = ctypes.c_ubyte
DWORD = ctypes.c_uint32
UINT = ctypes.c_uint
LONG = ctypes.c_long
LONG_PTR = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HWND = ctypes.c_void_p
HDC = ctypes.c_void_p
HBITMAP = ctypes.c_void_p
HANDLE = ctypes.c_void_p

SW_RESTORE = 9
WM_CLOSE = 0x0010
PW_RENDERFULLCONTENT = 0x00000002
BI_RGB = 0
SRCCOPY = 0x00CC0020
KEYEVENTF_KEYUP = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", LONG),
        ("top", LONG),
        ("right", LONG),
        ("bottom", LONG),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),
        ("biPlanes", ctypes.c_ushort),
        ("biBitCount", ctypes.c_ushort),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", DWORD * 3),
    ]


if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _EnumWindowsProc = ctypes.WINFUNCTYPE(BOOL, HWND, LONG_PTR)

    _user32.EnumWindows.argtypes = [_EnumWindowsProc, LONG_PTR]
    _user32.EnumWindows.restype = BOOL
    _user32.IsWindowVisible.argtypes = [HWND]
    _user32.IsWindowVisible.restype = BOOL
    _user32.IsWindow.argtypes = [HWND]
    _user32.IsWindow.restype = BOOL
    _user32.GetWindowTextLengthW.argtypes = [HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetClassNameW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(DWORD)]
    _user32.GetWindowThreadProcessId.restype = DWORD
    _user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    _user32.GetWindowRect.restype = BOOL
    _user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    _user32.GetClientRect.restype = BOOL
    _user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(RECT)]
    _user32.ClientToScreen.restype = BOOL
    _user32.IsIconic.argtypes = [HWND]
    _user32.IsIconic.restype = BOOL
    _user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    _user32.ShowWindow.restype = BOOL
    _user32.GetForegroundWindow.restype = HWND
    _user32.SetForegroundWindow.argtypes = [HWND]
    _user32.SetForegroundWindow.restype = BOOL
    _user32.BringWindowToTop.argtypes = [HWND]
    _user32.BringWindowToTop.restype = BOOL
    _user32.AttachThreadInput.argtypes = [DWORD, DWORD, BOOL]
    _user32.AttachThreadInput.restype = BOOL
    _user32.PostMessageW.argtypes = [HWND, UINT, ULONG_PTR, ULONG_PTR]
    _user32.PostMessageW.restype = BOOL
    _user32.keybd_event.argtypes = [BYTE, BYTE, DWORD, ULONG_PTR]
    _user32.keybd_event.restype = None
    _user32.VkKeyScanW.argtypes = [ctypes.c_wchar]
    _user32.VkKeyScanW.restype = ctypes.c_short
    _user32.GetWindowDC.argtypes = [HWND]
    _user32.GetWindowDC.restype = HDC
    _user32.ReleaseDC.argtypes = [HWND, HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.PrintWindow.argtypes = [HWND, HDC, UINT]
    _user32.PrintWindow.restype = BOOL

    _kernel32.GetCurrentThreadId.restype = DWORD
    _kernel32.OpenProcess.argtypes = [DWORD, BOOL, DWORD]
    _kernel32.OpenProcess.restype = HANDLE
    _kernel32.CloseHandle.argtypes = [HANDLE]
    _kernel32.CloseHandle.restype = BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        HANDLE,
        DWORD,
        ctypes.c_wchar_p,
        ctypes.POINTER(DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = BOOL
    _kernel32.GetExitCodeProcess.argtypes = [HANDLE, ctypes.POINTER(DWORD)]
    _kernel32.GetExitCodeProcess.restype = BOOL

    _gdi32.CreateCompatibleDC.argtypes = [HDC]
    _gdi32.CreateCompatibleDC.restype = HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = HBITMAP
    _gdi32.SelectObject.argtypes = [HDC, HANDLE]
    _gdi32.SelectObject.restype = HANDLE
    _gdi32.BitBlt.argtypes = [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, HDC, ctypes.c_int, ctypes.c_int, DWORD]
    _gdi32.BitBlt.restype = BOOL
    _gdi32.GetDIBits.argtypes = [HDC, HBITMAP, UINT, UINT, ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), UINT]
    _gdi32.GetDIBits.restype = ctypes.c_int
    _gdi32.DeleteObject.argtypes = [HANDLE]
    _gdi32.DeleteObject.restype = BOOL
    _gdi32.DeleteDC.argtypes = [HDC]
    _gdi32.DeleteDC.restype = BOOL
else:  # pragma: no cover - exercised only on non-Windows
    _user32 = _gdi32 = _kernel32 = None
    _EnumWindowsProc = None


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise RuntimeError("The native EWB GUI controller is only available on Windows.")


# ---------------------------------------------------------------------------
# Pure helpers (unit-testable without a desktop session)
# ---------------------------------------------------------------------------

_VK_NAMES: dict[str, int] = {
    "SPACE": 0x20,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "TAB": 0x09,
    "BACKSPACE": 0x08,
    "BKSP": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PGUP": 0x21,
    "PAGEDOWN": 0x22,
    "PGDN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "WIN": 0x5B,
    "META": 0x5B,
    "SUPER": 0x5B,
    "PLUS": 0xBB,
    "MINUS": 0xBD,
    "COMMA": 0xBC,
    "PERIOD": 0xBE,
    "DOT": 0xBE,
    "SLASH": 0xBF,
    "BACKSLASH": 0xDC,
    "SEMICOLON": 0xBA,
    "QUOTE": 0xDE,
    "LBRACKET": 0xDB,
    "RBRACKET": 0xDD,
    "GRAVE": 0xC0,
}
for _i in range(1, 25):
    _VK_NAMES[f"F{_i}"] = 0x6F + _i

# Layout-independent ASCII → virtual-key table.  ``VkKeyScanW`` depends on the
# active keyboard layout (e.g. a Russian layout refuses to map Latin letters),
# which would break shortcuts like Ctrl+G on non-US systems.
_ASCII_VK: dict[str, int] = {}
for _i, _ch in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _ASCII_VK[_ch] = 0x41 + _i
for _i, _ch in enumerate("0123456789"):
    _ASCII_VK[_ch] = 0x30 + _i
_ASCII_VK.update(
    {
        " ": 0x20,
        ";": 0xBA,
        "=": 0xBB,
        ",": 0xBC,
        "-": 0xBD,
        ".": 0xBE,
        "/": 0xBF,
        "`": 0xC0,
        "[": 0xDB,
        "\\": 0xDC,
        "]": 0xDD,
        "'": 0xDE,
    }
)
_SHIFTED_TO_BASE = {
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    ")": "0",
    "_": "-",
    "+": "=",
    "{": "[",
    "}": "]",
    "|": "\\",
    ":": ";",
    '"': "'",
    "<": ",",
    ">": ".",
    "?": "/",
    "~": "`",
}

_MODIFIER_ALIASES = {
    "CTRL": "CTRL",
    "CONTROL": "CTRL",
    "SHIFT": "SHIFT",
    "ALT": "ALT",
    "WIN": "WIN",
    "META": "WIN",
    "SUPER": "WIN",
    "CMD": "WIN",
}
_MODIFIER_ORDER = ("CTRL", "SHIFT", "ALT", "WIN")


def parse_modifiers(mods: str | None) -> set[str]:
    """Parse ``"CTRL"``, ``"ctrl+shift"`` or ``"CTRL, ALT"`` into canonical names."""
    if not mods:
        return set()
    result: set[str] = set()
    for part in re.split(r"[+,\s]+", mods.strip()):
        if not part:
            continue
        canonical = _MODIFIER_ALIASES.get(part.upper())
        if canonical is None:
            raise ValueError(f"Unsupported modifier: {part!r}")
        result.add(canonical)
    return result


def key_to_vk(key: str) -> tuple[int, bool]:
    """Return ``(virtual_key, needs_shift)`` for a key name or single character."""
    _require_windows()
    name = key.strip()
    if not name:
        raise ValueError("Empty key name")
    if name.upper() in _VK_NAMES:
        return _VK_NAMES[name.upper()], False
    if len(name) == 1:
        char = name
        base = char.lower() if char.isalpha() else _SHIFTED_TO_BASE.get(char, char)
        if base in _ASCII_VK:
            # For shortcuts shift state is irrelevant; do not inject it
            # automatically (Ctrl+Shift+G != Ctrl+G in EWB).
            return _ASCII_VK[base], False
        res = int(_user32.VkKeyScanW(char))
        if res == -1:
            raise ValueError(f"Key {key!r} cannot be mapped to a virtual key")
        vk = res & 0xFF
        shift_state = (res >> 8) & 0xFF
        return vk, bool(shift_state & 1)
    raise ValueError(f"Unsupported key: {key!r}")


# ---------------------------------------------------------------------------
# Process / window discovery
# ---------------------------------------------------------------------------

def _process_image(pid: int) -> str:
    if not IS_WINDOWS or pid <= 0:
        return ""
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def pid_alive(pid: int | None) -> bool:
    if not IS_WINDOWS or not pid:
        return False
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        code = DWORD()
        if _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return code.value == STILL_ACTIVE
        return False
    finally:
        _kernel32.CloseHandle(handle)


def _window_pid(hwnd: int) -> int:
    pid = DWORD()
    _user32.GetWindowThreadProcessId(HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def _window_text(hwnd: int) -> str:
    length = _user32.GetWindowTextLengthW(HWND(hwnd))
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(HWND(hwnd), buf, length + 1)
    return buf.value


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(HWND(hwnd), buf, len(buf))
    return buf.value


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not IS_WINDOWS:
        return None
    rect = RECT()
    if not _user32.GetWindowRect(HWND(hwnd), ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def _enumerate_top_level_windows() -> list[int]:
    handles: list[int] = []

    def _callback(hwnd: int, _lparam: int) -> bool:
        if _user32.IsWindowVisible(HWND(hwnd)) and _window_text(hwnd) != "":
            handles.append(int(hwnd))
        return True

    callback = _EnumWindowsProc(_callback)
    _user32.EnumWindows(callback, 0)
    return handles


def find_ewb_window(
    pid: int | None = None,
    title_hint: str = "electronics workbench",
) -> dict[str, Any] | None:
    """Locate the main EWB 5.12 top-level window.

    Selection strategy:

    1. If ``pid`` is given, only windows owned by that process are considered.
    2. Otherwise match ``WEWB32.EXE`` (process image or window class) or the
       window title containing ``title_hint`` (case-insensitive).
    3. Among candidates pick the largest visible window (the MDI frame; splash
       screens and popup instruments are smaller).
    """
    if not IS_WINDOWS:
        return None

    hint = title_hint.lower()
    best: dict[str, Any] | None = None
    best_area = 0

    for hwnd in _enumerate_top_level_windows():
        wpid = _window_pid(hwnd)
        if pid is not None and wpid != int(pid):
            continue

        title = _window_text(hwnd)
        klass = _window_class(hwnd)
        image = _process_image(wpid)
        exe = os.path.basename(image).lower()

        if pid is None:
            tl = title.lower()
            kl = klass.lower()
            matches = (
                hint in tl
                or "electronics workbench" in tl
                or "wewb32" in exe
                or "wewb32" in kl
                or "ewb512" in exe
            )
            if not matches:
                continue

        rect = get_window_rect(hwnd)
        if rect is None:
            continue
        left, top, right, bottom = rect
        width, height = right - left, bottom - top
        if width < 200 or height < 150:
            continue
        area = width * height
        if area <= best_area:
            continue

        best_area = area
        best = {
            "address": hex(hwnd),
            "handle": hwnd,
            "title": title,
            "class": klass,
            "pid": wpid,
            "exe": image,
            "at": [left, top],
            "size": [width, height],
        }
    return best


# ---------------------------------------------------------------------------
# Activation / keyboard
# ---------------------------------------------------------------------------

def bring_to_foreground(hwnd: int) -> bool:
    _require_windows()
    hwnd_c = HWND(hwnd)
    if _user32.IsIconic(hwnd_c):
        _user32.ShowWindow(hwnd_c, SW_RESTORE)

    foreground = _user32.GetForegroundWindow()
    current_thread = int(_kernel32.GetCurrentThreadId())
    attached: list[int] = []

    for thread_id in (
        _user32.GetWindowThreadProcessId(foreground, None) if foreground else 0,
        _user32.GetWindowThreadProcessId(hwnd_c, None),
    ):
        thread_id = int(thread_id)
        if thread_id and thread_id != current_thread:
            if _user32.AttachThreadInput(DWORD(current_thread), DWORD(thread_id), True):
                attached.append(thread_id)

    try:
        _user32.BringWindowToTop(hwnd_c)
        _user32.SetForegroundWindow(hwnd_c)
    finally:
        for thread_id in attached:
            _user32.AttachThreadInput(DWORD(current_thread), DWORD(thread_id), False)
    time.sleep(0.05)
    return int(_user32.GetForegroundWindow() or 0) == int(hwnd)


def send_shortcut(
    mods: str,
    key: str,
    hwnd: int | None = None,
) -> dict[str, Any]:
    """Send a keyboard shortcut to the EWB window (e.g. ``CTRL`` + ``G``)."""
    _require_windows()

    target = hwnd
    if target is None:
        window = find_ewb_window()
        if window is None:
            raise RuntimeError(
                "EWB window not found. Launch EWB first (open_in_ewb)."
            )
        target = int(window["handle"])

    bring_to_foreground(target)
    modifiers = parse_modifiers(mods)
    vk, needs_shift = key_to_vk(key)
    if needs_shift:
        modifiers.add("SHIFT")

    down = [_VK_NAMES[name] for name in _MODIFIER_ORDER if name in modifiers]
    for code in down:
        _user32.keybd_event(BYTE(code), 0, 0, 0)
    _user32.keybd_event(BYTE(vk), 0, 0, 0)
    _user32.keybd_event(BYTE(vk), 0, KEYEVENTF_KEYUP, 0)
    for code in reversed(down):
        _user32.keybd_event(BYTE(code), 0, KEYEVENTF_KEYUP, 0)

    return {
        "sent": True,
        "shortcut": "+".join([*[m for m in _MODIFIER_ORDER if m in modifiers], key]),
        "hwnd": hex(target),
    }


def close_window(hwnd: int) -> None:
    """Politely ask the window to close (``WM_CLOSE``)."""
    _require_windows()
    _user32.PostMessageW(HWND(hwnd), WM_CLOSE, 0, 0)


# ---------------------------------------------------------------------------
# Screenshots (zero-dependency PNG writer)
# ---------------------------------------------------------------------------

def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def write_png_rgba(path: pathlib.Path, width: int, height: int, rgba: bytes) -> pathlib.Path:
    """Write an 8-bit RGBA PNG without external dependencies."""
    if len(rgba) != width * height * 4:
        raise ValueError("RGBA buffer size does not match width*height*4")
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgba[y * stride : (y + 1) * stride])

    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    with path.open("wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        fh.write(_png_chunk(b"IHDR", ihdr))
        fh.write(_png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
        fh.write(_png_chunk(b"IEND", b""))
    return path


def _bgra_to_rgba(buf: bytes, width: int, height: int) -> bytes:
    out = bytearray(len(buf))
    for i in range(0, len(buf), 4):
        out[i] = buf[i + 2]
        out[i + 1] = buf[i + 1]
        out[i + 2] = buf[i]
        out[i + 3] = 255
    return bytes(out)


def _crop_bgra(buf: bytes, width: int, height: int, x: int, y: int, cw: int, ch: int) -> bytes:
    row_bytes = cw * 4
    out = bytearray(row_bytes * ch)
    for row in range(ch):
        src_start = ((y + row) * width + x) * 4
        dst_start = row * row_bytes
        out[dst_start : dst_start + row_bytes] = buf[src_start : src_start + row_bytes]
    return bytes(out)


def _bitmap_bits(mem_dc: HDC, bitmap: HBITMAP, width: int, height: int) -> bytes:
    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height  # top-down DIB
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = BI_RGB
    header.biSizeImage = width * height * 4
    info = BITMAPINFO()
    info.bmiHeader = header

    buffer = ctypes.create_string_buffer(width * height * 4)
    copied = _gdi32.GetDIBits(
        mem_dc,
        bitmap,
        0,
        height,
        buffer,
        ctypes.byref(info),
        0,
    )
    if copied == 0:
        raise RuntimeError("GetDIBits failed while capturing the EWB window")
    return buffer.raw


def _is_blank(raw: bytes) -> bool:
    # GDI screenshots are BGRA.  Treat "all black" / "all zero" as a failed
    # PrintWindow result that should be retried with a screen BitBlt.
    step = max(4, (len(raw) // 4096) // 4 * 4)
    for i in range(0, len(raw) - 3, step):
        if raw[i] or raw[i + 1] or raw[i + 2]:
            return False
    return True


def capture_window_png(hwnd: int, out_path: str | pathlib.Path) -> pathlib.Path:
    """Capture the client area of ``hwnd`` to a PNG file and return its path."""
    _require_windows()

    # A minimised window reports off-screen client coordinates; restore it so
    # PrintWindow/BitBlt use meaningful geometry.
    if _user32.IsIconic(HWND(hwnd)):
        _user32.ShowWindow(HWND(hwnd), SW_RESTORE)
        time.sleep(0.2)

    out = pathlib.Path(out_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    window_rect = RECT()
    if not _user32.GetWindowRect(HWND(hwnd), ctypes.byref(window_rect)):
        raise RuntimeError("GetWindowRect failed: the EWB window may have closed")

    client_rect = RECT()
    if not _user32.GetClientRect(HWND(hwnd), ctypes.byref(client_rect)):
        raise RuntimeError("GetClientRect failed: the EWB window may have closed")

    client_w = int(client_rect.right - client_rect.left)
    client_h = int(client_rect.bottom - client_rect.top)
    if client_w <= 0 or client_h <= 0:
        raise RuntimeError("EWB window has an empty client area")

    screen_rect = RECT(
        left=client_rect.left,
        top=client_rect.top,
        right=client_rect.right,
        bottom=client_rect.bottom,
    )
    if not _user32.ClientToScreen(HWND(hwnd), ctypes.byref(screen_rect)):
        raise RuntimeError("ClientToScreen failed")
    client_x = int(screen_rect.left)
    client_y = int(screen_rect.top)

    window_w = int(window_rect.right - window_rect.left)
    window_h = int(window_rect.bottom - window_rect.top)

    screen_dc = _user32.GetWindowDC(HWND(hwnd))
    if not screen_dc:
        raise RuntimeError("GetWindowDC failed")
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    bitmap = _gdi32.CreateCompatibleBitmap(screen_dc, window_w, window_h)
    if not mem_dc or not bitmap:
        _user32.ReleaseDC(HWND(hwnd), screen_dc)
        raise RuntimeError("Failed to allocate a GDI capture surface")

    old_obj = _gdi32.SelectObject(mem_dc, bitmap)
    selected = True
    try:
        printed = _user32.PrintWindow(HWND(hwnd), mem_dc, PW_RENDERFULLCONTENT)
        offset_x = client_x - int(window_rect.left)
        offset_y = client_y - int(window_rect.top)

        raw: bytes | None = None
        if printed:
            # GetDIBits requires the bitmap not to be selected into a DC.
            _gdi32.SelectObject(mem_dc, old_obj)
            selected = False
            full = _bitmap_bits(mem_dc, bitmap, window_w, window_h)
            if not _is_blank(full):
                raw = _crop_bgra(full, window_w, window_h, offset_x, offset_y, client_w, client_h)

        if raw is None:
            # Fallback: copy the visible pixels straight from the screen.
            if not selected:
                _gdi32.SelectObject(mem_dc, bitmap)
                selected = True
            _gdi32.BitBlt(
                mem_dc,
                0,
                0,
                client_w,
                client_h,
                screen_dc,
                offset_x,
                offset_y,
                SRCCOPY,
            )
            _gdi32.SelectObject(mem_dc, old_obj)
            selected = False
            raw = _bitmap_bits(mem_dc, bitmap, window_w, window_h)
            raw = _crop_bgra(raw, window_w, window_h, 0, 0, client_w, client_h)

        rgba = _bgra_to_rgba(raw, client_w, client_h)
        return write_png_rgba(out, client_w, client_h, rgba)
    finally:
        if selected:
            _gdi32.SelectObject(mem_dc, old_obj)
        _gdi32.DeleteObject(bitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(HWND(hwnd), screen_dc)
