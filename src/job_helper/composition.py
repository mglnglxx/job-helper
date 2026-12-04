from pathlib import Path

from job_helper.infrastructure.browser.chrome_session import (
    ChromeSession,
    run_first_login,
)

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_PROFILE_DIR = Path(".job-helper/chrome-profile")
CHROME_PORT_FILE = Path("data/chrome-port")


def chrome_session() -> ChromeSession:
    return ChromeSession(
        chrome_path=CHROME_PATH,
        profile_dir=CHROME_PROFILE_DIR,
        port_file=CHROME_PORT_FILE,
    )


def first_login() -> None:
    run_first_login(chrome_path=CHROME_PATH, profile_dir=CHROME_PROFILE_DIR)
