"""Win32 window capture helper for grabbing real KSP 1.12.3 screenshots and video frames."""

import ctypes
from ctypes import wintypes
import logging
import pathlib
import time
from PIL import Image, ImageGrab


logger = logging.getLogger("window_capture")


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def find_ksp_hwnd() -> int | None:
    """Find the top-level HWND of Kerbal Space Program."""
    user32 = ctypes.windll.user32
    found_hwnds: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if "kerbal space program" in title.lower():
            found_hwnds.append(hwnd)
        return True

    user32.EnumWindows(enum_cb, 0)
    return found_hwnds[0] if found_hwnds else None


def capture_ksp_image(hwnd: int | None = None) -> Image.Image | None:
    """Capture the KSP window using Win32 PrintWindow (works even if partially covered),
    falling back to PIL ImageGrab on the window rectangle."""
    if hwnd is None:
        hwnd = find_ksp_hwnd()
    if hwnd is None:
        logger.warning("KSP window HWND not found for screenshot capture")
        return None

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        logger.warning("GetWindowRect failed for HWND=%s", hwnd)
        return None

    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width < 100 or height < 100:
        logger.warning("KSP window rect too small: %dx%d", width, height)
        return None

    # First try PrintWindow with PW_RENDERFULLCONTENT (2) for DirectX/Unity frames
    try:
        hwnd_dc = user32.GetWindowDC(hwnd)
        mfc_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        save_bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
        old_obj = gdi32.SelectObject(mfc_dc, save_bitmap)

        pw_ok = user32.PrintWindow(hwnd, mfc_dc, 2)
        if not pw_ok:
            pw_ok = user32.PrintWindow(hwnd, mfc_dc, 0)

        img = None
        if pw_ok:
            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD),
                    ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD),
                ]

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = width
            bmi.biHeight = -height  # top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0  # BI_RGB

            buf_size = width * height * 4
            pixel_buf = ctypes.create_string_buffer(buf_size)
            lines = gdi32.GetDIBits(
                mfc_dc, save_bitmap, 0, height, pixel_buf, ctypes.byref(bmi), 0
            )
            if lines > 0:
                img = Image.frombuffer(
                    "RGB", (width, height), pixel_buf, "raw", "BGRX", 0, 1
                ).copy()

        gdi32.SelectObject(mfc_dc, old_obj)
        gdi32.DeleteObject(save_bitmap)
        gdi32.DeleteDC(mfc_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)

        # Verify image is not completely black (some DX11 surfaces return black on PrintWindow)
        if img is not None:
            extrema = img.getextrema()
            max_val = max(hi for (_lo, hi) in extrema)
            if max_val > 10:
                return img
            logger.debug("PrintWindow returned dark frame (max=%d), falling back to ImageGrab", max_val)
    except Exception:
        logger.warning("PrintWindow capture raised exception, trying ImageGrab", exc_info=True)

    # Fallback: grab screen bbox of the KSP window
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE if minimized
        img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True)
        return img
    except Exception:
        logger.error("ImageGrab capture failed for KSP window", exc_info=True)
        return None


def is_whatsnew_visible(img: Image.Image) -> bool:
    """Detect whether the KSP 1.12 'On Final Approach' What's New dialog is open."""
    if img is None:
        return False
    rgb = img.convert("RGB")
    if rgb.size != (1280, 720):
        rgb = rgb.resize((1280, 720), Image.Resampling.BILINEAR)
    samples = [rgb.getpixel((372, y)) for y in range(380, 591, 5)]
    n = len(samples)
    mean_r = sum(p[0] for p in samples) / n
    mean_g = sum(p[1] for p in samples) / n
    mean_b = sum(p[2] for p in samples) / n
    visible = mean_r < 38.0 and mean_g < 45.0 and mean_b < 58.0
    logger.debug(
        "WhatsNew dialog sample mean RGB at (372, 380..590): (%.1f, %.1f, %.1f) -> visible=%s",
        mean_r,
        mean_g,
        mean_b,
        visible,
    )
    return visible


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _send_mouse_input(dx: int, dy: int, flags: int) -> int:
    user32 = ctypes.windll.user32
    inp = _INPUT()
    inp.type = 0  # INPUT_MOUSE
    inp.union.mi = _MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))


