import threading

from murmur import startup


def test_startup_shortcut(tmp_path):
    # An apostrophe in the path (a user called O'Brien) once needed care with quoting.
    folder = tmp_path / "O'Brien"
    folder.mkdir()
    link = folder / "Murmur.lnk"
    assert not startup.enabled(link)
    startup.set_enabled(True, link)
    assert startup.enabled(link)
    target, args = startup.read(link)
    assert target.lower() == str(startup.pythonw()).lower()
    assert args == "-m murmur --background"
    startup.set_enabled(False, link)
    assert not startup.enabled(link)


def test_startup_shortcut_off_the_main_thread(tmp_path):
    # The window makes it on a thread of its own (Bridge.setStartup).
    link = tmp_path / "Murmur.lnk"
    errors = []

    def run():
        try:
            startup.enable(link)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert not errors and startup.enabled(link)


def test_startup_folder():
    assert startup.LINK.parent.name == "Startup"
