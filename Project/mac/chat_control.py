"""macOS's conversation control (`ui.chat_control`): wx's NSTextView, given
the styled text as one attributed string straight into its text storage,
which is what VoiceOver reads, links included."""

import objc
from AppKit import (
    NSBoldFontMask,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSFontManager,
    NSForegroundColorAttributeName,
    NSItalicFontMask,
    NSLinkAttributeName,
    NSMutableAttributedString,
)
from Foundation import NSURL

from chat.markdown import BOLD, CODE, ITALIC, PLAIN, speaker_line
from chat.rtf import TONES


def _text_view(chat):
    """wx's multiline control is an NSScrollView holding the text view."""
    return objc.objc_object(c_void_p=chat.GetHandle()).documentView()


def _colour(rgb):
    r, g, b = rgb
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r / 255, g / 255,
                                                      b / 255, 1.0)


def _styles(face, points, colours):
    """Each run style's (font, colour)."""
    base = NSFont.fontWithName_size_(face, points) or NSFont.systemFontOfSize_(points)
    manager = NSFontManager.sharedFontManager()
    bold = manager.convertFont_toHaveTrait_(base, NSBoldFontMask)
    text = _colour(colours["text"]) if colours else NSColor.textColor()
    styles = {PLAIN: (base, text), BOLD: (bold, text),
              ITALIC: (manager.convertFont_toHaveTrait_(base, NSItalicFontMask), text),
              CODE: (NSFont.monospacedSystemFontOfSize_weight_(points, 0.0), text)}
    for tone in TONES:
        styles[speaker_line(tone)] = (bold, _colour(colours[tone]) if colours else text)
    return styles


def _attributed(runs, face, points, colours, links, offset):
    styles = _styles(face, points, colours)
    out = NSMutableAttributedString.alloc().init()
    out.beginEditing()
    for text, style in runs:
        font, colour = styles.get(style, styles[PLAIN])
        out.appendAttributedString_(
            NSMutableAttributedString.alloc().initWithString_attributes_(
                text, {NSFontAttributeName: font,
                       NSForegroundColorAttributeName: colour}))
    for anchor in links:
        url = NSURL.URLWithString_(anchor.item.url)
        if url is not None:
            out.addAttribute_value_range_(
                NSLinkAttributeName, url,
                (anchor.start - offset, anchor.end - anchor.start))
    out.endEditing()
    return out


def prepare(chat):
    pass


def replace(chat, runs, face, points, colours, links):
    _text_view(chat).textStorage().setAttributedString_(
        _attributed(runs, face, points, colours, links, 0))


def append(chat, runs, face, points, colours, links):
    """Appending to the storage leaves the view's selection where it was."""
    storage = _text_view(chat).textStorage()
    storage.appendAttributedString_(
        _attributed(runs, face, points, colours, links, storage.length()))


# How long after a fresh message box takes focus it is given its label.
# Labelled before focus lands, VoiceOver announces "Message:, edit text" at
# every send; labelled 100 or 500 ms after, only "edit text", and the box
# still reads as "Message:" when the user comes back to it
# (DevTools/empty_box_probe.py, VoiceOver on macOS 26.7.3).
_LABEL_AFTER_MS = 300


def empty_sent(box, fresh):
    """A FRESH BOX TAKES THE SENT ONE'S PLACE, because VoiceOver reads the
    text deleted from the box it is on however that box is emptied: wx's
    SetValue, the text view's setString or storage, select-and-delete, with
    the box hidden from VoiceOver meanwhile, and with any value, selection,
    focus, title or text-edit notification after. Cutting the read-back off
    with Control taps works only at the moment VoiceOver starts it, which
    depends on the voice, and its audio output stays on 2.5 to 3 s past
    speech, so that moment cannot be watched for either. A box VoiceOver has
    never seen has no text to read back.

    The old box is hidden from VoiceOver at once and destroyed once the
    event that sent it has finished with it. A user who would rather hear
    the message back than "edit text" turns on `settings.SPEAK_SENT`, and
    the same box is emptied."""
    import wx

    import settings
    from mac import control_names

    if settings.SPEAK_SENT.get():
        box.SetValue("")
        return box
    label = _text_view(box).accessibilityLabel()
    _text_view(box).setAccessibilityElement_(False)
    box.Hide()
    new = fresh()
    try:
        _take_key_view_place(box, new)
    except Exception as exc:
        # Never at the cost of the send: the message is already on its way.
        from applog import log
        log(f"message box: key view loop not moved: {exc!r}")
    new.SetFocus()
    wx.CallAfter(box.Destroy)
    if label:
        wx.CallLater(_LABEL_AFTER_MS, lambda: new and control_names._name(
            new, str(label)))
    return new


def _subviews(view):
    yield view
    for child in view.subviews() or ():
        yield from _subviews(child)


def _take_key_view_place(old, new):
    """Put the new box where the old one was in AppKit's key view loop.

    TAB OUT OF THE WEB VIEW FOLLOWS APPKIT'S nextKeyView, not wx's tab
    order, and left alone that still names the old box, hidden, so Tab
    would go from the conversation straight to Send. wx's own order is set
    by `fresh()`."""
    from applog import log

    outer = objc.objc_object(c_void_p=old.GetHandle())
    gone = set(_subviews(outer))
    view = _text_view(new)
    # What followed the old box as a whole: views inside it point at one
    # another, and go with it.
    following = next((v.nextKeyView() for v in (outer, _text_view(old))
                      if v.nextKeyView() is not None
                      and v.nextKeyView() not in gone), None)
    window = view.window()
    pointed = 0
    if window is not None:
        for each in _subviews(window.contentView()):
            if each not in gone and each.nextKeyView() in gone:
                each.setNextKeyView_(view)
                pointed += 1
    if following is not None:
        view.setNextKeyView_(following)
    log(f"message box: {pointed} key views moved to the fresh box, "
        f"followed by {type(following).__name__ if following else 'nothing'}")


def text_at(chat, start, end):
    return str(_text_view(chat).textStorage().string()
               .substringWithRange_((start, end - start)))


def running_readers():
    """Neither Narrator nor JAWS runs on a Mac."""
    return set()


def first_responder(window):
    """AppKit's first responder's class: what Tab moves on from, which wx's
    FindFocus does not show once AppKit has handed the keyboard to the
    window itself."""
    view = objc.objc_object(c_void_p=window.GetHandle())
    ns_window = view.window()
    responder = ns_window.firstResponder() if ns_window is not None else None
    return type(responder).__name__ if responder is not None else None