def _focus_window_attached(hwnd: int) -> None:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    cur_tid = kernel32.GetCurrentThreadId()
    ksp_tid = user32.GetWindowThreadProcessId(hwnd, None)
    fg_hwnd = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

    attached_fg = False
    attached_ksp = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if ksp_tid and ksp_tid != cur_tid:
            attached_ksp = bool(user32.AttachThreadInput(cur_tid, ksp_tid, True))
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        logger.warning("AttachThreadInput / SetForegroundWindow failed", exc_info=True)
    finally:
        if attached_ksp:
            user32.AttachThreadInput(cur_tid, ksp_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def dismiss_whatsnew_dialog(hwnd: int | None = None) -> bool:
    """Click the 'Закрыть' (Close) button of KSP 1.12's What's New dialog if visible."""
    if hwnd is None:
        hwnd = find_ksp_hwnd()
    if hwnd is None:
        logger.warning("Cannot dismiss What's New dialog: KSP window not found")
        return False

    user32 = ctypes.windll.user32
    # Enable DPI awareness so SetCursorPos / SendInput match physical screen pixels from ClientToScreen
    try:
        user32.SetProcessDPIAware()
    except Exception:
        logger.debug("SetProcessDPIAware skipped", exc_info=True)

    img = capture_ksp_image(hwnd=hwnd)
    if img is not None and not is_whatsnew_visible(img):
        logger.info("KSP What's New dialog is NOT present — view is unobstructed")
        return True

    for attempt in range(1, 4):
        crect = RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(crect)):
            return False
        pt_tl = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt_tl))
        cw = crect.right - crect.left
        ch = crect.bottom - crect.top

        # 'Закрыть' button center is at 67.2% width, 90.4% height
        btn_x = pt_tl.x + int(cw * 0.672)
        btn_y = pt_tl.y + int(ch * 0.904)

        _focus_window_attached(hwnd)
        time.sleep(0.15)

        sw = max(1, user32.GetSystemMetrics(0))
        sh = max(1, user32.GetSystemMetrics(1))
        if 0 <= btn_x < sw and 0 <= btn_y < sh:
            abs_x = int(round(btn_x * 65535.0 / max(1, sw - 1)))
            abs_y = int(round(btn_y * 65535.0 / max(1, sh - 1)))
            move_flags = 0x0001 | 0x8000  # MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
        else:
            vx = user32.GetSystemMetrics(76)
            vy = user32.GetSystemMetrics(77)
            vw = max(1, user32.GetSystemMetrics(78))
            vh = max(1, user32.GetSystemMetrics(79))
            abs_x = int(round((btn_x - vx) * 65535.0 / max(1, vw - 1)))
            abs_y = int(round((btn_y - vy) * 65535.0 / max(1, vh - 1)))
            move_flags = 0x0001 | 0x8000 | 0x4000  # + MOUSEEVENTF_VIRTUALDESK

        user32.SetCursorPos(btn_x, btn_y)
        sent_move = _send_mouse_input(abs_x, abs_y, move_flags)
        time.sleep(0.06)
        sent_down = _send_mouse_input(0, 0, 0x0002)  # MOUSEEVENTF_LEFTDOWN
        time.sleep(0.08)
        sent_up = _send_mouse_input(0, 0, 0x0004)  # MOUSEEVENTF_LEFTUP
        logger.info(
            "Attempt %d/3: sent SendInput click to 'Закрыть' at screen=(%d, %d) [move=%d, down=%d, up=%d]",
            attempt,
            btn_x,
            btn_y,
            sent_move,
            sent_down,
            sent_up,
        )
        time.sleep(0.4)
        after_img = capture_ksp_image(hwnd=hwnd)
        if after_img is not None and not is_whatsnew_visible(after_img):
            logger.info("What's New dialog dismissed cleanly on attempt %d/3!", attempt)
            return True

    logger.warning("What's New dialog still appeared visible after 3 dismiss attempts")
    return False


def save_ksp_screenshot(
    out_path: pathlib.Path, hwnd: int | None = None, jpeg_quality: int = 88
) -> bool:
    """Capture KSP window and save to PNG or JPEG."""
    img = capture_ksp_image(hwnd=hwnd)
    if img is None:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(out_path, format="JPEG", quality=jpeg_quality)
    else:
        img.save(out_path, format="PNG")
    logger.info("Saved KSP screenshot: %s (%dx%d)", out_path.name, img.width, img.height)
    return True
