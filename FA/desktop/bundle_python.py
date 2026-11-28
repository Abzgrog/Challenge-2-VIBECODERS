"""Copy a minimal, isolated CPython runtime from an installed Windows distribution."""

import shutil
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def bundle(destination: Path) -> None:
    source = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    destination.mkdir()
    extensions = destination / "DLLs"
    extensions.mkdir()
    for filename in ("python.exe", "python3.dll", f"{version}.dll", "vcruntime140.dll",
                     "vcruntime140_1.dll", "LICENSE.txt"):
        path = source / filename
        if filename.startswith("vcruntime") and not path.is_file():
            continue
        shutil.copy2(path, destination)
    for filename in ("_socket.pyd", "select.pyd", "_queue.pyd", "unicodedata.pyd", "_decimal.pyd"):
        path = source / "DLLs" / filename
        if path.is_file():
            shutil.copy2(path, extensions)
    stdlib = source / "Lib"
    excluded = {"site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter", "ensurepip", "venv"}
    with ZipFile(destination / f"{version}.zip", "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for path in stdlib.rglob("*.py"):
            relative = path.relative_to(stdlib)
            if not excluded.intersection(relative.parts):
                archive.write(path, relative.as_posix())
    (destination / f"{version}._pth").write_text(f"{version}.zip\nDLLs\n.\n..\n", encoding="ascii")


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Use a Windows CPython installation to build the Windows package.")
    bundle(Path(sys.argv[1]))
