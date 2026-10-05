"""Starting Murmur with Windows: a shortcut in the Startup folder, the same one setup.bat makes
(scripts/shortcuts.ps1). The shortcut on disk is the setting, so it's never out of step.
"""
import ctypes
import os
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "assets" / "murmur.ico"
DESCRIPTION = "Murmur: private voice typing."  # (the shortcut is a setting)


def _startup_folder() -> Path:
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 7, None, 0, buf)  # CSIDL_STARTUP
    return Path(buf.value or Path(os.environ.get("APPDATA", Path.home())) /
                "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup")


LINK = _startup_folder() / "Murmur.lnk"


FROZEN = getattr(sys, "frozen", False)  # the installed Murmur.exe, not Python running the source


def pythonw() -> Path:
    """The running Python's windowless twin, so no console opens at login (or Murmur.exe)."""
    exe = Path(sys.executable)
    if FROZEN:
        return exe
    twin = exe.with_name("pythonw.exe")
    return twin if twin.exists() else exe


def enabled(link: Path = LINK) -> bool:
    return link.exists()


@contextmanager
def _shell_link():
    """Windows' own shortcut object (IShellLinkW), on this thread. Made directly rather than by a
    hidden PowerShell writing to the Startup folder, which antivirus rightly finds suspicious
    and locked-down PCs block. comtypes is imported here, not at the top: the thread that first
    imports it joins COM's multithreaded apartment, and that must be spacing.CaretReader's."""
    import comtypes
    from comtypes.client import CreateObject
    from comtypes.shelllink import IShellLinkW, ShellLink

    comtypes.CoInitialize()
    try:
        link = CreateObject(ShellLink, interface=IShellLinkW)
        try:
            yield link
        finally:
            del link  # released before COM is left
    finally:
        comtypes.CoUninitialize()


def enable(link: Path = LINK):
    from comtypes.persist import IPersistFile

    exe = pythonw()
    with _shell_link() as shortcut:
        shortcut.SetPath(str(exe))
        shortcut.SetArguments("--background" if FROZEN else "-m murmur --background")
        shortcut.SetWorkingDirectory(str(exe.parent if FROZEN else ROOT))
        shortcut.SetIconLocation(str(exe if FROZEN else ICON), 0)
        shortcut.SetDescription(DESCRIPTION)
        shortcut.QueryInterface(IPersistFile).Save(str(link), True)


def read(link: Path = LINK) -> tuple[str, str]:
    """A shortcut's target and arguments."""
    from comtypes.persist import IPersistFile
    from comtypes.shelllink import SLGP_RAWPATH

    with _shell_link() as shortcut:
        shortcut.QueryInterface(IPersistFile).Load(str(link), 0)
        return shortcut.GetPath(SLGP_RAWPATH), shortcut.GetArguments()


def disable(link: Path = LINK):
    link.unlink(missing_ok=True)


def set_enabled(on: bool, link: Path = LINK):
    if on:
        enable(link)
    else:
        disable(link)
