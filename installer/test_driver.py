"""Only bundled into loopback builds. Drive real Qt buttons on an isolated profile."""
import os
from pathlib import Path
import sys
import release
from runtime import capture_command
from local_io import write_json_atomic
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from context_mix import local_encoder
from dubias_local import NODE, CLI


def observe(hud, root):
    dialog = hud.settings_dialog
    encoder = bool(local_encoder())
    backend, command = capture_command()
    capture = backend == 'bundled' and Path(command[0]).is_file()
    modelbank = (NODE.parent/'modelbank.cjs').is_file()

    def choose(box, value):
        index = box.findData(value)
        if index < 0:
            raise AssertionError(f'Missing option: {value}')
        box.setFocus()
        QTest.keyClick(box, Qt.Key_Home)
        for _ in range(index):
            QTest.keyClick(box, Qt.Key_Down)

    def tick():
        request = root/'click.txt'
        if request.exists():
            action = request.read_text().strip()
            request.unlink()
            if action == 'theme':
                choose(dialog.theme, 'forest')
            elif action == 'english':
                choose(dialog.language_box, 'en')
            elif action in ('install', 'refresh'):
                button = getattr(dialog, action)
                if button.isVisible() and button.isEnabled():
                    QTest.mouseClick(button, Qt.LeftButton)
        state = dict(pid=os.getpid(), version=release.VERSION, capture=capture, modelbank=modelbank,
                     language=hud.language, pending_probe=hud.install_reason, status=dialog.status.text(), available=hud.update_available, theme=hud.skin,
                     working=dialog.working, installer=dialog.install.isVisible(), encoder=encoder,
                     dubias=NODE.is_file() and CLI.is_file(), visible=dialog.isVisible(),
                     qt_only='tkinter' not in sys.modules, offline_rates=bool(hud.price_catalog.state[0]))
        write_json_atomic(root/'state.json', state)
    dialog.poll_state = QTimer(dialog)
    dialog.poll_state.timeout.connect(tick)
    dialog.poll_state.start(250)
