from pathlib import Path

from murmur.model_download import MODELS

SCRIPT = (Path(__file__).resolve().parents[1] / "installer" / "murmur.iss").read_text("utf-8")


def test_installer_download_matches_current_parakeet():
    model = MODELS["parakeet"]
    assert f'#define ModelName "{model.folder}"' in SCRIPT.splitlines()
    assert f'#define ModelSha256 "{model.sha256s[0]}"' in SCRIPT.splitlines()


def test_uninstaller_preserves_shared_local_data():
    section = SCRIPT.split("[UninstallDelete]", 1)[1].split("[Files]", 1)[0]
    for line in section.splitlines():
        if r"{localappdata}\Murmur".lower() in line.lower():
            assert line.lower().startswith("type: dirifempty;")
