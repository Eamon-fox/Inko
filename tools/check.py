"""Check the Git index, not personal files or ignored build products."""
from pathlib import Path
import json
import plistlib
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
def git(*args):
    return subprocess.check_output(["git", *args], cwd=root)

# Read staged blobs in one Git invocation on both platforms.
paths = git("ls-files", "-z").decode().strip("\0").split("\0")
if not paths[0] or any("\n" in p for p in paths):
    sys.exit("Unexpected Git index")
proc = subprocess.run(["git", "cat-file", "--batch"], cwd=root, check=True,
                      input=b"".join(b":" + p.encode() + b"\n" for p in paths),
                      stdout=subprocess.PIPE)
blobs = {}
offset = 0
for name in paths:
    end = proc.stdout.index(b"\n", offset)
    size = int(proc.stdout[offset:end].split()[2])
    blobs[name] = proc.stdout[end + 1:end + 1 + size]
    offset = end + size + 2

def read(name):
    return blobs[name]

def text(name):
    return read(name).decode("utf-8-sig")

errors = []
def check(condition, message):
    if not condition:
        errors.append(message)

version = text("VERSION").strip()
check(re.fullmatch(r"\d+\.\d+\.\d+", version), "Invalid VERSION")
check(plistlib.loads(read("macOS/Info.plist"))["CFBundleShortVersionString"] == version, "macOS version")
info = plistlib.loads(read("macOS/Info.plist"))
for field in ("CFBundleName", "CFBundleDisplayName", "CFBundleExecutable"):
    check(info[field] == "Inko", "macOS name: " + field)
check(info["CFBundleIdentifier"] == "local.voiceink.mac", "macOS compatibility ID")
check('app.setApplicationName("Inko")' in text("windows/app.py"), "Windows name")
check('AssemblyProduct("Inko")' in text("windows/Launcher.cs"), "Windows launcher")
check(f'app.setApplicationVersion("{version}")' in text("windows/app.py"), "Windows client version")
for line in ["AppName=Inko", "AppId=VoiceInk.Desktop", "UninstallDisplayName=Inko", f"AppVersion={version}", f"VersionInfoVersion={version}.0",
             f"OutputBaseFilename=Inko-Setup-{version}"]:
    check(line in text("windows/Inko-local.iss").splitlines(), "Installer: " + line)
for key in ("AssemblyVersion", "AssemblyFileVersion"):
    check(f'{key}("{version}.0")' in text("windows/Launcher.cs"), key)
for platform in ("macOS", "windows"):
    check(read(platform + "/brand.png") == read("shared/assets/brand.png"), platform + " brand")
words = json.loads(text("shared/dictionary.json"))
check(isinstance(words, list) and len(words) == len(set(words)), "Dictionary format")
starter = text("shared/lab.txt").splitlines()
check(1 <= len(starter) <= 12 and len(set(w.casefold() for w in starter)) == len(starter)
      and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,31}", w) for w in starter), "Starter dictionary")
binaries = {"macOS/brand.png", "windows/brand.png", "windows/brand.ico", "shared/assets/brand.png"}
secret = re.compile(r"sk-[\w-]{23,}|gh[pousr]_[\w-]{20,}|github_pat_[\w-]{20,}|"
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:https?|ssh)://[^/\s]+:[^/@\s]+@|"
                    r"(?:/Users" r"/[^/\s]+/|[A-Za-z]:[\\/]Users[\\/][^/\\\s]+[\\/])")
for path in paths:
    if path in binaries:
        continue
    check(not set(Path(path).parts) & {"private", "samples", "release", "vendor", "build"},
          "Local directory: " + path)
    check(path == "VERSION" or path in {".gitignore", ".gitattributes", "shared/dictionary.json"} or
          Path(path).suffix in {".md", ".py", ".swift", ".ps1", ".sh", ".plist", ".iss", ".cs",
                                ".txt", ".service", ".lock", ".html", ".js"}, "Unexpected file: " + path)
    try:
        data = text(path)
    except UnicodeError:
        errors.append("Unexpected binary: " + path)
        continue
    check(not secret.search(data), "Review credential or local path: " + path)
    if path.endswith(".py"):
        compile(data, path, "exec")
if errors:
    sys.exit("\n".join(errors))
print(f"Inko {version}: {len(paths)} tracked paths checked")
