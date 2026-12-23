"""A picture of a window as a drive sends it, whichever system took it: the
labelled grid it is measured by, and the legend that tells Claude how to read
it. The picture itself is each system's (`win/selfdrive/capture.py`,
`mac/selfdrive/capture.py`).

  - THE GRID IS A RULER, so a coordinate read off a picture can be checked.
  - THE LABELS ARE IN WINDOW UNITS (Windows' pixels, the Mac's points), the
    units click takes, so a downscaled picture needs no arithmetic from
    whoever reads it.
"""


# The long edge a picture is scaled to before it is sent. Beyond about 1568 the
# image is downscaled at the other end anyway; below about 1000 small text
# stops being readable.
VISION_LONG_EDGE = 1280

# Where a picture came from: taken off the screen, or drawn by the window
# itself, which some applications do incompletely.
PRINTWINDOW = "printwindow"
SCREEN = "screen"

# Grid spacing is chosen from this list so the numbers stay round.
_SPACINGS = (25, 50, 100, 200, 400, 800)
_MAX_COLUMNS = 14


class Grid:
    """Where the lines are, in the window's own pixels."""

    def __init__(self, spacing, columns, rows):
        self.spacing = spacing
        self.columns = columns
        self.rows = rows

    def cell(self, column, row):
        """The centre of a labelled cell, in window pixels."""
        return (int((column + 0.5) * self.spacing),
                int((row + 0.5) * self.spacing))

    def legend(self):
        last = column_name(self.columns - 1)
        return (
            f"A labelled grid is drawn over it. Cells are {self.spacing} by "
            f"{self.spacing} pixels, A1 starts at 0,0, and the grid runs A to "
            f"{last} across and 1 to {self.rows} down. Each label sits in its "
            f"own cell's top left corner, so read a position off the nearest "
            f"label rather than estimating from the edge of the picture."
        )


class Shot:
    """One picture of a window, and what a reader needs to use it."""

    def __init__(self, png, width, height, scale, grid, source, marked=0,
                 hidden=0, title="", renumbered=False, cut=False):
        self.png = png
        # The window's title when it was photographed. A title changes as a
        # window works (Untitled - Notepad becomes the file's name), so the one
        # from when the window was listed can be out of date.
        self.title = title
        self.width = width
        self.height = height
        self.scale = scale
        self.grid = grid
        self.source = source
        # How many controls from the tree are outlined on it, and how many
        # are left out because something covers them.
        self.marked = marked
        self.hidden = hidden
        # Whether the outline numbers differ from the ones the last look gave.
        self.renumbered = renumbered
        # Whether the window has more controls than were looked at.
        self.cut = cut

    @property
    def self_drawn(self):
        """Whether the window drew the picture itself rather than it being
        taken off the screen, which some applications do incompletely."""
        return self.source == PRINTWINDOW

    def legend(self, name):
        lines = [
            f"A picture of {self.title or name}. It is {self.width} by {self.height} "
            f"pixels: 0,0 is its top left corner, which is the same "
            f"coordinate space click and scroll take.",
            self.grid.legend(),
        ]
        if self.marked:
            lines.append(
                f"{self.marked} controls are outlined in cyan, each labelled "
                f"with its number. Use activate with that number rather than "
                f"clicking, and if a control has no name, name it from what "
                f"the picture shows."
            )
            if self.renumbered:
                lines.append(
                    "THE NUMBERS HAVE CHANGED since your last look, because "
                    "the window has. Use the numbers on this picture: a number "
                    "from that look may now press a different control."
                )
            if self.cut:
                lines.append(
                    "The window has more controls than one picture outlines, "
                    "so one with no outline may still have a number: look "
                    "with containing or within finds it."
                )
        if self.hidden:
            lines.append(
                f"{self.hidden} more are covered by something on top of them, "
                f"such as a dialog, so they are not outlined. Look still lists "
                f"them, but they cannot be seen, so do not use them while "
                f"whatever covers them is open."
            )
        if self.self_drawn:
            lines.append(
                "This one was drawn by the window itself rather than taken off "
                "the screen, which some applications do incompletely. If an "
                "area looks empty, bring the window to the front and look "
                "again before believing it."
            )
        return " ".join(lines)


def column_name(index):
    """0 to A, 25 to Z, 26 to AA."""
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def grid_for(width, height):
    spacing = _SPACINGS[-1]
    for candidate in _SPACINGS:
        if width / candidate <= _MAX_COLUMNS:
            spacing = candidate
            break
    return Grid(spacing, -(-width // spacing), -(-height // spacing))


def scaled_size(width, height, long_edge):
    scale = min(1.0, long_edge / max(width, height))
    return max(1, int(width * scale)), max(1, int(height * scale)), scale
