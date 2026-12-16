"""Borrowing the pasteboard to paste text, and giving the user's back intact:
the counterpart of `win/selfdrive/clipboard.py`.

  - EVERY TYPE OF EVERY ITEM IS KEPT, not just text. A pasteboard holding an
    image or files is otherwise wiped by the paste and never comes back.
  - WHAT IS PASTED IS MARKED CONCEALED AND TRANSIENT (nspasteboard.org's
    types), which clipboard managers honour by not recording it: typed text
    can be a password. The restore is marked transient, so a manager does
    not record a second copy of what the user had already copied.
  - THE USER'S IS NOT PUT BACK OVER A NEWER COPY. If anything else wrote to
    the pasteboard while it was borrowed, that is left in place.
"""

from AppKit import NSPasteboard, NSPasteboardItem, NSPasteboardTypeString

from applog import log as _log


_CONCEALED = "org.nspasteboard.ConcealedType"
_TRANSIENT = "org.nspasteboard.TransientType"


def _saved(board):
    """Every item as a list of (type, data)."""
    items = []
    for item in board.pasteboardItems() or ():
        kept = []
        for kind in item.types() or ():
            data = item.dataForType_(kind)
            if data is not None:
                kept.append((kind, data))
        items.append(kept)
    return items


def _write(board, items, marks):
    board.clearContents()
    made = []
    for kept in items:
        item = NSPasteboardItem.alloc().init()
        for kind, data in kept:
            item.setData_forType_(data, kind)
        for mark in marks:
            item.setData_forType_(b"", mark)
        made.append(item)
    if made and not board.writeObjects_(made):
        _log("clipboard: the pasteboard refused what was written")
    return board.changeCount()


class Borrowed:
    """`with Borrowed(text) as borrowed:` puts `text` on the pasteboard for
    the length of the block, then puts the user's back. `restored` says
    whether it was."""

    def __init__(self, text):
        self._text = text
        self._board = NSPasteboard.generalPasteboard()
        self._saved = None
        self._ours = None
        self.restored = False

    def __enter__(self):
        self._saved = _saved(self._board)
        item = NSPasteboardItem.alloc().init()
        item.setString_forType_(self._text, NSPasteboardTypeString)
        item.setData_forType_(b"", _CONCEALED)
        item.setData_forType_(b"", _TRANSIENT)
        self._board.clearContents()
        self._board.writeObjects_([item])
        self._ours = self._board.changeCount()
        return self

    def __exit__(self, *exc):
        if self._board.changeCount() != self._ours:
            _log("clipboard: something else copied while it was borrowed, "
                 "so that is left in place")
            return False
        if self._saved:
            _write(self._board, self._saved, (_TRANSIENT,))
        else:
            self._board.clearContents()
        self.restored = True
        return False
