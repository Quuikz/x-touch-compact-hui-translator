"""macOS menu bar app for the X-Touch Compact HUI translator.

    python3 hui_menubar.py

The translator starts when the app starts. The menu bar shows its state:
    HUI ○  stopped    HUI ◐  waiting for Pro Tools    HUI ●  connected    HUI ⚠  error
The menu has Start/Stop, Open Log and Quit. The log is written to
~/Library/Logs/X-Touch HUI/hui_server.log.
"""
import logging
import logging.handlers
import os
import subprocess

import rumps

from hui_server import CONNECTED, ERROR, STOPPED, WAITING, HuiServer

APP_NAME = 'X-Touch HUI'
LOG_DIR = os.path.expanduser(f'~/Library/Logs/{APP_NAME}')
LOG_FILE = os.path.join(LOG_DIR, 'hui_server.log')

TITLES = {STOPPED: 'HUI ○', WAITING: 'HUI ◐', CONNECTED: 'HUI ●', ERROR: 'HUI ⚠'}
STATUS = {STOPPED: 'Stopped', WAITING: 'Waiting for Pro Tools…', CONNECTED: 'Connected to Pro Tools'}


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=1)
    handler.setFormatter(logging.Formatter('%(asctime)s  %(message)s'))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def hide_dock_icon():
    """Show only the menu bar item, also when started with python3 from a terminal."""
    try:
        from Foundation import NSBundle
        NSBundle.mainBundle().infoDictionary()['LSUIElement'] = '1'
    except Exception:
        pass


class HuiMenuBarApp(rumps.App):
    def __init__(self):
        super().__init__(APP_NAME, title=TITLES[STOPPED], quit_button=None)
        self.server = HuiServer()
        self.status_item = rumps.MenuItem(STATUS[STOPPED])  # no callback: shown greyed out
        self.toggle_item = rumps.MenuItem('Start', callback=self.toggle)
        self.menu = [
            self.status_item,
            None,
            self.toggle_item,
            rumps.MenuItem('Open Log', callback=self.open_log),
            None,
            rumps.MenuItem('Quit', callback=self.quit),
        ]
        # The server changes state on its own thread; update the menu from the main thread.
        self.timer = rumps.Timer(self.refresh, 1)
        self.timer.start()
        self.server.start()
        self.refresh()

    def refresh(self, _=None):
        state = self.server.state
        self.title = TITLES[state]
        self.status_item.title = self.server.message if state == ERROR else STATUS[state]
        self.toggle_item.title = 'Stop' if self.server.running else 'Start'

    def toggle(self, _):
        if self.server.running:
            self.server.stop()
        else:
            self.server.start()
        self.refresh()

    def open_log(self, _):
        # Opens in Console, which follows the file as it grows.
        subprocess.run(['open', LOG_FILE], check=False)

    def quit(self, _):
        self.server.stop()
        self.server.exit()


def main():
    setup_logging()
    hide_dock_icon()
    HuiMenuBarApp().run()


if __name__ == '__main__':
    main()
