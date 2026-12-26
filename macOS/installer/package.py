"""Build a Finder installer around a staged release or an unchanged published app."""
import argparse
import filecmp
import plistlib
import subprocess
import tempfile
from pathlib import Path

from dmgbuild import build_dmg
from ds_store import DSStore

HERE = Path(__file__).resolve().parent
GUIDE = HERE / "安装指南.txt"
VERSION = (HERE.parent.parent / "VERSION").read_text().strip()
POSITIONS = {
    "Inko.app": (119, 151), "Applications": (402, 151), GUIDE.name: (620, 151),
    # Keep the image clear of the instructions if Finder shows dotfiles.
    ".background.tiff": (950, 151),
}


def verify(image, app, mount):
    subprocess.run(["hdiutil", "verify", image], check=True, stdout=subprocess.DEVNULL)
    mount.mkdir()
    subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image],
                   check=True, stdout=subprocess.DEVNULL)
    try:
        packaged = mount / "Inko.app"
        subprocess.run(["codesign", "--verify", "--strict", packaged], check=True)
        subprocess.run(["diff", "-qr", app, packaged], check=True)
        if (mount / "Applications").readlink() != Path("/Applications"):
            raise ValueError("Invalid Applications shortcut")
        if not filecmp.cmp(GUIDE, mount / GUIDE.name, shallow=False):
            raise ValueError("Installation guide differs")
        with DSStore.open(str(mount / ".DS_Store"), "r") as layout:
            if not (mount / ".background.tiff").is_file() or not layout["."]["icvp"]["backgroundImageAlias"]:
                raise ValueError("Missing Finder background")
            for name, point in POSITIONS.items():
                if tuple(layout[name]["Iloc"]) != point:
                    raise ValueError(f"Unexpected location for {name}")
    finally:
        subprocess.run(["hdiutil", "detach", mount], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=HERE.parent / "build/Inko.app")
    args = parser.parse_args()
    app = args.app.resolve()
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if (app.name != "Inko.app" or info["CFBundleIdentifier"] != "local.voiceink.mac"
            or info["CFBundleShortVersionString"] != VERSION):
        parser.error("Expected the staged Inko release for the current VERSION")
    subprocess.run(["codesign", "--verify", "--strict", app], check=True)
    output = HERE.parent / "build" / f"Inko-{VERSION}-macOS-arm64.dmg"
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        folder = Path(temp)
        image = folder / output.name
        subprocess.run(["swift", HERE / "Background.swift", folder], check=True)
        build_dmg(str(image), "安装 Inko", settings={
            "files": [str(app), str(GUIDE)],
            "symlinks": {"Applications": "/Applications"},
            "window_rect": ((180, 110), (744, 520)),
            "background": str(folder / "install.png"),
            "icon_locations": POSITIONS,
            "icon_size": 88,
            "text_size": 14,
            "default_view": "icon-view",
            "format": "UDZO",
        }, detach_retries=4)
        verify(image, app, folder / "verify")
        image.replace(output)
    print(output)


if __name__ == "__main__":
    main()
