"""Give this copy its own name before it is built.

The source keeps the original's wording, so a new SlowBooks Pro release
merges in cleanly. This is run on a throwaway checkout just before the build
(.github/workflows/fine-finishes-windows.yml):

    python fine_finishes/brand.py

It changes, in place:
  * the name shown on screen, on paper and in Windows, as the license asks of
    a modified copy (section 3e); the credit to its author is added (4c)
  * the program file, install folder, installer id, data folder and port, so
    it installs beside SlowBooks Pro and never opens or closes the other one
  * the update check, off: it would offer the original in place of this copy
  * the links that write to the original author's support address, hidden

Headers, cookies, keys, settings and file markers keep their names: company
files depend on them. Every change must be found, or this stops.
"""

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "Fine Finishes Books"
EXE = "FineFinishesBooks"
PORT = "3011"
OLD_ID = "f67ccf1c-2072-4f4a-9102-4e3897758a97"
NEW_ID = "3c0f8a5e-7b1d-4e62-9a47-c25d6f10b8e3"
CREDIT = "SlowBooks Pro 2026 — originally created by Trent Von Holten"

# wording that stays: the copyright notice, and what company files store
KEEP = {
    "index.html": ["&copy; 2026 SlowBooks Pro"],  # the copyright notice (3d)
    "app/services/bill_holds.py": ['PROGRAM_PREFIX = "Placed by SlowBooks Pro:"'],
    "app/services/program_holds.py": ['ACTOR = "SlowBooks Pro"'],
    "app/services/activity.py": ['_PROGRAM_ACTOR = "SlowBooks Pro"'],
    "app/services/settings_service.py": [
        'DEPOSIT_SLIP_FILE_FORMAT = "SlowBooks Pro deposit slip layout"'
    ],
}
# "SlowBooks Pro 2026", "SlowBooks Pro" and "SlowBooks" alone, never inside an
# address, a header (X-SlowBooks-Company) or the separate SlowBooks Switchboard
SHOWN = re.compile(
    r"(?<![\w/.\-])SlowBooks(?: Pro(?: 20\d\d)?)?(?![\w\-/]| Pro| Switchboard| Mail)"
)


def read(path: str) -> str:
    return (ROOT / path).read_bytes().decode("utf-8").replace("\r\n", "\n")


def write(path: str, text: str) -> None:
    (ROOT / path).write_bytes(text.encode("utf-8"))


def swap(path: str, *pairs: tuple[str, str]) -> None:
    text = read(path)
    for old, new in pairs:
        if old not in text:
            raise SystemExit(f"brand: not found in {path}: {old[:80]!r}")
        text = text.replace(old, new)
    write(path, text)


