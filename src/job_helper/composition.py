import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from job_helper.application.build_daily_shortlist import (
    BuildDailyShortlist,
    DailyShortlist,
    make_build_daily_shortlist,
)
from job_helper.application.search_offers import (
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import ActiveRun, StartRun, make_start_run
from job_helper.infrastructure.browser.chrome_session import (
    ChromeSession,
    run_first_login,
)
from job_helper.infrastructure.browser.linkedin_search import (
    BrowserPage,
    LinkedInJobSearch,
)
from job_helper.infrastructure.browser.pacing import wait
from job_helper.infrastructure.storage.emergency_lock_file import EmergencyLockFile
from job_helper.infrastructure.storage.offer_state_store import SqliteOfferStateStore
from job_helper.infrastructure.storage.profile_file import ProfileFile
from job_helper.infrastructure.storage.run_log_file import RunLogFile

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_PROFILE_DIR = Path(".job-helper/chrome-profile")
CHROME_PORT_FILE = Path("data/chrome-port")
EMERGENCY_LOCK_FILE = Path("data/emergency-stop.lock")
RUN_LOG_DIR = Path("data/runs")
PROFILE_FILE = Path("profile.md")
OFFER_STATE_FILE = Path("data/offer-state.sqlite")


def chrome_session() -> ChromeSession:
    return ChromeSession(
        chrome_path=CHROME_PATH,
        profile_dir=CHROME_PROFILE_DIR,
        port_file=CHROME_PORT_FILE,
    )


def first_login() -> None:
    run_first_login(chrome_path=CHROME_PATH, profile_dir=CHROME_PROFILE_DIR)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def start_run(command: StartRun) -> ActiveRun:
    return make_start_run(
        lock_store=EmergencyLockFile(EMERGENCY_LOCK_FILE),
        log_writer=RunLogFile(RUN_LOG_DIR),
        clock=_utc_now,
    )(command)


def search_offers(
    page: BrowserPage, run: ActiveRun
) -> Callable[[SearchOffers], Awaitable[FoundOffers]]:
    return make_search_offers(
        search_page=LinkedInJobSearch(page, wait=wait),
        run=run,
        rng=random.Random(),
    )


def build_daily_shortlist(
    page: BrowserPage,
) -> Callable[[BuildDailyShortlist], Awaitable[DailyShortlist]]:
    return make_build_daily_shortlist(
        start_run=start_run,
        search_offers=lambda run: search_offers(page, run),
        profile_source=ProfileFile(PROFILE_FILE),
        offer_state=SqliteOfferStateStore(OFFER_STATE_FILE, clock=_utc_now),
        clock=_utc_now,
        wait=wait,
    )
