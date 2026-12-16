"""Every field named after its label, the static text created just before it.

Windows' screen readers name a field that way themselves, which is why every
dialog here creates a label immediately before the control it names, never
after it and never with another control between. VoiceOver takes no name
from a neighbour, so on a Mac the name is set on the control.

The platform supplies `name_from_labels(top)`: give every unnamed field in
`top` the text of the static label created just before it. Called once every
control exists, as a dialog or frame is shown; harmless to repeat.
"""

import sys


if sys.platform == "win32":
    from win.control_names import name_from_labels
elif sys.platform == "darwin":
    from mac.control_names import name_from_labels
else:
    raise ImportError(f"No control names for {sys.platform}: the Windows "
                      "rule is win/control_names.py")
