"""macOS's acting channel (`selfdrive.channel`): the Mac counterpart of
`win/selfdrive/native.py`. Bringing a window forward, opening apps and
addresses, pressing a numbered control and filling in a field go through
the accessibility API; keys, typing, clicks, drags and scrolls are posted
events (`keyboard`), which go to the app in front.

  - AN ACCESSIBILITY ACTION NEEDS NO FOCUS. AXPress and a set AXValue reach
    a window behind others, and the user's own app keeps the front
    (DevTools/ax_action_probe.py), so `activate` and `set_field` do not ask
    for the target to be in front, as posted keys will.
  - POSTED INPUT GOES TO THE APP IN FRONT, so every posted step refuses a
    target that is not (`_require_front`).
  - A KEY IS JUDGED BY THE FOCUSED ELEMENT (`focus.Focus`): where it is, its
    value and its selection, falling back to the window's witness.
  - A POINTER GESTURE NEVER CLAIMS TO HAVE LANDED: a miss changes the window
    as readily as a hit. Pictures of the window are not compared here, as
    Windows' `capture.moved` compares them, so its evidence is the window's
    controls.
  - A CONTROL THAT ANSWERS FOR ITSELF IS BELIEVED FIRST: a checkbox's value,
    a row's selection, a field's text read back. Otherwise the window is
    compared before and after (`_witness`), and unchanged is "no evidence",
    never "did not land".
"""

import math
import os
import time

from AppKit import NSURL, NSBundle, NSRunningApplication, NSWorkspace

from applog import log as _log
from mac import main_thread
from mac.speech_channels import voiceover_on
from selfdrive.channel import (
    INTERRUPTED,
    LEFT_FRONT,
    LOST_FOCUS,
    MOST_PRESSES,
    MOVED,
    NO_CHANGE,
    NO_EVIDENCE,
    NOT_SENT,
    ActionResult,
    ChannelError,
)
from selfdrive.names import opening_item

from . import apps, ax, clipboard, keyboard, menu_extras
from .desktop import DesktopChannel
from .focus import Focus
from .focus import naming as _naming


# How long a press is given to show in the window, and how often it is
# looked at meanwhile. Picked, not measured: a press in Safari changed the
# tree within 0.12 s.
_SETTLE_FOR = 1.0
_SETTLE_POLL = 0.1
# How long an app or a page is given to put up a window.
_WINDOW_WAIT = 20.0
_WINDOW_POLL = 0.4
# How long a menu bar icon's press is given to show a window, and how long
# its menu is given to open, before its menu's Open item is looked for.
_EXTRA_PRESS_WAIT = 4.0
_MENU_WAIT = 0.5
# How long bringing a window forward is given to show.
_FRONT_WAIT = 2.0

# How long a posted key is given to move focus or change the focused element.
_FOCUS_SETTLE = 0.6
_FOCUS_POLL = 0.03
# How long typing waits for each character to show in the field before
# sending the next anyway, and the gap used when the field cannot be read.
_KEY_ARRIVAL = 1.0
_KEY_GAP = 0.02
# The gap between the presses of a repeated key where focus cannot be read:
# long enough for a press that closes the window to have done so before the
# next one is sent. Picked, not measured.
_UNREAD_PRESS_GAP = 0.15
# Text longer than this is pasted rather than typed.
_PASTE_OVER = 30
# How long a paste is given to show before the user's clipboard goes back.
_PASTE_WAIT = 2.0
# How long the pointer rests on a point before a click, so a hover effect is
# drawn before the "before" reading.
_HOVER_FOR = 0.15
# A drag shorter than this, in points, arrives as a click. AppKit's own drag
# threshold is a few points; picked above it.
_DRAG_LEAST = 6
_DRAG_STEPS = 24
_DRAG_STEP_PAUSE = 0.012
_DRAG_HOLD = 0.15

# Roles that take no typing: text sent to one is lost, and its letters may
# fire the window's key equivalents.
_TAKES_NO_TEXT = {"AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton",
                  "AXMenuButton", "AXDisclosureTriangle", "AXLink",
                  "AXMenuItem"}

# How many steps `_step_towards` takes at most: a slider of 0 to 100 in ones.
_MOST_STEPS = 100
# The attributes a control answers for itself with, in the order tried.
_OWN_STATE = ("AXValue", "AXSelected", "AXExpanded", "AXDisclosing")
# Actions that press, best first. A row offers none of them and is chosen
# by selecting it (System Settings' sidebar).
_PRESSES = ("AXPress", "AXConfirm", "AXPick", "AXOpen")
# Roles AXConfirm is Return to rather than a press. In a dialog it can work
# the default button.
_FIELDS = {"AXTextField", "AXTextArea"}


def _actions(element):
    err, names = ax.ax.AXUIElementCopyActionNames(element, None)
    return set(names or ()) if err == ax.ax.kAXErrorSuccess else set()


def _settable(element, attribute):
    err, settable = ax.ax.AXUIElementIsAttributeSettable(element, attribute,
                                                         None)
    return err == ax.ax.kAXErrorSuccess and bool(settable)


def _first_focusable_cell(row, role):
    """The first cell of a row that takes focus, or None for anything but a
    row. A web page's grid row (role="row" of role="grid") takes neither
    selection nor focus; its cells take focus."""
    if role != "AXRow":
        return None
    return next((cell for cell in ax.read(row, "AXChildren") or ()
                 if ax.read(cell, "AXRole") == "AXCell"
                 and _settable(cell, "AXFocused")), None)


def _typed_value(role, text):
    """What AXValue takes for `text`: a number for a slider or a stepper,
    which refuse text, and the text itself elsewhere. None for a number
    that is not one."""
    if role not in ("AXSlider", "AXIncrementor"):
        return text
    try:
        return float(text)
    except ValueError:
        return None


def _reads_as(shown, text):
    """Whether a field shows what was put in, a number as a number: a slider
    set to 70 reads back 70.0."""
    if shown == text:
        return True
    try:
        return float(shown) == float(text)
    except (TypeError, ValueError):
        return False


def _stepper_beside(element):
    """The stepper beside a field, which is the field's partner: the one
    sharing its name, or else the only one beside it."""
    parent = ax.read(element, "AXParent")
    steppers = [child for child in ax.read(parent, "AXChildren") or ()
                if ax.read(child, "AXRole") == "AXIncrementor"] if (
        parent is not None) else []
    name = ax.name_of(element)
    return next((stepper for stepper in steppers
                 if name and ax.name_of(stepper) == name),
                steppers[0] if len(steppers) == 1 else None)


