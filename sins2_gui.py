"""English desktop interface for the Sins II multiplayer patcher."""
import json
import sys
from pathlib import Path
import sins2_fix as core
from app_version import __version__
from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, QThread, Signal, Slot, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
    QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget)


class Worker(QObject):
    progress = Signal(str)
    result = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, task):
        super().__init__()
        self.task = task

    @Slot()
    def run(self):
        try:
            self.result.emit(self.task(self.progress.emit))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class PatcherWindow(QMainWindow):
    def __init__(self, initial_path=None, auto_detect=True):
        super().__init__()
        self.setWindowTitle(f'Sins II • Linux Multiplayer Patcher v{__version__}')
        self.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / 'assets/sins2-mp-fix.png')))
        self.resize(900, 720)
        self.setMinimumSize(680, 540)
        self.thread = None
        self.libs = []
        self.busy = False
        self.current_action = None
        self.setStyleSheet('''
            QMainWindow, QWidget { background: #101923; color: #e7eef6; font-size: 14px; }
            QLabel#eyebrow { color: #67d9c2; font-size: 12px; font-weight: bold; }
            QLabel#feedbackTitle { font-size: 17px; font-weight: bold; }
            QLabel#muted { color: #a7b8c9; }
            QFrame#card { background: #182534; border: 1px solid #304355; border-radius: 10px; }
            QFrame#card QLabel, QFrame#card QCheckBox { background: transparent; }
            QLineEdit, QComboBox, QPlainTextEdit { background: #0c141e; border: 1px solid #3b5064;
                border-radius: 6px; padding: 9px; selection-background-color: #227a70; }
            QComboBox QLineEdit { border: 0; padding: 0; background: transparent; }
            QPushButton { background: #273d51; border: 1px solid #3d566d; border-radius: 6px;
                padding: 10px 15px; font-weight: bold; }
            QPushButton:hover { background: #35536b; }
            QPushButton#primary { background: #66dbc0; color: #09241e; border: 0; }
            QPushButton#primary:hover { background: #8ce9d3; }
            QPushButton:disabled { background: #23303e; color: #778594; border-color: #304050; }
            QProgressBar { background: #0c141e; border: 0; border-radius: 3px; max-height: 7px; }
            QProgressBar::chunk { background: #66dbc0; }
            QCheckBox { spacing: 9px; }
        ''')
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(root)
        self.setCentralWidget(scroll)
        eyebrow = QLabel('SINS OF A SOLAR EMPIRE II  /  STEAM + PROTON')
        eyebrow.setObjectName('eyebrow')
        heading_row = QHBoxLayout()
        heading_row.addWidget(eyebrow, 1)
        self.version_label = QLabel(f'v{__version__}')
        self.version_label.setObjectName('muted')
        heading_row.addWidget(self.version_label)
        layout.addLayout(heading_row)

        card = QFrame()
        card.setObjectName('card')
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(12)
        box.addWidget(QLabel('1   Choose your installation'))
        row = QHBoxLayout()
        self.path = QComboBox()
        self.path.setEditable(True)
        self.path.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.path.lineEdit().setPlaceholderText('Steam library, Sins2 game folder, or Proton prefix')
        if initial_path:
            self.path.setEditText(str(initial_path))
        row.addWidget(self.path, 1)
        self.browse = QPushButton('Browse…')
        self.detect = QPushButton('Auto-detect')
        row.addWidget(self.browse)
        row.addWidget(self.detect)
        self.detect_result = QLabel()
        self.detect_result.setFixedWidth(24)
        self.detect_result.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.detect_result)
        box.addLayout(row)
        self.path_hint = QLabel('You can paste a path or browse manually, even if auto-detection finds nothing.')
        self.path_hint.setObjectName('muted')
        self.path_hint.setWordWrap(True)
        box.addWidget(self.path_hint)
        advanced = QHBoxLayout()
        self.settings = QLineEdit()
        self.settings.setPlaceholderText('Optional: settings.json (normally detected automatically)')
        self.settings_browse = QPushButton('Settings file…')
        advanced.addWidget(self.settings, 1)
        advanced.addWidget(self.settings_browse)
        box.addLayout(advanced)
        layout.addWidget(card)

        card2 = QFrame()
        card2.setObjectName('card')
        options = QVBoxLayout(card2)
        options.setContentsMargins(18, 16, 18, 16)
        options.addWidget(QLabel('2   Choose Steam launch behavior'))
        self.skip_launcher = QCheckBox('Skip the Stardock launcher (/nolauncher)')
        self.skip_launcher.setChecked(True)
        options.addWidget(self.skip_launcher)
        note = QLabel('The AMD64 setting is repaired before each start either way. If the Stardock launcher resets it afterward, leave this option enabled.')
        note.setWordWrap(True)
        note.setObjectName('muted')
        options.addWidget(note)
        layout.addWidget(card2)

        launcher_note = QLabel('Apply patch updates settings.json and adds the Steam launch hook.')
        launcher_note.setWordWrap(True)
        launcher_note.setObjectName('muted')
        layout.addWidget(launcher_note)
        reminder = QLabel('3   Fully exit Steam and Sins II before applying the patch.')
        reminder.setWordWrap(True)
        layout.addWidget(reminder)
        actions = QHBoxLayout()
        self.patch = QPushButton('Apply patch')
        self.patch.setObjectName('primary')
        self.check = QPushButton('Check status')
        self.check.setObjectName('statusCheck')
        self.check_effect = QGraphicsOpacityEffect(self.check)
        self.check.setGraphicsEffect(self.check_effect)
        self.check_animation = QPropertyAnimation(self.check_effect, b'opacity', self)
        self.check_animation.setDuration(350)
        self.check_animation.setStartValue(0.45)
        self.check_animation.setEndValue(1.0)
        self.check_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        actions.addWidget(self.check)
        actions.addStretch()
        actions.addWidget(self.patch)
        layout.addLayout(actions)

        self.feedback = QFrame()
        feedback_box = QVBoxLayout(self.feedback)
        feedback_box.setContentsMargins(16, 13, 16, 13)
        feedback_box.setSpacing(4)
        self.feedback_title = QLabel()
        self.feedback_title.setObjectName('feedbackTitle')
        self.feedback_detail = QLabel()
        self.feedback_detail.setWordWrap(True)
        feedback_box.addWidget(self.feedback_title)
        feedback_box.addWidget(self.feedback_detail)
        self.feedback_effect = QGraphicsOpacityEffect(self.feedback)
        self.feedback.setGraphicsEffect(self.feedback_effect)
        self.feedback_animation = QPropertyAnimation(self.feedback_effect, b'opacity', self)
        self.feedback_animation.setDuration(450)
        self.feedback_animation.setStartValue(0.25)
        self.feedback_animation.setEndValue(1.0)
        self.feedback_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.feedback.hide()
        layout.addWidget(self.feedback)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.details_toggle = QPushButton('Show details ▾')
        self.details_toggle.setCheckable(True)
        self.details_toggle.setChecked(False)
        self.details_toggle.setMinimumWidth(150)
        self.details_toggle.toggled.connect(self.toggle_details)
        layout.addWidget(self.details_toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(130)
        self.log.setPlaceholderText('Detection results and patch details appear here.')
        self.log.hide()
        layout.addWidget(self.log)
        self.controls = [self.path, self.browse, self.detect, self.settings, self.settings_browse,
                         self.skip_launcher, self.patch, self.check]
        for control in self.controls:
            if not isinstance(control, QCheckBox):
                control.setMinimumHeight(40)
        self.browse.clicked.connect(self.pick_path)
        self.settings_browse.clicked.connect(self.pick_settings)
        self.detect.clicked.connect(self.scan)
        self.patch.clicked.connect(lambda: self.execute('install'))
        self.check.clicked.connect(lambda: self.execute('status'))
        if auto_detect:
            self.scan()

    @Slot(bool)
    def toggle_details(self, open_details):
        self.log.setVisible(open_details)
        self.details_toggle.setText('Hide details ▴' if open_details else 'Show details ▾')

    def show_feedback(self, success, title, detail):
        border, background, foreground = (('#278c67', '#14352e', '#86efc2') if success
                                          else ('#b4494e', '#3a2028', '#ffadb1'))
        self.feedback.setStyleSheet(f'QFrame {{ background: {background}; border: 1px solid {border}; '
                                    'border-radius: 8px; } QFrame QLabel { background: transparent; border: 0; '
                                    f'color: {foreground}; }}')
        self.feedback_title.setText(('✓  ' if success else '✕  ') + title)
        self.feedback_detail.setText(detail)
        self.feedback.show()
        self.feedback_animation.stop()
        self.feedback_animation.start()

    def color_status_button(self, success=None):
        self.check_animation.stop()
        if success is None:
            self.check.setStyleSheet('')
            self.check_effect.setOpacity(1.0)
        else:
            background = '#278c67' if success else '#b4494e'
            self.check.setStyleSheet(f'QPushButton {{ background: {background}; color: white; '
                                     f'border: 1px solid {background}; }}')
            self.check_animation.start()

    def show_detection_result(self, found):
        self.detect_result.setText('✓' if found else '✕')
        self.detect_result.setStyleSheet(
            f'color: {"#86efc2" if found else "#ffadb1"}; font-size: 21px; font-weight: bold;'
        )
        self.detect_result.setToolTip('Game installation found automatically.' if found
                                      else 'No game installation found automatically.')

    def pick_path(self):
        chosen = QFileDialog.getExistingDirectory(self, 'Choose a Steam library, Sins2 folder or Proton prefix',
                                                   self.path.currentText() or str(Path.home()))
        if chosen:
            self.path.setEditText(chosen)
            self.path_hint.setText('Manual location selected. Click Check status to validate it.')

    def pick_settings(self):
        chosen, _ = QFileDialog.getOpenFileName(self, 'Choose the game settings.json',
                                                self.path.currentText(), 'JSON files (*.json)')
        if chosen:
            self.settings.setText(chosen)

    def start(self, label, task, callback):
        if self.busy:
            return
        self.busy = True
        self.feedback.hide()
        for control in self.controls:
            control.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.log.appendPlainText('\n' + label)
        self.thread = QThread(self)
        self.worker = Worker(task)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.log.appendPlainText)
        self.worker.result.connect(callback)
        self.worker.failed.connect(self.failure)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.finished)
        self.thread.start()

    @Slot()
    def finished(self):
        self.busy = False
        for control in self.controls:
            control.setEnabled(True)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.progress.hide()
        self.thread.deleteLater()
        self.thread = None

    @Slot(str)
    def failure(self, message):
        title = ('Status check failed' if self.current_action == 'status' else
                 'Patch could not be applied' if self.current_action == 'install' else 'Search failed')
        if self.current_action == 'status':
            self.color_status_button(False)
        elif self.current_action is None:
            self.show_detection_result(False)
        self.show_feedback(False, title, message)
        self.log.appendPlainText('ERROR: ' + message)
        # Keep the window and editable path available after a failed attempt.

    def scan(self):
        self.current_action = None
        self.detect_result.clear()
        def task(report):
            libs = core.libraries()
            prefixes = core.discover(libs)
            return libs, prefixes
        self.start('Looking for Sins II…', task, self.scanned)

    @Slot(object)
    def scanned(self, result):
        self.libs, prefixes = result
        self.show_detection_result(bool(prefixes))
        current = self.path.currentText()
        self.path.clear()
        self.path.addItems([str(p) for p in prefixes])
        if current:
            self.path.setEditText(current)
        elif not prefixes:
            self.path.setEditText('')
        self.path_hint.setText(f'Found {len(prefixes)} installation(s). You can select or edit the path.' if prefixes
                               else 'No game found. Click Browse or paste your installation path to continue.')
        selected = self.path.currentText().strip()
        if selected:
            try:
                manifest = core.resolve_prefix(selected) / core.BACKUP / 'manifest.json'
                if manifest.is_file():
                    saved = json.loads(manifest.read_text())
                    if saved.get('schema') == 2:
                        self.skip_launcher.setChecked(saved.get('skip_launcher', True))
            except (OSError, ValueError, RuntimeError):
                pass

    def execute(self, action):
        self.current_action = action
        self.color_status_button()
        path = self.path.currentText().strip()
        settings = self.settings.text().strip() or None
        skip_launcher = self.skip_launcher.isChecked()
        libs = list(self.libs)
        labels = {'install': 'Applying patch…', 'status': 'Checking installation…'}
        self.start(labels[action], lambda report: core.run_action(action, path, libs, settings, skip_launcher, report),
                   self.completed)

    @Slot(object)
    def completed(self, message):
        self.log.appendPlainText(str(message))
        if self.current_action == 'status':
            healthy = 'Settings check: OK' in str(message) and 'Steam launch hook: OK' in str(message)
            if healthy:
                self.color_status_button(True)
                self.show_feedback(True, 'Everything looks ready',
                                   'The AMD64 setting and Steam launch hook are in place. You can start the game.')
            else:
                self.color_status_button(False)
                self.show_feedback(False, 'Patch needs attention',
                                   'The AMD64 setting or Steam launch hook is missing. Close Steam and click Apply patch.')
        elif self.current_action == 'install':
            self.show_feedback(True, 'Patch applied — you are ready to play',
                               'Start Steam and launch Sins II. The AMD64 setting will be checked before every game start.')

    def closeEvent(self, event):
        if self.busy:
            QMessageBox.information(self, 'Operation in progress',
                                    'Please wait until the current operation finishes before closing the patcher.')
            event.ignore()
        else:
            event.accept()


def launch(initial_path=None):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName('Sins II Multiplayer Patcher')
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / 'assets/sins2-mp-fix.png')))
    window = PatcherWindow(initial_path)
    window.show()
    return app.exec()


def smoke_test():
    """Exercise the bundled Qt interface without changing Steam or game files."""
    app = QApplication.instance() or QApplication([])
    app.setApplicationVersion(__version__)
    window = PatcherWindow(auto_detect=False)
    window.show()
    app.processEvents()
    assert window.version_label.text() == f'v{__version__}'
    assert not window.windowIcon().isNull()
    assert window.path.isEditable() and window.skip_launcher.isChecked()
    assert not window.log.isVisible() and not hasattr(window, 'restore')
    window.close()
    app.processEvents()
    print(f'Sins II Patcher {__version__}: GUI smoke test passed.')
    return 0


if __name__ == '__main__':
    sys.exit(launch())
