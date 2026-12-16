"""macOS's listen lock notice (`ui.notices`). wx.RichMessageDialog is wx's
own generic dialog here, a wx window that can be found and ended."""

import wx

from applog import log


def _notice(title):
    return next((window for window in wx.GetTopLevelWindows()
                 if isinstance(window, wx.Dialog)
                 and window.GetTitle() == title), None)


def log_front(title):
    notice = _notice(title)
    front = notice is not None and notice.IsActive()
    log(f"notice '{title}' up; {'it is' if front else 'it is not'} in front",
        name="voice")


def cancel(title):
    notice = _notice(title)
    if notice is not None and notice.IsModal():
        notice.EndModal(wx.ID_CANCEL)
