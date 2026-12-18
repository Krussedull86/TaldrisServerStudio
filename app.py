import argparse
import os
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--home')
    parser.add_argument('--smoke-loot')
    parser.add_argument('--install', action='store_true')
    parser.add_argument('--install-only', action='store_true')
    parser.add_argument('--portable', action='store_true')
    parser.add_argument('--wait-panel', nargs=2)
    parser.add_argument('--wait-agent', nargs=2)
    parser.add_argument('--agent', action='store_true')
    parser.add_argument('--windows-service', action='store_true')
    parser.add_argument('--upgrade-service', action='store_true')
    args = parser.parse_args()
    if args.smoke_loot:
        from loot_smoke import run

        return run(args.smoke_loot)
    home = Path(args.home) if args.home else Path(os.getenv('LOCALAPPDATA', Path.home())) / 'TaldrisServerStudio'
    home.mkdir(parents=True, exist_ok=True)
    if args.install_only:
        from self_install import install

        install(home)
        return 0
    if args.windows_service:
        from windows_service import run_service

        run_service(home)
        return 0
    if args.upgrade_service:
        from windows_service import replace_running_service

        replace_running_service(home, sys.executable)
        return 0
    if args.wait_agent:
        from panel_handoff import wait_panel

        wait_panel(int(args.wait_agent[0]), float(args.wait_agent[1]))
    if args.agent:
        from host_api import serve

        serve(home)
        return 0
    from PySide6.QtCore import QLockFile, Qt, QLocale
    from PySide6.QtWidgets import QApplication, QMessageBox
    from desktop import STYLE
    from suite_ui import SuiteStudio
    from panel_handoff import wait_panel, active_exe, mark_active

    if args.wait_panel:
        wait_panel(int(args.wait_panel[0]), float(args.wait_panel[1]))
    if getattr(sys, 'frozen', False) and not args.wait_panel:
        from self_install import launcher_target

        target = launcher_target(home) or active_exe(home)
        if target and target != Path(sys.executable).resolve():
            subprocess.Popen(
                [str(target), '--home', str(home)],
                cwd=str(target.parent),
                env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'},
            )
            return 0
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)
    QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedKingdom))
    if sys.platform == 'win32':
        import ctypes
        from shell_identity import APP_ID

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    from PySide6.QtGui import QIcon

    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / 'assets/dzsa_tools.ico')))
    if getattr(sys, 'frozen', False) and sys.platform == 'win32' and not args.wait_panel:
        from self_install import read_install, install

        choice = args.install or Path(sys.executable).name in (
            'TaldrisServerStudio-Setup.exe',
            'CruzDoodelZServerStudio-Setup.exe',
            'DZSA-Tools-Setup.exe',
            'ServerLab-Setup.exe',
        )
        if not choice and not args.portable and not read_install(home) and not (home / 'portable_mode.json').exists():
            box = QMessageBox()
            box.setWindowTitle('Install ServerLab')
            box.setText(
                'Install the application with shortcuts and upgrade support, or run it in portable mode. Server data is preserved during upgrades and uninstallation.'
            )
            yes = box.addButton('Install', QMessageBox.AcceptRole)
            portable = box.addButton('Run portable', QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() == yes:
                choice = True
            elif box.clickedButton() == portable:
                (home / 'portable_mode.json').write_text('{}')
            else:
                return 0
        if choice:
            try:
                target = Path(install(home))
            except Exception as error:
                QMessageBox.critical(None, 'Installation', str(error))
                return 1
            if target.resolve() != Path(sys.executable).resolve():
                probe = QLockFile(str(home / 'panel.lock'))
                probe.setStaleLockTime(0)
                if not probe.tryLock(0):
                    QMessageBox.information(
                        None,
                        'Installed',
                        'The application is installed. Close the open application window and use the new shortcut. DayZ servers keep running.',
                    )
                    return 0
                probe.unlock()
                subprocess.Popen(
                    [str(target), '--home', str(home)],
                    cwd=str(target.parent),
                    env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'},
                )
                return 0
    lock = QLockFile(str(home / 'panel.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, 'ServerLab', 'The control panel is already running for this data folder.')
        return 1
    try:
        window = SuiteStudio(home)
    except Exception as error:
        QMessageBox.critical(None, 'ServerLab – startup', str(error))
        return 1
    window.setWindowIcon(app.windowIcon())
    window.show()
    mark_active(home)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
