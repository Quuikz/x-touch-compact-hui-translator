"""Builds the menu bar app as dist/X-Touch HUI.app:

    .venv/bin/python -m pip install py2app
    .venv/bin/python setup.py py2app
"""
from setuptools import setup

setup(
    name='X-Touch HUI',
    app=['hui_menubar.py'],
    py_modules=['hui_server'],
    setup_requires=['py2app'],
    options={'py2app': {
        'plist': {
            'CFBundleName': 'X-Touch HUI',
            'CFBundleDisplayName': 'X-Touch HUI',
            'CFBundleIdentifier': 'io.github.quuikz.xtouch-hui',
            'CFBundleShortVersionString': '1.0',
            'LSUIElement': True,  # menu bar only, no Dock icon
        },
        # mido loads its backend by name at run time, so py2app does not see it.
        'includes': ['mido.backends.rtmidi'],
        'packages': ['rumps'],
    }},
)
