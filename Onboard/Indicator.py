# -*- coding: utf-8 -*-

# Copyright © 2010 Chris Jones <tortoise@tortuga>
# Copyright © 2010 Francesco Fumanti <francesco.fumanti@gmx.net>
# Copyright © 2011-2017 marmuta <marmvta@gmail.com>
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

from __future__ import division, print_function, unicode_literals

import os
import subprocess

from Onboard.Version import require_gi_versions
require_gi_versions()
import cairo
from gi.repository import Gdk, Gio, GLib, GObject, Gtk

from Onboard.definitions import StatusIconProviderEnum, \
                                 StatusIconLeftClickActionEnum
from Onboard.utils import unicode_str, run_script
from Onboard import WaylandUtils

import logging
_logger = logging.getLogger("Indicator")

from Onboard.Config import Config
config = Config()


class ContextMenu(GObject.GObject):
    __gsignals__ = {
        str('quit-onboard') : (GObject.SignalFlags.RUN_LAST,
                               GObject.TYPE_NONE, ())
    }

    def __init__(self, keyboard=None):
        GObject.GObject.__init__(self)

        self._keyboard = keyboard

        self._show_label = _("_Show Onboard")
        self._hide_label = _("_Hide Onboard")

        self._menu = self.create_menu()

    def set_keyboard(self, keyboard):
        self._keyboard = keyboard

    def get_gtk_menu(self):
        return self._menu

    def create_menu(self):
        menu = Gtk.Menu()

        # This updates the menu in gnome-shell and gnome-classic,
        # but not in unity or unity2D.
        menu.connect_object("show", ContextMenu.update_items, self)

        info_label = Gtk.MenuItem()
        info_gtklabel = Gtk.Label()
        info_gtklabel.set_markup(
            "<b>Onboard {} ({})</b>".format(
                config.version, WaylandUtils.get_display_backend_label()))
        info_gtklabel.set_halign(Gtk.Align.START)
        info_label.add(info_gtklabel)
        menu.append(info_label)

        item = Gtk.SeparatorMenuItem.new()
        menu.append(item)


        show_item = Gtk.MenuItem.new_with_label(self._show_label)
        show_item.set_use_underline(True)
        show_item.connect_object("activate",
                                 ContextMenu.on_show_keyboard_toggle, self)
        menu.append(show_item)
        self._show_item = show_item

        if not config.lockdown.disable_preferences:
            # Translators: label of a menu item. It used to be stock item
            # STOCK_PREFERENCES until Gtk 3.10 deprecated those.
            settings_item = Gtk.MenuItem.new_with_label(_("_Preferences"))
            settings_item.set_use_underline(True)
            settings_item.connect("activate", self._on_settings_clicked)
            menu.append(settings_item)

        item = Gtk.SeparatorMenuItem.new()
        menu.append(item)

        help_item = Gtk.MenuItem.new_with_label(_("_Help"))
        help_item.set_use_underline(True)
        help_item.connect("activate", self._on_help)
        menu.append(help_item)

        if not config.lockdown.disable_quit:
            item = Gtk.SeparatorMenuItem.new()
            menu.append(item)

            # Translators: label of a menu item. It used to be stock item
            # STOCK_QUIT until Gtk 3.10 deprecated those.
            quit_item = Gtk.MenuItem.new_with_label(_("_Quit"))
            quit_item.set_use_underline(True)
            quit_item.connect("activate", self._on_quit)
            menu.append(quit_item)

        menu.show_all()

        return menu

    def popup(self, button, activate_time,
              data=None, menu_position_func=None):
        """
        Callback called when status icon right clicked.  Produces menu.
        """
        self._menu.popup(None, None,
                         menu_position_func, data,
                         button, activate_time)

    def update_items(self):
        if self._keyboard:
            if self._keyboard.is_visible():
                self._show_item.set_label(self._hide_label)
            else:
                self._show_item.set_label(self._show_label)

    def _on_settings_clicked(self, widget):
        run_script("sokSettings")

    def on_show_keyboard_toggle(self):
        # The menu item might have been activated by keyboard hotkeys. Delay
        # request until keys have been released.
        self._keyboard.request_visibility_toggle()

    def _on_help(self, data=None):
        subprocess.Popen(["/usr/bin/yelp", "help:onboard"])

    def _on_quit(self, data=None):
        _logger.debug("Entered _on_quit")
        self.emit("quit-onboard")