def _own_state(element):
    return tuple(ax.read(element, attribute) for attribute in _OWN_STATE)


class NativeChannel(DesktopChannel):
    """Acts in other apps through the accessibility API."""

    name = "accessibility"
    acts = True

    def __init__(self):
        super().__init__()
        # The apps, by pid, whose fields have ignored a write to
        # AXSelectedText: typing there goes straight to the paste rather
        # than waiting `_PASTE_WAIT` in every field to learn it again.
        # Safari's web fields, plain ones included, accept the write with
        # no error and show nothing.
        self._insert_ignored = set()

    # ---- the window as a whole -------------------------------------------

    def _witness(self, window):
        """What the window looks like, for telling whether an action did
        anything: its title, its numbered controls with their states, which
        element has focus, which windows its app has, and its words. THE
        WORDS COUNT: an app often answers only in text, such as a status
        line, and that alone changing is the action having landed."""
        try:
            found = ax.read_window(window.element, window.app)
            words, _cut = ax.read_text(window.element)
        except ax.AxError:
            return None
        return (ax.name_of(window.element),
                tuple((item.control, item.name, item.state, item.enabled)
                      for item in found),
                ax.read(window.app, "AXFocusedUIElement"),
                frozenset(ax.read(window.app, "AXWindows") or ()),
                tuple(words))

    def _settled_witness(self, window, before):
        """The witness once it has changed, or after `_SETTLE_FOR` if it
        does not."""
        deadline = time.monotonic() + _SETTLE_FOR
        after = self._witness(window)
        while after == before and time.monotonic() < deadline:
            time.sleep(_SETTLE_POLL)
            after = self._witness(window)
        return after

    def _closed(self, window, what):
        """The target window has closed. A window its app puts in front
        instead becomes the target: on a Mac an app's first window can be a
        panel, such as TextEdit's Open, whose New Document closes it and opens
        the document, and a drive left on the closed panel refuses every
        step after it."""
        deadline = time.monotonic() + _SETTLE_FOR
        while True:
            element = ax.read(window.app, "AXFocusedWindow")
            if (element is not None and element != window.element
                    and ax.alive(element)
                    and ax.read(element, "AXRole") == "AXWindow"):
                opened = self._target_of(element)
                _log(f"{what}: the window closed, {opened.name!r} in front")
                return ActionResult(
                    True, MOVED,
                    f"{what}, and the window closed. {opened.name} is in "
                    f"front in its place, and is now the target.",
                    opened=opened)
            if time.monotonic() >= deadline:
                return ActionResult(True, MOVED,
                                    f"{what}, and the window closed.")
            time.sleep(_SETTLE_POLL)

    def _opened(self, window, before, what):
        """A window the action opened, now in front, which becomes the
        target, as a closed one's replacement does (`_closed`): focus is in
        it, and a drive left on the old window acts there. A document from
        Command+N, and a dialog that is a window of its own; when that
        closes, `_closed` hands the drive back to the window in front."""
        if before is None:
            return None
        element = ax.read(window.app, "AXFocusedWindow")
        if (element is None or element == window.element
                or element in before[3]
                or ax.read(element, "AXRole") != "AXWindow"):
            return None
        opened = self._target_of(element)
        _log(f"{what}: opened {opened.name!r} in front")
        return ActionResult(
            True, MOVED, f"{what}, and it opened {opened.name}, which is in "
            f"front and is now the target.", opened=opened)

    def _verdict(self, window, before, what):
        after = self._settled_witness(window, before)
        if not ax.alive(window.element):
            return self._closed(window, what)
        opened = self._opened(window, before, what)
        if opened is not None:
            return opened
        if before is None or after is None:
            return ActionResult(None, NO_EVIDENCE,
                                f"{what}, and there was no way to check it.",
                                action=what)
        if before != after:
            return ActionResult(True, MOVED, f"{what}, and the window changed.")
        return ActionResult(None, NO_EVIDENCE,
                            f"{what}, but nothing observable changed.",
                            action=what)

    # ---- bringing forward and opening ------------------------------------

    def focus(self, target):
        """Bring the window forward, or report that it already was. Already
        in front is a success: reported as a failure, a run talks itself out
        of continuing."""
        window = self._windows.get(str(target.key))
        if window is None or window.pid != os.getpid():
            window = self._window(target)
        # CLAUDIO'S OWN WINDOW ON THE MAIN THREAD: an accessibility call on
        # this process's own window runs in this process, on the calling
        # thread, and AppKit stops the app when a window is ordered off the
        # main thread. The handback is the one time a drive raises it.
        on_main = (main_thread.on_main if window.pid == os.getpid()
                   else lambda work: work())
        if on_main(lambda: self._holds_front(window)):
            return ActionResult(True, MOVED, "It was already at the front.")
        # The app first and then its window: macOS brings apps forward, and
        # the app's own last window would come up with it. THROUGH THE
        # ACCESSIBILITY API: since macOS 14 NSRunningApplication's activate
        # is ignored unless the caller is in front, and a drive is usually
        # behind the app it drives.
        on_main(lambda: self._bring_forward(window))
        deadline = time.monotonic() + _FRONT_WAIT
        while time.monotonic() < deadline:
            if on_main(lambda: self._holds_front(window)):
                return ActionResult(True, MOVED, "It is now at the front.")
            time.sleep(_SETTLE_POLL)
        _log(f"focus: {target.name!r} did not come forward; front is "
             f"{self.front_name()!r}")
        return ActionResult(
            False, NO_CHANGE,
            "macOS would not bring it forward. Something modal may be "
            "holding the front.")

    def refocus(self, target, focus):
        """THE SAME ELEMENT, THEN ROLE AND NAME. A web page can rebuild a
        control while the user reads it, which makes it a new element; the
        same role and name, found once in the window, is the same control to
        the user. Found twice is not guessed between, as on Windows
        (`win.selfdrive.uia.refocus`)."""
        try:
            window = self._window(target)
        except ChannelError:
            return False
        element = focus.element if ax.alive(focus.element) else None
        if element is None and focus.name:
            named = [found for found in ax.walk_all(window.element)
                     if ax.read(found, "AXRole") == focus.ax_role
                     and ax.name_of(found) == focus.name]
            element = named[0] if len(named) == 1 else None
        if element is None:
            _log(f"refocus: {focus.name!r} is not in the window")
            return False
        err = ax.ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        deadline = time.monotonic() + _SETTLE_FOR
        while ax.read(element, "AXFocused") is not True:
            if time.monotonic() >= deadline:
                _log(f"refocus: {focus.name!r} would not take focus, "
                     f"error {err}")
                return False
            time.sleep(_SETTLE_POLL)
        return True

    @staticmethod
    def _bring_forward(window):
        ax.ax.AXUIElementSetAttributeValue(window.app, "AXFrontmost", True)
        ax.ax.AXUIElementPerformAction(window.element, "AXRaise")
        ax.ax.AXUIElementSetAttributeValue(window.element, "AXMain", True)

    def _holds_front(self, window):
        """The window, or a sheet or dialog of its app, is in front."""
        pid, _app, focused = self._front()
        if pid != window.pid or focused is None:
            return False
        return focused == window.element or ax.read(
            window.element, "AXMain") is True

    def _all_windows(self):
        found = set()
        for running in self._apps():
            app = ax.app_element(running.processIdentifier())
            found.update(ax.read(app, "AXWindows") or ())
        return found

    def _new_window(self, before, wait=_WINDOW_WAIT):
        """The first window, of any app, that was not in `before`, waiting
        up to `wait`; None if none came."""
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(_WINDOW_POLL)
            for running in self._apps():
                app = ax.app_element(running.processIdentifier())
                for element in ax.read(app, "AXWindows") or ():
                    if element not in before and \
                            ax.read(element, "AXRole") == "AXWindow":
                        return element
        return None

    def launch(self, path):
        """Start an app and wait for its window, which can take seconds and
        is announced by nothing. An app already running is brought forward
        and may open no new window, so that is reported as no evidence."""
        if not os.path.exists(path):
            raise ChannelError(f"There is no app at {path}.")
        before = self._all_windows()
        if not NSWorkspace.sharedWorkspace().openURL_(
                NSURL.fileURLWithPath_(path)):
            raise ChannelError("macOS would not start it.")
        element = self._new_window(before)
        if element is None:
            return ActionResult(
                None, NO_EVIDENCE,
                "it was started, but no new window appeared in "
                f"{_WINDOW_WAIT:g} seconds. If it was already running, it "
                "may have come forward with the windows it had.")
        title = ax.name_of(element)
        _log(f"launch: new window {title!r}")
        return ActionResult(True, MOVED, _opened(element, title),
                            opened=self._target_of(element))

    @staticmethod
    def _browser_windows(bundle_id):
        """{window: title} for every window of the browser `bundle_id`."""
        found = {}
        if not bundle_id:
            return found
        for running in NSRunningApplication\
                .runningApplicationsWithBundleIdentifier_(bundle_id):
            app = ax.app_element(running.processIdentifier())
            for element in ax.read(app, "AXWindows") or ():
                found[element] = ax.name_of(element)
        return found

    def launch_url(self, url):
        """Open a web address in the user's own default browser, and wait for
        a window of it to appear or retitle: a new tab in a window already
        open changes only that window's title. Whether the browser came to
        the front is not the evidence, because macOS may leave it behind."""
        address = NSURL.URLWithString_(url)
        if address is None or not address.scheme():
            raise ChannelError(f"{url} is not a web address.")
        browser = apps.default_browser_path()
        bundle_id = (NSBundle.bundleWithPath_(browser).bundleIdentifier()
                     if browser else None)
        before = self._browser_windows(bundle_id)
        if not NSWorkspace.sharedWorkspace().openURL_(address):
            raise ChannelError("macOS would not open that address.")
        deadline = time.monotonic() + _WINDOW_WAIT
        while bundle_id and time.monotonic() < deadline:
            time.sleep(_WINDOW_POLL)
            now = self._browser_windows(bundle_id)
            changed = next((window for window, title in now.items()
                            if before.get(window) != title), None)
            if changed is None:
                # A page already open in a tab: the browser switches to that
                # tab and nothing retitles, so the window is known by the
                # address its page shows.
                changed = next((window for window in now
                                if _shows_address(window, address)), None)
            if changed is not None:
                # THE ADDRESS, NOT THE WINDOW TITLE, which can still be the
                # old page's while the new one loads. The window becomes the
                # target, as an app's new window does (`launch`).
                return ActionResult(True, MOVED, f"opened {url} in the browser",
                                    opened=self._target_of(changed))
        return ActionResult(
            None, NO_EVIDENCE,
            "the address was handed to the browser, but none of its windows "
            f"changed in {_WINDOW_WAIT:g} seconds.")

    # ---- the menu bar's icons --------------------------------------------

    def list_tray(self):
        return [extra.label for extra in menu_extras.extras()]

    def tray_icon_of(self, label, path):
        """By the app it belongs to, never by name: a menu bar icon is named
        after its app, so "Claudio" would match "Claudio Dev", another app
        entirely, which the name rule does on Windows for an icon whose
        tooltip adds a status after the name."""
        wanted = os.path.realpath(path).rstrip("/")
        for extra in menu_extras.extras():
            running = NSRunningApplication.\
                runningApplicationWithProcessIdentifier_(extra.pid)
            url = running.bundleURL() if running else None
            if url and os.path.realpath(str(url.path())).rstrip("/") == wanted:
                return extra.label
        return None

    def _shown(self, pid, before, wait):
        """A window that appeared, or the app `pid` coming to the front with
        a window it already had, within `wait`: (window, how) or None."""
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            element = self._new_window(before, wait=_WINDOW_POLL)
            if element is not None:
                return element, "opened"
            front, _app, focused = self._front()
            if front == pid and focused is not None:
                return focused, "brought forward"
        return None

    def open_from_tray(self, label):
        """Open a running app's window from its menu bar icon: the icon's
        press first, then its menu's Open or Show item for an app whose icon
        opens a menu."""
        extra = menu_extras.find(label)
        if extra is None:
            raise ChannelError(f"There is no {label} icon in the menu bar now.")
        before = self._all_windows()
        err = ax.ax.AXUIElementPerformAction(extra.element, "AXPress")
        _log(f"open_from_tray: pressed {label!r}, error {err}")
        shown = self._shown(extra.pid, before, _EXTRA_PRESS_WAIT)
        if shown is not None:
            return self._opened_from_extra(shown, "from its menu bar icon")
        deadline = time.monotonic() + _MENU_WAIT
        menu = menu_extras.open_menu(extra)
        while menu is None and time.monotonic() < deadline:
            time.sleep(_SETTLE_POLL)
            menu = menu_extras.open_menu(extra)
        if menu is None:
            return _extra_miss(label, "and it put up no menu either")
        items = menu_extras.menu_items(menu)
        item = opening_item(list(items), label)
        if item is None:
            ax.ax.AXUIElementPerformAction(menu, "AXCancel")
            offered = ", ".join(items) or "nothing that could be read"
            return _extra_miss(label, f"and its menu has no Open or Show "
                                      f"item. It offers: {offered}")
        ax.ax.AXUIElementPerformAction(items[item], "AXPress")
        shown = self._shown(extra.pid, before, _WINDOW_WAIT)
        if shown is None:
            return _extra_miss(label, f"and choosing {item} in its menu "
                                      f"brought none forward either")
        return self._opened_from_extra(shown, f"through {item} in its menu")

    def _opened_from_extra(self, shown, how):
        element, what = shown
        title = ax.name_of(element)
        _log(f"open_from_tray: {what} {title!r} {how}")
        return ActionResult(True, MOVED,
                            f"{what} {title or 'its window'} {how}",
                            opened=self._target_of(element))

    # ---- numbered controls -----------------------------------------------

    def _element(self, target, index):
        window = self._window(target)
        try:
            element = ax.element_at(window.element, window.app, index,
                                    self._expected(target, index))
        except ax.AxError as exc:
            raise ChannelError(f"Nothing was done: {exc}")
        return window, element

    def activate(self, target, index):
        """Press the numbered control, choose it when it is a row or a tab
        that is chosen rather than pressed, or put focus in it when it is a
        field, which offers neither."""
        window, element = self._element(target, index)
        naming = _naming(element)
        if ax.read(element, "AXEnabled") is False:
            raise ChannelError(f"Nothing was done: {naming} is unavailable.")
        offered = _actions(element)
        is_field = ax.read(element, "AXRole") in _FIELDS
        if is_field:
            offered.discard("AXConfirm")
        press = next((name for name in _PRESSES if name in offered), None)
        numbered = self.numbered(target, index)
        if numbered and numbered[0] == ax.OPTION:
            # A combo box's item is a text field offering AXConfirm, which
            # it refuses: an option is chosen, never pressed. Its own role
            # would name it "text field", so it is named as the reading did.
            press = None
            is_field = False
            naming = f"option '{numbered[1]}'" if numbered[1] else "option"
        before = self._witness(window)
        state_before = _own_state(element)
        if ax.read(element, "AXRole") == "AXComboBox":
            toggled = self._toggle_combo(window, element, naming, before)
            if toggled is not None:
                return toggled
        if is_field and _settable(element, "AXFocused"):
            # A FIELD IS FOCUSED, NEVER PRESSED. Safari's web text fields
            # offer AXPress, which leaves focus where it was, so the next
            # typing went to whichever field had it before.
            return self._focus_in(element, naming)
        if press is not None:
            what = f"pressed {naming}"
            err = ax.ax.AXUIElementPerformAction(element, press)
        elif _settable(element, "AXSelected"):
            what = f"chose {naming}"
            err = ax.ax.AXUIElementSetAttributeValue(element, "AXSelected",
                                                     True)
        elif ax.read(element, "AXRole") == "AXDisclosureTriangle" and (
                _settable(element, "AXFocused")):
            return self._open_by_key(target, element, naming)
        elif _settable(element, "AXFocused"):
            return self._focus_in(element, naming)
        else:
            raise ChannelError(
                f"Nothing was done: {naming} offers no way to press or "
                f"choose it. Use see and click it instead.")
        _log(f"activate: {what}, error {err}")
        if err not in (ax.ax.kAXErrorSuccess,
                       ax.ax.kAXErrorCannotComplete):
            # kAXErrorCannotComplete comes back from a press that opened a
            # menu or a dialog the app was still putting up when it answered,
            # so it is judged by what happened, not refused.
            return ActionResult(False, NO_CHANGE,
                                f"{naming} refused it (error {err}).")
        role = self._numbered_role(target, index, element)
        if ax.alive(element):
            changed = self._state_changed(element, role, state_before, what)
            focusable = (element if _settable(element, "AXFocused")
                         else _first_focusable_cell(element, role))
            if changed is None and (press is None or role in (
                    ax.OPTION, "AXRow")) and focusable is not None:
                # A web page's own tree, grid or list box takes AXSelected
                # and ignores it: selection there follows focus. A grid's row
                # takes no focus at all, only its cells do.
                ax.ax.AXUIElementSetAttributeValue(focusable, "AXFocused",
                                                   True)
                what = f"{what} by moving focus to it"
                changed = self._state_changed(element, role, state_before,
                                              what, wait=True)
                if changed is None and focusable is not element and (
                        ax.read(focusable, "AXFocused") is True):
                    return ActionResult(True, MOVED,
                                        f"{what}: focus is in its first cell.")
            if changed is not None:
                return changed
        return self._verdict(window, before, what)

    def _toggle_combo(self, window, element, naming, before):
        """Open an AppKit combo box's list, or close it when open. Setting
        AXExpanded is accepted and reads back true while the list stays
        shut, so it opens by its own arrow button, the one way that shows
        the list; the button does not close it again, so closing is by
        AXExpanded. None for a combo box with no button of its own, such as
        a web page's, which is pressed like anything else. `before` is the
        window's witness from before the step."""
        if ax.read(element, "AXExpanded") is True:
            what = f"closed {naming}"
            err = ax.ax.AXUIElementSetAttributeValue(element, "AXExpanded",
                                                     False)
        else:
            button = next((child for child in ax.read(element, "AXChildren")
                           or () if ax.read(child, "AXRole") == "AXButton"),
                          None)
            if button is None:
                return None
            what = f"opened {naming}"
            err = ax.ax.AXUIElementPerformAction(button, "AXPress")
        _log(f"activate: {what}, error {err}")
        if err != ax.ax.kAXErrorSuccess:
            return ActionResult(False, NO_CHANGE,
                                f"{naming} refused it (error {err}).")
        return self._verdict(window, before, what)

    def _numbered_role(self, target, index, element):
        """The role the reading gave the number, which for an option in a
        list box is one no element reports (`ax.OPTION`)."""
        numbered = self._numbered.get(str(target.key), {}).get(index)
        return numbered[0] if numbered else ax.read(element, "AXRole")

    @staticmethod
    def _state_changed(element, role, before, what, wait=False):
        """The result when the element's own state now differs from
        `before`, else None. `wait` gives it time to change."""
        deadline = time.monotonic() + (_SETTLE_FOR if wait else 0)
        while True:
            after = _own_state(element)
            if after != before and any(value is not None for value in after):
                state = ax._state_words(element, role)
                return ActionResult(
                    True, MOVED, f"{what}, and it is now {state}." if state
                    else f"{what}, and it changed.")
            if time.monotonic() >= deadline:
                return None
            time.sleep(_SETTLE_POLL)

    def _open_by_key(self, target, element, naming):
        """A web page's summary, which offers no press and whose expanded
        state cannot be set: focused, then opened or closed with Return, as
        the user would. Posted input, so the target must be in front, and
        focus must have arrived: Return goes to whatever has it, and can
        submit a form."""
        window = self._require_front(target)
        focused = self._focus_in(element, naming)
        if not focused.landed:
            return focused
        # Read once focus is there, so its move is not taken for the key's
        # doing.
        before = self._witness(window)
        state_before = _own_state(element)
        keyboard.press(*keyboard.parse_key("return"))
        what = f"pressed Return on {naming}"
        _log(f"activate: {what}")
        changed = self._state_changed(element, "AXDisclosureTriangle",
                                      state_before, what, wait=True)
        return changed or self._verdict(window, before, what)

    @staticmethod
    def _focus_in(element, naming):
        """Put focus in a field. Says so whether or not it was there
        already: either way the next key goes to it."""
        err = ax.ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        _log(f"activate: focus to {naming}, error {err}")
        deadline = time.monotonic() + _SETTLE_FOR
        while ax.read(element, "AXFocused") is not True:
            if time.monotonic() >= deadline:
                return ActionResult(False, NO_CHANGE,
                                    f"{naming} would not take focus.")
            time.sleep(_SETTLE_POLL)
        return ActionResult(True, MOVED, f"focus is in {naming}.")

    def focus_field(self, target, index):
        _window, element = self._element(target, index)
        naming = _naming(element)
        if not _settable(element, "AXFocused"):
            raise ChannelError(f"Nothing was done: {naming} cannot take "
                               f"focus.")
        return self._focus_in(element, naming)

    def set_field(self, target, index, text):
        """Put text into the numbered field without typing it, and read it
        back. A field that accepts the write and shows something else, as a
        web field can, is reported as not taking it."""
        window, element = self._element(target, index)
        naming = _naming(element)
        if not _settable(element, "AXValue"):
            raise ChannelError(
                f"Nothing was done: {naming} cannot be filled in directly. "
                f"Bring the window forward and type into it.")
        secure = ax._secure(element)
        if _settable(element, "AXFocused"):
            # A web field takes a value only once it has focus.
            ax.ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        role = ax.read(element, "AXRole")
        if role == "AXDateTimeArea":
            return self._set_date(element, naming, text)
        value = _typed_value(role, text)
        if value is None:
            return ActionResult(False, NO_CHANGE,
                                f"{naming} takes a number, and {text!r} is "
                                f"not one.")
        stepper = _stepper_beside(element) if role == "AXTextField" else None
        if stepper is not None:
            # An AppKit field sends its action only when an edit ends, and
            # neither an AXValue write nor a replaced selection followed by
            # focus on the stepper counts as one: the field shows the new
            # number while the app keeps the old. The stepper's own steps
            # reach the app each time.
            stepped = self._step_towards(stepper, naming, text)
            if stepped is not None:
                return stepped
        err = ax.ax.AXUIElementSetAttributeValue(element, "AXValue", value)
        if err != ax.ax.kAXErrorSuccess:
            if role == "AXSlider":
                stepped = self._step_towards(element, naming, text)
                if stepped is not None:
                    return stepped
            return ActionResult(False, NO_CHANGE,
                                f"{naming} refused the text (error {err}).")
        deadline = time.monotonic() + _SETTLE_FOR
        while True:
            now = ax.value_text(element)
            if _reads_as(now, text) or time.monotonic() >= deadline:
                break
            time.sleep(_SETTLE_POLL)
        if _reads_as(now, text):
            return ActionResult(True, MOVED,
                                f"put the text into {naming}, and it reads "
                                f"back the same.")
        if secure:
            # A password field never shows what is in it.
            return ActionResult(
                None, NO_EVIDENCE,
                f"put the text into {naming}. A password field never shows "
                f"what is in it, so it cannot be read back.",
                action=f"put the text into {naming}")
        if ax.read(element, "AXRole") == "AXSlider":
            stepped = self._step_towards(element, naming, text)
            if stepped is not None:
                return stepped
        shown = ax.one_line(now, 80) if now else "nothing"
        return ActionResult(
            False, NO_CHANGE,
            f"put the text into {naming}, but it shows {shown!r}. Type it "
            f"instead.")

    @staticmethod
    def _set_date(element, naming, text):
        """A date picker takes a date, given as 21 September 2026,
        2026-09-21 or 21/09/2026, at midnight in the user's own time zone."""
        import datetime

        from Foundation import NSDate

        for shape in ("%d %B %Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                when = datetime.datetime.strptime(text.strip(), shape)
                break
            except ValueError:
                continue
        else:
            return ActionResult(False, NO_CHANGE,
                                f"{naming} takes a date, such as 21 September "
                                f"2026, and {text!r} is not one.")
        date = NSDate.dateWithTimeIntervalSince1970_(when.timestamp())
        err = ax.ax.AXUIElementSetAttributeValue(element, "AXValue", date)
        if err != ax.ax.kAXErrorSuccess:
            return ActionResult(False, NO_CHANGE,
                                f"{naming} refused the date (error {err}).")
        shown = ax.value_text(element)
        wanted = when.strftime("%-d %B %Y")
        if shown == wanted:
            return ActionResult(True, MOVED,
                                f"set {naming} to {shown}, and it reads back "
                                f"the same.")
        return ActionResult(False, NO_CHANGE,
                            f"set {naming} to {wanted}, but it shows {shown}.")

    @staticmethod
    def _step_towards(element, naming, text):
        """Move a slider or a stepper by its increment and decrement
        actions, as VoiceOver moves it: a slider a web page draws itself
        takes AXValue and ignores it, and a stepper's value cannot be set.
        Stepped towards `text` until it reaches or passes it, stops moving,
        or has taken `_MOST_STEPS`. None when `text` is not a number or it
        offers no steps."""
        try:
            wanted = float(text)
        except ValueError:
            return None
        now = ax.read(element, "AXValue")
        if (not {"AXIncrement", "AXDecrement"} <= _actions(element)
                or not isinstance(now, (int, float))):
            return None
        start = now
        more = False
        for _ in range(_MOST_STEPS):
            if now == wanted:
                break
            action = "AXIncrement" if now < wanted else "AXDecrement"
            ax.ax.AXUIElementPerformAction(element, action)
            deadline = time.monotonic() + _SETTLE_FOR
            while ax.read(element, "AXValue") == now:
                if time.monotonic() >= deadline:
                    break
                time.sleep(_SETTLE_POLL)
            after = ax.read(element, "AXValue")
            if not isinstance(after, (int, float)):
                what = f"moved {naming} by its steps"
                return ActionResult(
                    None, NO_EVIDENCE,
                    f"{what}, but its value can no longer be read, so there "
                    f"is no telling where it is.", action=what)
            stuck = after == now
            passed = (after - wanted) * (now - wanted) < 0
            now = after
            if stuck or passed:
                break
        else:
            more = now != wanted
        shown = ax.value_text(element)
        if shown == text or now == wanted:
            return ActionResult(
                True, MOVED,
                f"{naming} is already at {shown}." if now == start
                else f"moved {naming} to {shown} by its steps.")
        if now == start:
            return ActionResult(
                False, NO_CHANGE,
                f"{naming} did not move by its steps: it still shows {shown}.")
        if more:
            return ActionResult(
                True, MOVED,
                f"moved {naming} {_MOST_STEPS} steps towards {text}, the most "
                f"taken at once, and it has further to go: it now shows "
                f"{shown}. Set it again to carry on.")
        return ActionResult(
            True, MOVED, f"moved {naming} by its steps as near to {text} as "
                         f"they go: it now shows {shown}.")

    # ---- posted input ----------------------------------------------------

    def _require_front(self, target):
        """The target's window, refusing one that is not in front: posted
        input goes to the app in front. A sheet or a dialog of its app in
        front counts as the target."""
        window = self._window(target)
        if not self.is_front(target):
            _log(f"REFUSED: {target.name!r} is not in front; front is "
                 f"{self.front_name()!r}")
            raise ChannelError(
                f"{self.title_of(target)} is not in front any more, so "
                f"nothing was sent. Bring it forward first.")
        return window

    @staticmethod
    def _settled_focus(app, before):
        """The focus once a key has had time to move or change it, or None
        when it cannot be read."""
        deadline = time.monotonic() + _FOCUS_SETTLE
        while True:
            after = Focus.of(app)
            if (after is None or time.monotonic() >= deadline
                    or before is None or after.element != before.element
                    or after.changes_from(before)):
                return after
            time.sleep(_FOCUS_POLL)

    def _key_verdict(self, window, before, focus_before, what, after=None):
        """Judge a key by the focused element, falling back to the window's
        witness. WHERE FOCUS ENDS UP IS ALWAYS SAID, moved or not: it tells
        Claude where the next key starts from."""
        if not ax.alive(window.element):
            return self._closed(window, what)
        if after is None and focus_before is not None:
            after = self._settled_focus(window.app, focus_before)
        opened = self._opened(window, before, what)
        if opened is not None:
            return opened
        if focus_before is None or after is None:
            return self._verdict(window, before, what)
        if after.element != focus_before.element:
            return ActionResult(True, MOVED, f"{what}, and focus moved to "
                                f"{after.describe()}.")
        changes = after.changes_from(focus_before)
        if changes:
            return ActionResult(True, MOVED, f"{what}, and "
                                f"{focus_before.describe()}: "
                                f"{', '.join(changes)}.")
        result = self._verdict(window, before, what)
        if result.landed:
            return result
        return ActionResult(
            None, NO_EVIDENCE,
            f"{what}, but focus stayed on {after.describe()} and it did not "
            f"change. It may already have been at the end, or VoiceOver's "
            f"Quick Nav may have taken the key.",
            action=f"{what}. Focus stayed on {after.describe()}")

    def _left_front(self, window, front):
        """Whether the target has closed, or the window in front is no longer
        the one `front` (`_front`'s answer) was. Its own dialog counts, where
        `is_front` would call that the target: the next press of a repeated
        key would act on it. A menu the app has open does not, during which
        macOS names no focused window."""
        pid, app, focused = self._front()
        if pid != front[0] or not ax.alive(window.element):
            return True
        if focused is None:
            return not ax.menu_open(app)
        return focused != front[2]

    def send_key(self, target, key, times=1, stop_on=None):
        window = self._require_front(target)
        character = keyboard.typed_character(key)
        mods = vk = None
        if character is None:
            mods, vk = keyboard.parse_key(key)
        held = keyboard.wait_for_modifiers_up()
        times = max(1, min(int(times or 1), MOST_PRESSES))
        wanted = (stop_on or "").strip().lower()
        before = self._witness(window)
        focus_before = Focus.of(window.app)
        if wanted and focus_before is None:
            raise ChannelError(
                "Nothing was sent: focus cannot be read in this window, so "
                "there is no telling when it reaches that control. Give an "
                "exact number of presses instead.")

        def press():
            if character is not None:
                keyboard.type_character(character)
            else:
                keyboard.press(mods, vk)

        front = self._front() if times > 1 else None
        focus = focus_before
        pressed = 0
        reached = stuck = lost = left = interrupted = False
        while pressed < times:
            press()
            pressed += 1
            if focus is None:
                time.sleep(_UNREAD_PRESS_GAP)
                after = None
            else:
                after = self._settled_focus(window.app, focus)
            if pressed < times:
                interrupted = self.interrupted()
                left = self._left_front(window, front)
                if interrupted or left:
                    focus = after
                    break
            if focus is None:
                continue
            if after is None:
                focus = None
                if wanted:
                    lost = True
                    break
                continue
            if wanted and wanted in after.name.lower():
                reached = True
                focus = after
                break
            if (times > 1 and after.element == focus.element
                    and not after.changes_from(focus)):
                stuck = True
                focus = after
                break
            focus = after
        what = (f"pressed {key}" if pressed == 1 and times == 1 else
                f"pressed {key} {pressed} "
                f"{'time' if pressed == 1 else 'times'}")
        if interrupted:
            # Not judged by focus, which the pause dialog now has.
            return _noting_held(
                ActionResult(None, NO_EVIDENCE, what,
                             action=what).noted(INTERRUPTED), held)
        result = self._key_verdict(window, before, focus_before, what,
                                   after=focus)
        if left:
            result = result.noted(LEFT_FRONT)
        elif lost:
            result = result.noted(LOST_FOCUS)
        elif wanted and not reached:
            result = result.noted(
                f"Focus never reached anything called '{stop_on}'.")
        if stuck:
            result = result.noted(
                "The last press did not move focus, so it stopped there.")
        return _noting_held(result, held)

    def type_text(self, target, text):
        window = self._require_front(target)
        if not text:
            return ActionResult(False, NOT_SENT, "There was nothing to type.")
        focus_before = Focus.of(window.app)
        if focus_before is not None and focus_before.ax_role in _TAKES_NO_TEXT:
            raise ChannelError(
                f"Nothing was typed: focus is on {focus_before.describe()}, "
                f"which does not take text. Put focus in the field first, "
                f"with activate or Tab, then type.")
        held = keyboard.wait_for_modifiers_up()
        before = self._witness(window)
        what = f"typed {len(text)} characters"
        restored = True
        # A LINE BREAK IS PASTED, never typed: typed as Return it submits a
        # single-line form.
        if len(text) > _PASTE_OVER or "\n" in text or "\r" in text:
            restored = self._paste(text, window.app, focus_before)
            what = f"pasted {len(text)} characters"
        elif voiceover_on():
            # VOICEOVER'S QUICK NAV TAKES SINGLE LETTERS before the app sees
            # them ("T" is its next table), so typed text loses letters.
            # Text put in through the accessibility API, or a Command+V
            # chord, does not pass through it.
            taken = (None if window.pid in self._insert_ignored
                     else self._insert(text, window.app))
            if taken is False:
                self._insert_ignored.add(window.pid)
            if not taken:
                restored = self._paste(text, window.app, focus_before)
                what = f"pasted {len(text)} characters"
        else:
            self._type_paced(text, window.app)
        result = _noting_held(
            self._key_verdict(window, before, focus_before, what), held)
        if restored:
            return result
        return result.noted(
            "Something else was copied while the text was on the clipboard, "
            "so the user's own clipboard was not put back.",
            "Something was copied while Self Drive was pasting, so what you "
            "had copied before was not put back.")

    @staticmethod
    def _insert(text, app):
        """Put `text` in at the caret of the focused field, replacing any
        selection, through its AXSelectedText: True when the field took it,
        False when it accepted the write and did not change, as Safari's web
        fields do, and None when the field is not one to write to.

        ANY CHANGE IS THE FIELD TAKING IT: a formatted field shows the text
        differently, and pasting after that puts it in twice. A password
        field never shows a change, so it is never inserted into."""
        element = ax.read(app, "AXFocusedUIElement")
        if (element is None or ax._secure(element)
                or not _settable(element, "AXSelectedText")):
            return None
        before = Focus(element)
        err = ax.ax.AXUIElementSetAttributeValue(element, "AXSelectedText",
                                                 text)
        deadline = time.monotonic() + _PASTE_WAIT
        while time.monotonic() < deadline:
            if Focus(element).changes_from(before):
                return True
            time.sleep(_FOCUS_POLL)
        _log(f"typing: the field did not take inserted text, error {err}")
        return False

    @staticmethod
    def _focused_value(app):
        focus = ax.read(app, "AXFocusedUIElement")
        return ax.value_text(focus) if focus is not None else None

    def _type_paced(self, text, app):
        """A character at a time, each once the field shows the one before:
        an app busy with one character can garble those queued behind it."""
        shown = self._focused_value(app)
        for character in text:
            keyboard.type_character(character)
            if shown is None:
                time.sleep(_KEY_GAP)
                continue
            deadline = time.monotonic() + _KEY_ARRIVAL
            now = self._focused_value(app)
            while now == shown and time.monotonic() < deadline:
                time.sleep(_FOCUS_POLL / 6)
                now = self._focused_value(app)
            if now == shown:
                _log(f"typing: no sign of a character in the field within "
                     f"{_KEY_ARRIVAL:g}s; the rest go {_KEY_GAP}s apart")
                shown = None
            else:
                shown = now

    def _paste(self, text, app, focus_before):
        """Paste through the clipboard and put the user's back, once the
        paste has shown: restored sooner, the app pastes the user's own.
        Return whether it was put back."""
        before = focus_before.value if focus_before is not None else None
        with clipboard.Borrowed(text) as borrowed:
            keyboard.press([keyboard.VK_LWIN], ord("V"))
            deadline = time.monotonic() + _PASTE_WAIT
            while time.monotonic() < deadline:
                if before is not None and self._focused_value(app) != before:
                    break
                time.sleep(_FOCUS_POLL)
            else:
                _log("paste: nothing changed in the field, so the paste may "
                     "not have arrived; the clipboard is being restored "
                     "anyway")
        return borrowed.restored

    # ---- the pointer -----------------------------------------------------

    def _screen_point(self, window, x, y):
        """A point in the window, in points from its top-left corner, as a
        screen point, refusing one outside the window or covered by another
        app's window."""
        found = ax.frame(window.element)
        if found is None:
            raise ChannelError("The window's position cannot be read, so "
                               "nothing was sent.")
        left, top, width, height = found
        if not (0 <= x < width and 0 <= y < height):
            raise ChannelError(
                f"{x}, {y} is outside the window, which is {width:g} by "
                f"{height:g}. Nothing was sent; look again.")
        point = (left + x, top + y)
        err, under = ax.ax.AXUIElementCopyElementAtPosition(
            ax.ax.AXUIElementCreateSystemWide(), point[0], point[1], None)
        if err == ax.ax.kAXErrorSuccess and under is not None and \
                ax.pid_of(under) != window.pid:
            raise ChannelError(
                f"Something else is covering {x}, {y}, so nothing was sent.")
        return point

    def _pointer_before(self, window):
        return self._witness(window), Focus.of(window.app)

    def _pointer_verdict(self, window, before, what):
        """NEVER True: see the module docstring. A focus or caret move is
        said, since a click in text moves nothing else, but a miss can move
        them as readily."""
        before, focus_before = before
        after = self._settled_witness(window, before)
        if not ax.alive(window.element):
            return self._closed(window, what)
        focus = Focus.of(window.app)
        if focus is not None and focus_before is not None:
            if focus.element != focus_before.element:
                return ActionResult(
                    None, NO_EVIDENCE, f"{what}, and focus moved to "
                    f"{focus.describe()}. That shows something took the "
                    f"click, not that it was the control meant.", action=what)
            changes = focus.changes_from(focus_before)
            if changes:
                return ActionResult(
                    None, NO_EVIDENCE, f"{what}, and in {focus.describe()} "
                    f"{', '.join(changes)}. That shows something took it, "
                    f"not that it was the place meant.", action=what)
        if before is None or after is None:
            return ActionResult(
                None, NO_EVIDENCE, f"{what}, and there was no way to check "
                f"it. Look before deciding what happened.", action=what)
        if before != after:
            return ActionResult(
                None, NO_EVIDENCE, f"{what}, and the window's controls changed "
                f"afterwards, which shows something happened, not that it was "
                f"the control meant.", action=what)
        return ActionResult(
            None, NO_EVIDENCE, f"{what}, and none of the window's controls "
            f"changed in the {_SETTLE_FOR:g} second after. An app that draws "
            f"its own controls shows nothing here, so look before deciding "
            f"it did nothing.", action=what)

    def click(self, target, x, y, button="left", count=1):
        """NEVER RETRIED: a second click buys the thing twice or toggles a
        setting back."""
        if button not in keyboard.BUTTONS:
            raise ChannelError(f"There is no {button} mouse button.")
        count = max(1, min(2, int(count)))
        window = self._require_front(target)
        held = keyboard.wait_for_modifiers_up()
        point = self._screen_point(window, x, y)
        keyboard.move_to(point)
        time.sleep(_HOVER_FOR)
        # Checked again: something can open over the point while the pointer
        # rests on it.
        self._screen_point(window, x, y)
        before = self._pointer_before(window)
        for clicks in range(1, count + 1):
            # The click count rises on the second press, which is what makes
            # it a double click.
            keyboard.button(point, button, True, clicks)
            keyboard.button(point, button, False, clicks)
        what = (f"clicked at {x}, {y}" if count == 1
                else f"double clicked at {x}, {y}")
        return _noting_held(self._pointer_verdict(window, before, what), held)

    def drag(self, target, from_x, from_y, to_x, to_y, button="left"):
        """Press, travel, release, as one call so nothing comes between.
        THE RELEASE IS IN A `finally`: a button left down makes every later
        click a drag, and a blind user cannot see that it has happened."""
        if button not in keyboard.BUTTONS:
            raise ChannelError(f"There is no {button} mouse button.")
        window = self._require_front(target)
        held = keyboard.wait_for_modifiers_up()
        start = self._screen_point(window, from_x, from_y)
        end = self._screen_point(window, to_x, to_y)
        if math.hypot(to_x - from_x, to_y - from_y) < _DRAG_LEAST:
            raise ChannelError(
                f"{from_x}, {from_y} and {to_x}, {to_y} are too close together "
                f"to be a drag: it would arrive as a click. Nothing was sent.")
        before = self._pointer_before(window)
        keyboard.move_to(start)
        time.sleep(_DRAG_HOLD)
        keyboard.button(start, button, True)
        last = start
        try:
            time.sleep(_DRAG_HOLD)
            for step in range(1, _DRAG_STEPS + 1):
                last = (start[0] + (end[0] - start[0]) * step / _DRAG_STEPS,
                        start[1] + (end[1] - start[1]) * step / _DRAG_STEPS)
                keyboard.drag_to(last, button)
                time.sleep(_DRAG_STEP_PAUSE)
            time.sleep(_DRAG_HOLD)
        finally:
            keyboard.button(last, button, False)
        return _noting_held(self._pointer_verdict(
            window, before,
            f"dragged from {from_x}, {from_y} to {to_x}, {to_y}"), held)

    def scroll(self, target, x, y, amount):
        """Scroll the view under a point, which is where a wheel event goes,
        not to focus. Judged by where the window's controls are: scrolling
        moves them, and a scroll arriving twice costs nothing, so unlike a
        click it may claim success."""
        window = self._require_front(target)
        point = self._screen_point(window, x, y)
        keyboard.move_to(point)
        time.sleep(_HOVER_FOR)
        before = self._layout(window)
        keyboard.wheel(int(amount))
        direction = "down" if amount > 0 else "up"
        what = f"scrolled {direction} by {abs(int(amount))}"
        deadline = time.monotonic() + _SETTLE_FOR
        after = self._layout(window)
        while after == before and time.monotonic() < deadline:
            time.sleep(_SETTLE_POLL)
            after = self._layout(window)
        if before is None or after is None:
            return ActionResult(None, NO_EVIDENCE,
                                f"{what}, and there was no way to check it.",
                                action=what)
        if after != before:
            return ActionResult(True, MOVED, f"{what}, and the view moved.")
        return ActionResult(
            False, NO_CHANGE,
            f"{what}, and nothing moved. It may already be at the end, or "
            f"the thing under that point may not scroll.")

    @staticmethod
    def _layout(window):
        """Where the window's controls are, and its scroll bars' values."""
        try:
            found = ax.read_window(window.element, window.app)
        except ax.AxError:
            return None
        bars = tuple(ax.read(element, "AXValue") for element in
                     ax.walk_all(window.element, limit=2000)
                     if ax.read(element, "AXRole") == "AXScrollBar")
        return tuple(item.box for item in found), bars


def _shows_address(window, address):
    """Whether the browser window's page is at `address` (an NSURL). Only the
    tab on show has a web area, and it comes before the toolbar in the walk
    (Safari's is the seventh element), so a short walk finds it."""
    for element in ax.walk_all(window, 50):
        if ax.read(element, "AXRole") == "AXWebArea":
            shown = ax.read(element, "AXURL")
            return shown is not None and (
                str(shown.absoluteString()).rstrip("/")
                == str(address.absoluteString()).rstrip("/"))
    return False


def _opened(element, title):
    """What opened, naming the app when the window's title does not: an
    app's first window can be a panel such as TextEdit's "Open"."""
    pid = ax.pid_of(element)
    running = (NSRunningApplication
               .runningApplicationWithProcessIdentifier_(pid)
               if pid is not None else None)
    app = str(running.localizedName() or "") if running else ""
    if not title:
        return f"opened a new window of {app}" if app else \
            "opened a new window"
    if app and app.lower() not in title.lower():
        return f"opened {app}, with its window called {title} in front"
    return f"opened {title}"


def _extra_miss(label, why):
    _log(f"open_from_tray: {label!r} missed, {why}")
    return ActionResult(
        None, NO_EVIDENCE,
        f"pressed the {label} menu bar icon, but no window came forward, "
        f"{why}. Do not try again: tell the user, who can open it from the "
        f"menu bar themselves")


def _noting_held(result, held):
    """Say which of the user's modifiers were still down as the step was
    sent: an app that asks the system sees them with the drive's input."""
    if not held:
        return result
    _log(f"sent with {', '.join(held)} still held by the user")
    return result.noted(f"The user was holding {' and '.join(held)} as it "
                        f"was sent, which may have changed it.")
