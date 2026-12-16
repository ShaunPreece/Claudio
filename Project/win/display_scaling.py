"""Windows' display scaling (`display_scaling`)."""


def declare():
    """Declare per-monitor DPI awareness, BEFORE any window exists.

    A DPI-unaware process is drawn at 96 DPI and stretched by DWM, soft and at
    half resolution on a 200% display. Per-monitor V2 gives real pixels, and
    wxWidgets 3.2 rescales a window dragged between monitors.

    Awareness is per-process, settable once, and a window created earlier
    keeps the old setting. Newest API first, each older one a coarser
    fallback: PerMonitorV2 (Windows 10 1703+), per-monitor (8.1+), system. A
    manifest declaring awareness makes all three fail harmlessly."""
    import ctypes

    try:
        # -4 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2. The parameter is a
        # HANDLE: without argtypes ctypes sends 32 bits, the call always
        # fails, and the process silently drops to the fallback below.
        set_context = ctypes.WinDLL("user32").SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_ssize_t]
        set_context.restype = ctypes.c_bool
        if set_context(-4):
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        # 2 = PROCESS_PER_MONITOR_DPI_AWARE
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return "unaware"