class Indicator():

    "Keyboard window managed by this indicator"
    _keyboard = None

    "Menu attached to backend"
    _menu = None

    def __new__(cls, *args, **kwargs):
        """
        Singleton magic.
        """
        if not hasattr(cls, "self"):
            cls.self = object.__new__(cls, *args, **kwargs)
            cls.self.init()
        return cls.self

    def __init__(self):
        """
        This constructor is still called multiple times.
        Do nothing here and use the singleton constructor "init()" instead.
        """
        pass

    def init(self):

        self._menu = ContextMenu()

        sip = config.status_icon_provider

        if sip == StatusIconProviderEnum.auto:
            # auto-detection
            sip = config.get_preferred_statusicon_provider()

        if sip == StatusIconProviderEnum.GtkStatusIcon:
            backends = [BackendGtkStatusIcon]
        elif sip == StatusIconProviderEnum.AppIndicator:
            backends = [BackendAppIndicator, BackendGtkStatusIcon]
        elif sip is None:
            backends = []
        else:  # sip == StatusIconProviderEnum.auto
            backends = [BackendAppIndicator,
                        BackendGtkStatusIcon]

        # Most versions of AppIndicator don't report left-clicks, so use our
        # own item for toggling.
        if BackendAppIndicator in backends and \
           config.status_icon_left_click_action == \
           StatusIconLeftClickActionEnum.toggle:
            backends.insert(0, BackendStatusNotifierItem)

        tooltip = "Onboard {} ({})".format(
            config.version, WaylandUtils.get_display_backend_label())

        self._backend = None
        for backend in backends:
            try:
                self._backend = backend(self._menu)
                break
            except RuntimeError as ex:
                _logger.info("Status icon provider: '{}' unavailable: {}"
                             .format(backend.__name__, unicode_str(ex)))

        _logger.info("Status icon provider: '{}' selected"
                     .format(self._backend and
                             type(self._backend).__name__))

        if self._backend is not None:
            self._backend.set_visible(False)
            self._backend.set_tooltip(tooltip)

    def cleanup(self):
        if self._backend:
            self._backend.cleanup()
        self.set_keyboard(None)

    def set_keyboard(self, keyboard):
        self._keyboard = keyboard
        self._menu.set_keyboard(keyboard)

    def get_menu(self):
        return self._menu

    def update_menu_items(self):
        self._menu.update_items()

    def set_visible(self, visible):
        if self._backend is not None:
            self._backend.set_visible(visible)


class BackendBase():

    _menu = None

    category = "ApplicationStatus"
    icon_desc = _("Onboard on-screen keyboard")
    icon_name = "onboard"
    id = "Onboard"
    title = _("Onboard on-screen keyboard")

    def __init__(self, menu):
        self._menu = menu

    def cleanup(self):
        pass

    def set_tooltip(self, text):
        pass

    def get_menu(self):
        return self._menu


