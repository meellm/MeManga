from pathlib import Path
from unittest.mock import MagicMock

from memanga.scrapers.base import (
    BROWSER_USER_AGENT,
    BROWSER_USER_AGENT_SHORT,
    PLAYWRIGHT_FIREFOX_USER_AGENT,
)
from memanga.scrapers.manhuaus import ManhuaUsScraper
from memanga.scrapers.playwright_base import PlaywrightScraper
from memanga.scrapers.truemanga import TrueMangaScraper


def test_no_hardcoded_mozilla_user_agent_outside_base():
    scrapers_dir = Path("memanga/scrapers")
    offenders = []
    for path in sorted(scrapers_dir.glob("*.py")):
        if path.name == "base.py":
            continue
        text = path.read_text(encoding="utf-8")
        if "Mozilla/" in text:
            offenders.append(path.name)
    assert offenders == []


def test_shared_user_agent_constants_are_used(tmp_path):
    assert BROWSER_USER_AGENT.startswith(BROWSER_USER_AGENT_SHORT)

    for scraper_cls in (ManhuaUsScraper, TrueMangaScraper):
        scraper = scraper_cls.__new__(scraper_cls)
        response = MagicMock(content=b"img")
        response.raise_for_status.return_value = None
        session = MagicMock()
        session.get.return_value = response
        scraper.session = session

        assert scraper.download_image("https://example.com/1.jpg", tmp_path / f"{scraper_cls.name}.jpg") is True
        sent_headers = session.get.call_args.kwargs["headers"]
        assert sent_headers["User-Agent"] == BROWSER_USER_AGENT_SHORT

    browser = MagicMock()
    pw = MagicMock()
    pw.firefox.launch.return_value = browser
    PlaywrightScraper._launch_browser(object(), pw)
    assert browser.new_context.call_args.kwargs["user_agent"] == PLAYWRIGHT_FIREFOX_USER_AGENT
