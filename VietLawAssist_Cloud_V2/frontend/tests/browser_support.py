"""Use an existing local Chromium in an isolated, ephemeral profile."""
import os
from pathlib import Path

def launch(driver):
    if Path(driver.chromium.executable_path).exists():
        return driver.chromium.launch(channel="chromium")
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    candidates = sorted(root.glob("chromium_headless_shell-*/**/chrome-headless-shell.exe"))
    if candidates:
        return driver.chromium.launch(executable_path=str(candidates[-1]))
    return driver.chromium.launch()
