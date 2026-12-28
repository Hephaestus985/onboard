# -*- coding: utf-8 -*-

# Copyright © 2026 Onboard contributors
#
# This file is part of Onboard.
#
# Onboard is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# Onboard is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

"""
Insert text by pasting it, for characters that can't be typed.

uinput sends key codes, so only characters of the current keyboard layout can
be typed with it. That leaves out emoji, among others.
"""

from collections import deque

from Onboard.Version import require_gi_versions
require_gi_versions()
from gi.repository import Gio, GLib

from Onboard.utils import unicode_str

### Logging ###
import logging
_logger = logging.getLogger("ClipboardPaste")
###############


class KlipperClipboard:
    """
    Text clipboard of KDE Plasma.
    Wayland clients can access the clipboard only while they have the keyboard
    focus, which Onboard never has. So let Plasma's clipboard manager do it.
    """

    NAME = "org.kde.klipper"
    PATH = "/klipper"
    IFACE = "org.kde.klipper.klipper"
    TIMEOUT = 1000   # [ms]

    def _call(self, method, params=None):
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(self.NAME, self.PATH, self.IFACE, method,
                               params, None, Gio.DBusCallFlags.NO_AUTO_START,
                               self.TIMEOUT, None)
        return result.unpack()

    def get_text(self):
        return self._call("getClipboardContents")[0]

    def set_text(self, text):
        self._call("setClipboardContents", GLib.Variant("(s)", (text,)))


class ClipboardPaster:
    """ Pastes texts one after the other, then restores the clipboard. """

    # Time for the new clipboard content to reach the focused application [ms]
    PASTE_DELAY = 120

    # Time for the application to fetch the content [ms]
    FETCH_DELAY = 500

    def __init__(self, send_paste_keys, clipboard=None):
        self._send_paste_keys = send_paste_keys
        self._clipboard = clipboard or KlipperClipboard()
        self._queue = deque()
        self._timer = 0
        self._saved_text = None
        self._pasted_text = None

    def cleanup(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
            self._restore()
        self._queue.clear()

    def paste(self, text):
        """ Returns False if there is no usable clipboard. """
        if not self._timer:
            try:
                self._saved_text = self._clipboard.get_text()
            except GLib.Error as ex:
                _logger.warning("Can't insert text that isn't in the "
                                "keyboard layout, no clipboard available: " +
                                unicode_str(ex))
                return False

        self._queue.append(text)
        if not self._timer:
            self._paste_next()
        return True

    def _start_timer(self, delay, callback):
        self._timer = GLib.timeout_add(delay, callback)

    def _paste_next(self):
        text = self._queue.popleft()
        try:
            self._clipboard.set_text(text)
        except GLib.Error as ex:
            _logger.warning("Setting the clipboard failed: " +
                            unicode_str(ex))
            self._queue.clear()
            self._timer = 0
            return
        self._pasted_text = text
        self._start_timer(self.PASTE_DELAY, self._on_clipboard_ready)

    def _on_clipboard_ready(self):
        self._send_paste_keys()
        self._start_timer(self.FETCH_DELAY, self._on_pasted)
        return False

    def _on_pasted(self):
        self._timer = 0
        if self._queue:
            self._paste_next()
        else:
            self._restore()
        return False

    def _restore(self):
        try:
            # Don't overwrite what has been copied in the meantime.
            if self._saved_text and \
               self._clipboard.get_text() == self._pasted_text:
                self._clipboard.set_text(self._saved_text)
        except GLib.Error as ex:
            _logger.warning("Restoring the clipboard failed: " +
                            unicode_str(ex))
        self._saved_text = None
        self._pasted_text = None