class BackendGtkStatusIcon(BackendBase):

    _status_icon = None

    def __init__(self, menu):
        BackendBase.__init__(self, menu)

        self._status_icon = Gtk.StatusIcon()
        self._set_icon()
        self._status_icon.connect("activate",
                                  self._on_status_icon_activate)
        self._status_icon.connect("popup-menu",
                                  self._on_status_icon_popup_menu)

    def _set_icon(self):
        """
        Use the icon theme's icon if it is installed. Otherwise fall back
        to the SVG shipped in the source tree and, failing that, log a
        warning instead of silently showing GTK's "missing icon" symbol.
        """
        if Gtk.IconTheme.get_default().has_icon(self.icon_name):
            self._status_icon.set_from_icon_name(self.icon_name)
            return

        fallback = os.path.join(config.install_dir or "", "icons",
                                "hicolor", "scalable",
                                self.icon_name + ".svg")
        if os.path.isfile(fallback):
            _logger.info("Icon '{}' not in icon theme, using '{}'"
                         .format(self.icon_name, fallback))
            self._status_icon.set_from_file(fallback)
        else:
            _logger.warning("Icon '{}' not found in icon theme or at '{}'"
                            .format(self.icon_name, fallback))
            self._status_icon.set_from_icon_name(self.icon_name)

    def _on_status_icon_activate(self, icon):
        """
        Callback called when status icon left clicked.
        Action depends on the "status-icon-left-click-action" setting.
        """
        if config.status_icon_left_click_action == \
           StatusIconLeftClickActionEnum.toggle:
            self._menu.on_show_keyboard_toggle()
        else:
            self._menu.popup(1, Gtk.get_current_event_time(),
                             icon, self._menu_position_func)

    def set_visible(self, visible):
        self._status_icon.set_visible(visible)

    def set_tooltip(self, text):
        self._status_icon.set_tooltip_text(text)

    def _on_status_icon_popup_menu(self, status_icon, button, activate_time):
        """
        Callback called when status icon right clicked.  Produces menu.
        """
        self._menu.popup(button, activate_time,
                         status_icon, self._menu_position_func)

    def _menu_position_func(self, menu, *args):
        gtk_menu = self._menu.get_gtk_menu()

        # Work around gi annotation bug in gtk-3.0:
        # gtk_status_icon_position_menu() doesn't mark 'push_in' as inout
        # which is required for any (*GtkMenuPositionFunc)
        # Precise: args = (status_icon,)
        if len(args) == 1:    # in Precise
            status_icon, = args
            return Gtk.StatusIcon.position_menu(gtk_menu, status_icon)
        elif len(args) == 2:  # in <=Oneiric?
            push_in, status_icon = args
            return Gtk.StatusIcon.position_menu(gtk_menu, status_icon)
        elif len(args) == 3:  # in <=Xenial?
            x, y, status_icon = args
            return Gtk.StatusIcon.position_menu(gtk_menu, x, y, status_icon)


