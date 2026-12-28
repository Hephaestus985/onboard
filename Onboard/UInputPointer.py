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

""" Virtual mouse, for sending clicks where XTest is unavailable. """

import fcntl
import os
import struct
import time


class UInputPointer:
    """ Mouse with absolute positions, created through /dev/uinput """

    DEVICE_PATH = "/dev/uinput"
    DEVICE_NAME = b"Onboard on-screen mouse"

    # Time until compositors have picked up a new device [s]
    SETTLE_TIME = 0.5
    CLICK_DELAY = 0.04
    DRAG_STEPS = 20
    DRAG_STEP_DELAY = 0.01

    # linux/uinput.h
    UI_SET_EVBIT = 0x40045564
    UI_SET_KEYBIT = 0x40045565
    UI_SET_ABSBIT = 0x40045567
    UI_DEV_CREATE = 0x5501
    UI_DEV_DESTROY = 0x5502

    # linux/input-event-codes.h
    EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
    ABS_X, ABS_Y, ABS_CNT = 0, 1, 64
    BUS_VIRTUAL = 6
    BUTTONS = {1: 0x110, 2: 0x112, 3: 0x111}   # left, middle, right

    ABS_MAX = 65535

    def __init__(self):
        self._fd = None
        self._ready_time = 0

    @classmethod
    def is_available(cls):
        return os.access(cls.DEVICE_PATH, os.W_OK)

    def open(self):
        """ Create the device. Raises OSError on failure. """
        if self._fd is not None:
            return

        fd = os.open(self.DEVICE_PATH, os.O_WRONLY | os.O_NONBLOCK)
        try:
            for ev in (self.EV_KEY, self.EV_ABS):
                fcntl.ioctl(fd, self.UI_SET_EVBIT, ev)
            for code in self.BUTTONS.values():
                fcntl.ioctl(fd, self.UI_SET_KEYBIT, code)
            for code in (self.ABS_X, self.ABS_Y):
                fcntl.ioctl(fd, self.UI_SET_ABSBIT, code)

            # struct uinput_user_dev
            absmax = [0] * self.ABS_CNT
            absmax[self.ABS_X] = absmax[self.ABS_Y] = self.ABS_MAX
            zeros = [0] * self.ABS_CNT * 3    # absmin, absfuzz, absflat
            os.write(fd, struct.pack(
                "80s4HI{}i".format(self.ABS_CNT * 4),
                self.DEVICE_NAME, self.BUS_VIRTUAL, 1, 1, 1, 0,
                *(absmax + zeros)))
            fcntl.ioctl(fd, self.UI_DEV_CREATE)
        except OSError:
            os.close(fd)
            raise

        self._fd = fd
        self._ready_time = time.monotonic() + self.SETTLE_TIME

    def close(self):
        if self._fd is not None:
            try:
                fcntl.ioctl(self._fd, self.UI_DEV_DESTROY)
            except OSError:
                pass
            os.close(self._fd)
            self._fd = None

    def move(self, x, y):
        """ Position relative to the area of all monitors [0.0...1.0] """
        self._wait_ready()
        for code, value in ((self.ABS_X, x), (self.ABS_Y, y)):
            value = int(round(min(max(value, 0.0), 1.0) * self.ABS_MAX))
            self._emit(self.EV_ABS, code, value)
        self._sync()

    def press(self, button, pressed):
        self._wait_ready()
        self._emit(self.EV_KEY, self.BUTTONS[button], int(pressed))
        self._sync()

    def click(self, button, count=1):
        for i in range(count):
            if i:
                time.sleep(self.CLICK_DELAY)
            self.press(button, True)
            time.sleep(self.CLICK_DELAY)
            self.press(button, False)

    def drag(self, button, start, end):
        self.move(*start)
        time.sleep(self.CLICK_DELAY)
        self.press(button, True)
        try:
            for i in range(1, self.DRAG_STEPS + 1):
                time.sleep(self.DRAG_STEP_DELAY)
                k = i / self.DRAG_STEPS
                self.move(*(s + (e - s) * k for s, e in zip(start, end)))
            time.sleep(self.CLICK_DELAY)
        finally:
            self.press(button, False)

    def _wait_ready(self):
        delay = self._ready_time - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def _sync(self):
        self._emit(self.EV_SYN, 0, 0)

    def _emit(self, type_, code, value):
        # struct input_event, the kernel fills in the time
        os.write(self._fd, struct.pack("llHHi", 0, 0, type_, code, value))