def tracked(*where: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", *where],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def rename_shown() -> int:
    count = 0
    for path in tracked("app", "index.html", "desktop_launcher.py"):
        if not path.endswith((".py", ".js", ".html", ".css", ".json", ".txt")):
            continue
        if path == "app/static/artists.json":
            continue  # its donations go to the original, so it names it
        text = read(path)
        held = KEEP.get(path, [])
        for i, line in enumerate(held):
            if line not in text:
                raise SystemExit(f"brand: not found in {path}: {line!r}")
            text = text.replace(line, f"\0{i}\0")
        text, n = SHOWN.subn(NAME, text)
        for i, line in enumerate(held):
            text = text.replace(f"\0{i}\0", line)
        if n:
            write(path, text)
            count += n
    return count


def program() -> None:
    swap("app/services/company_service.py", ('"SlowBooksPro"', f'"{EXE}"'))
    swap(
        "desktop_launcher.py",
        ('"SlowBooksPro"', f'"{EXE}"'),
        ('"SlowBooksPro.exe from there', f'"{EXE}.exe from there'),
        ("the SlowBooksPro process", f"the {EXE} process"),
        ('os.environ.get("APP_PORT", "3001")', f'os.environ.get("APP_PORT", "{PORT}")'),
        ('get_env_value("APP_PORT") or "3001"', f'get_env_value("APP_PORT") or "{PORT}"'),
        (
            'return f"mailto:{sd.SUPPORT_EMAIL}?subject={quote(subject)}&body={quote(body)}"',
            "return None",
        ),
    )
    swap(
        "app/config.py",
        ('"APP_PORT", "3001"', f'"APP_PORT", "{PORT}"'),
        ('or "3001"', f'or "{PORT}"'),
    )
    swap("app/services/switchboard_link.py", ('or "3001"', f'or "{PORT}"'))
    swap(".env.example", ("APP_PORT=3001", f"APP_PORT={PORT}"))


def updates_off() -> None:
    swap(
        "app/static/js/boot_check.js",
        (
            "addLink(help, 'mailto:' + SUPPORT_EMAIL, SUPPORT_EMAIL);",
            f"addText(help, 'whoever looks after this copy of {NAME}');",
        ),
    )
    swap(
        "app/routes/system.py",
        ("    return _is_desktop()\n\n\ndef _is_server_mode", "    return False\n\n\ndef _is_server_mode"),
        ("return app_update.offered(_is_desktop(), _is_server_mode())", "return False"),
    )


def pages() -> None:
    write(
        "app/static/manifest.webmanifest",
        SHOWN.sub(NAME, read("app/static/manifest.webmanifest")),
    )
    text = read("index.html")
    text, n = re.subn(
        r'<svg class="sidebar-logo".*?</svg>',
        '<span style="color:#fff; font-size:19px; font-weight:700; '
        f'line-height:1.15;">{NAME}</span>',
        text,
        count=1,
        flags=re.S,
    )
    if n != 1:
        raise SystemExit("brand: the sidebar logo was not found")
    write("index.html", text)
    swap(
        "index.html",
        (
            '<div class="splash-divider"></div>',
            '<div class="splash-divider"></div>\n'
            '            <div class="splash-info">A modified copy of '
            f"{CREDIT}</div>",
        ),
        ('id="support-btn"', 'id="support-btn" style="display:none"'),
        (
            '<div class="splash-legal">\n                Need a hand?',
            '<div class="splash-legal" style="display:none">\n                Need a hand?',
        ),
    )


def installer() -> None:
    iss = read("packaging/windows/SlowBooksPro.iss")
    for old, new in (
        (OLD_ID, NEW_ID),
        ("AppPublisher=VonHoltenCodes", "AppPublisher=Fine Finishes"),
        (
            "AppPublisherURL=https://github.com/VonHoltenCodes/SlowBooks-Pro-2026",
            "AppPublisherURL=https://github.com/jimmyledwith/fine-finishes-books",
        ),
        ("SignedUninstaller=yes\nSignedUninstallerDir=signed-uninstaller\n", ""),
    ):
        if old not in iss:
            raise SystemExit(f"brand: not found in the installer script: {old!r}")
        iss = iss.replace(old, new)
    iss = SHOWN.sub(NAME, iss).replace("SlowBooksPro", EXE)
    if OLD_ID in iss:
        raise SystemExit("brand: the original's installer id is still there")
    # Inno Setup reads a script without a byte-order mark as the PC's own code page
    (ROOT / f"packaging/windows/{EXE}.iss").write_bytes(
        b"\xef\xbb\xbf" + iss.encode("utf-8")
    )
    swap("packaging/windows/SlowBooksPro.spec", ('name="SlowBooksPro"', f'name="{EXE}"'))
    swap(
        "packaging/windows/version_info.py",
        ('COMPANY_NAME = "VonHoltenCodes"', 'COMPANY_NAME = "Fine Finishes"'),
        ('INTERNAL_NAME = "SlowBooksPro"', f'INTERNAL_NAME = "{EXE}"'),
        ('ORIGINAL_FILENAME = "SlowBooksPro.exe"', f'ORIGINAL_FILENAME = "{EXE}.exe"'),
        (
            'COPYRIGHT = "Copyright © VonHoltenCodes. MIT License."',
            f'COPYRIGHT = "{CREDIT}. Modified copy; see LICENSE.txt."',
        ),
    )


if __name__ == "__main__":
    n = rename_shown()
    program()
    updates_off()
    pages()
    installer()
    shutil.copy(ROOT / "fine_finishes/icon-256.png", ROOT / "assets/icon-256.png")
    print(f"brand: {NAME}: {n} places renamed")