class LayerShellMenuHost:
    """
    Shows a GtkMenu at the mouse pointer without a parent window.

    Wayland menus need a parent surface, but a click on the status icon
    arrives over D-Bus and gives us none. So cover the monitor with an
    invisible layer-shell surface, wait for the pointer to enter it and open
    the menu there. Clicks outside of the menu hit that surface and close
    the menu, as usual.
    """

    # Fallback in case the pointer isn't on the covered monitor [ms]
    ENTER_TIMEOUT = 400

    def __init__(self, gtk_menu):
        self._gtk_menu = gtk_menu
        self._window = None
        self._timer = 0
        self._popped_up = False
        gtk_menu.connect("deactivate", self._on_menu_deactivate)

    @staticmethod
    def is_supported():
        return WaylandUtils.is_layer_shell_available()

    def popup(self, x, y):
        self.close()

        from gi.repository import GtkLayerShell

        window = Gtk.Window()
        window.set_decorated(False)
        window.set_app_paintable(True)
        visual = window.get_screen().get_rgba_visual()
        if visual:
            window.set_visual(visual)
        window.connect("draw", self._on_draw)

        GtkLayerShell.init_for_window(window)
        GtkLayerShell.set_namespace(window, "onboard-menu")
        GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
        for edge in (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT,
                     GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM):
            GtkLayerShell.set_anchor(window, edge, True)
        # cover panels too
        GtkLayerShell.set_exclusive_zone(window, -1)

        monitor = self._find_monitor(x, y)
        if monitor:
            GtkLayerShell.set_monitor(window, monitor)

        window.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK |
                          Gdk.EventMask.POINTER_MOTION_MASK |
                          Gdk.EventMask.BUTTON_PRESS_MASK)
        window.connect("enter-notify-event", self._on_pointer_event)
        window.connect("motion-notify-event", self._on_pointer_event)
        window.connect("button-press-event", self._on_button_press)

        self._window = window
        self._popped_up = False
        window.show_all()
        self._timer = GLib.timeout_add(self.ENTER_TIMEOUT, self._on_timeout)

    def close(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._window:
            window, self._window = self._window, None
            window.destroy()

    @staticmethod
    def _find_monitor(x, y):
        display = Gdk.Display.get_default()
        for i in range(display.get_n_monitors()):
            monitor = display.get_monitor(i)
            r = monitor.get_geometry()
            if r.x <= x < r.x + r.width and r.y <= y < r.y + r.height:
                return monitor
        return None

    @staticmethod
    def _on_draw(window, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.paint()
        return True

    def _popup_at(self, x, y, event=None):
        if self._popped_up or not self._window:
            return
        self._popped_up = True
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        _logger.debug("status menu at {}, {}".format(rect.x, rect.y))
        self._gtk_menu.popup_at_rect(self._window.get_window(), rect,
                                     Gdk.Gravity.SOUTH_EAST,
                                     Gdk.Gravity.NORTH_WEST, event)

    def _on_pointer_event(self, window, event):
        self._popup_at(event.x, event.y, event)
        return False

    def _on_button_press(self, window, event):
        self._gtk_menu.popdown()
        self.close()
        return True

    def _on_timeout(self):
        self._timer = 0
        if self._window:
            size = self._window.get_allocation()
            self._popup_at(size.width - 1, size.height - 1)
        return False

    def _on_menu_deactivate(self, menu):
        # Menu items are activated after this, don't pull the rug yet.
        GLib.idle_add(self.close)


class BackendStatusNotifierItem(BackendBase):
    """
    Minimal StatusNotifierItem that shows/hides the keyboard on left-click
    and opens the context menu on right-click.

    libayatana-appindicator usually doesn't implement Activate(), and
    desktops like KDE Plasma then open the menu on left-click too.
    Used only when "status-icon-left-click-action" is "toggle".
    """

    WATCHER_NAME = "org.kde.StatusNotifierWatcher"
    WATCHER_PATH = "/StatusNotifierWatcher"
    ITEM_IFACE = "org.kde.StatusNotifierItem"
    ITEM_PATH = "/StatusNotifierItem"

    INTROSPECTION_XML = """
    <node>
      <interface name="org.kde.StatusNotifierItem">
        <property name="Category" type="s" access="read"/>
        <property name="Id" type="s" access="read"/>
        <property name="Title" type="s" access="read"/>
        <property name="Status" type="s" access="read"/>
        <property name="IconName" type="s" access="read"/>
        <property name="IconThemePath" type="s" access="read"/>
        <property name="ItemIsMenu" type="b" access="read"/>
        <method name="Activate">
          <arg name="x" type="i" direction="in"/>
          <arg name="y" type="i" direction="in"/>
        </method>
        <method name="SecondaryActivate">
          <arg name="x" type="i" direction="in"/>
          <arg name="y" type="i" direction="in"/>
        </method>
        <method name="ContextMenu">
          <arg name="x" type="i" direction="in"/>
          <arg name="y" type="i" direction="in"/>
        </method>
        <method name="Scroll">
          <arg name="delta" type="i" direction="in"/>
          <arg name="orientation" type="s" direction="in"/>
        </method>
        <signal name="NewTitle"/>
        <signal name="NewStatus">
          <arg name="status" type="s"/>
        </signal>
      </interface>
    </node>"""

    def __init__(self, menu):
        BackendBase.__init__(self, menu)
        self._visible = False
        self._title = self.title

        # There would be no way to open the menu without it.
        if not LayerShellMenuHost.is_supported():
            raise RuntimeError("layer-shell not available")
        self._menu_host = LayerShellMenuHost(menu.get_gtk_menu())
        self._registration_id = 0
        self._watch_id = 0

        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            has_owner = self._bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "NameHasOwner",
                GLib.Variant("(s)", (self.WATCHER_NAME,)),
                None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
            if not has_owner:
                raise RuntimeError("no StatusNotifierWatcher on the bus")

            info = Gio.DBusNodeInfo.new_for_xml(self.INTROSPECTION_XML)
            self._registration_id = self._bus.register_object(
                self.ITEM_PATH, info.interfaces[0],
                self._on_method_call, self._on_get_property, None)
        except GLib.Error as ex:
            raise RuntimeError(ex)

        # Also registers again when the desktop's panel restarts.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._bus, self.WATCHER_NAME, Gio.BusNameWatcherFlags.NONE,
            self._on_watcher_appeared, None)

    def cleanup(self):
        self._menu_host.close()
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        if self._registration_id:
            self._bus.unregister_object(self._registration_id)
            self._registration_id = 0

    def _on_watcher_appeared(self, bus, name, owner):
        bus.call(self.WATCHER_NAME, self.WATCHER_PATH, self.WATCHER_NAME,
                 "RegisterStatusNotifierItem",
                 GLib.Variant("(s)", (bus.get_unique_name(),)),
                 None, Gio.DBusCallFlags.NONE, -1, None,
                 self._on_registered)

    def _on_registered(self, bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error as ex:
            _logger.warning("Failed to register the status icon: " +
                            unicode_str(ex))

    def _on_method_call(self, bus, sender, path, iface, method,
                        params, invocation):
        invocation.return_value(None)
        if method == "ContextMenu" or \
           method == "Activate" and \
           config.status_icon_left_click_action == \
           StatusIconLeftClickActionEnum.menu:
            self._menu_host.popup(*params.unpack())
        elif method in ("Activate", "SecondaryActivate"):
            self._menu.on_show_keyboard_toggle()

    def _on_get_property(self, bus, sender, path, iface, name):
        return {
            "Category": GLib.Variant("s", self.category),
            "Id": GLib.Variant("s", self.id),
            "Title": GLib.Variant("s", self._title),
            "Status": GLib.Variant("s", self._get_status()),
            "IconName": GLib.Variant("s", self.icon_name),
            "IconThemePath": GLib.Variant("s", ""),
            "ItemIsMenu": GLib.Variant("b", False),
        }.get(name)

    def _get_status(self):
        return "Active" if self._visible else "Passive"

    def _emit(self, signal, params=None):
        self._bus.emit_signal(None, self.ITEM_PATH, self.ITEM_IFACE,
                              signal, params)

    def set_tooltip(self, text):
        self._title = text
        self._emit("NewTitle")

    def set_visible(self, visible):
        self._visible = visible
        self._emit("NewStatus", GLib.Variant("(s)", (self._get_status(),)))


class BackendAppIndicator(BackendBase):

    _indicator = None

    def __init__(self, menu):
        BackendBase.__init__(self, menu)

        try:
            from gi.repository import AyatanaAppIndicator3 as AppIndicator
        except ImportError:
            try:
                from gi.repository import AppIndicator3 as AppIndicator
            except ImportError as ex:
                raise RuntimeError(ex)

        self._indicator = AppIndicator.Indicator.new(
            self.id,
            self.icon_name,
            AppIndicator.IndicatorCategory.APPLICATION_STATUS)
        self._indicator.set_icon_full(self.icon_name,
                                      self.icon_desc)

        self._indicator.set_menu(menu._menu)
        self._indicator.set_secondary_activate_target(
            menu._show_item)

        # Connect to the "activate" signal for left-click handling.
        # The library handles the D-Bus Activate method and emits this
        # signal when the tray icon is left-clicked (e.g. in KDE Plasma).
        # Only present with AyatanaIndicators/libayatana-appindicator#4.
        if GObject.signal_lookup("activate", type(self._indicator)):
            self._indicator.connect("activate",
                                    self._on_indicator_activate)
        else:
            _logger.warning("AppIndicator lacks 'activate' signal, "
                            "left-click toggle unavailable")

    def _on_indicator_activate(self, *args):
        """
        Callback for the AppIndicator "activate" signal (fires e.g. on KDE/
        Wayland where the menu doesn't auto-open on primary click).
        Action depends on the "status-icon-left-click-action" setting.
        """
        if config.status_icon_left_click_action == \
           StatusIconLeftClickActionEnum.toggle:
            self._menu.on_show_keyboard_toggle()
        else:
            # No status icon widget to position against here, the menu
            # positions itself at the pointer instead.
            self._menu.popup(1, Gtk.get_current_event_time())

    def cleanup(self):
        pass

    def set_tooltip(self, text):
        # AppIndicator has no hover tooltip; title/description is the
        # closest equivalent and is shown by some desktops (e.g. KDE).
        self._indicator.set_title(text)
        self._indicator.set_icon_full(self.icon_name, text)

    def set_visible(self, visible):
        self._set_indicator_active(visible)

    def _set_indicator_active(self, active):
        try:
            try:
                from gi.repository import AyatanaAppIndicator3 as AppIndicator
            except ImportError:
                from gi.repository import AppIndicator3 as AppIndicator
        except ImportError:
            pass
        else:
            if active:
                self._indicator.set_status(
                    AppIndicator.IndicatorStatus.ACTIVE)
            else:
                self._indicator.set_status(
                    AppIndicator.IndicatorStatus.PASSIVE)


