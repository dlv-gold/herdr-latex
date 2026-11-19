"""Install locked dependencies into a private checkout environment."""

import argparse
import subprocess
import sys
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--managed", action="store_true", help="Install for a movable Herdr checkout")
args = parser.parse_args()
if sys.version_info < (3, 12):  # noqa: UP036 - bootstrap runs before installation
    raise SystemExit("Herdr LaTeX requires Python 3.12 or newer")
python = root / ".venv/bin/python"
if not python.exists():
    venv.EnvBuilder(with_pip=True).create(root / ".venv")
subprocess.run(
    [str(python), "-m", "pip", "install", "-r", str(root / "requirements.lock")], check=True
)
# Herdr moves the checkout after building. Editable installs point at the old path.
install = [str(python), "-m", "pip", "install", "--no-build-isolation", "--no-deps"]
if not args.managed:
    install.append("--editable")
subprocess.run([*install, str(root)], check=True)
