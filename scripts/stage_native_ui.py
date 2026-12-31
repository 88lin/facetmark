"""Stage Plus Jakarta Sans and its OFL notice for native startup/tray windows."""
import os
import shutil
from pathlib import Path

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Stage native UI assets in GitHub Actions only")

root = Path(__file__).resolve().parents[1]
source = root / "frontend/src/assets/fonts"
destination = root / "desktop/splash/fonts"
licenses = root / "desktop/splash/licenses"
for folder in (destination, licenses):
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
for name in ["plus-jakarta-sans-latin.woff2", "plus-jakarta-sans-latin-ext.woff2"]:
    shutil.copy2(source / name, destination / name)
shutil.copy2(
    root / "frontend/public/licenses/PlusJakartaSans-OFL.txt",
    licenses / "PlusJakartaSans-OFL.txt",
)
