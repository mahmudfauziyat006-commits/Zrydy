import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def live_app(tmp_path_factory):
    project_dir = Path(__file__).resolve().parent
    database_path = tmp_path_factory.mktemp("zrydy-e2e") / "e2e.sqlite"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    environment = os.environ.copy()
    environment.update({
        "APP_ENV": "development",
        "AUTH_RATE_LIMITS_ENABLED": "false",
        "DATABASE_PATH": str(database_path),
        "PORT": str(port),
        "SECRET_KEY": "playwright-test-secret-key",
    })
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=project_dir,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Flask test server exited with {process.returncode}.")
            try:
                with urllib.request.urlopen(f"{base_url}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(0.25)
        else:
            raise RuntimeError("Flask test server did not become ready.")
        yield base_url, database_path
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def register(page, base_url, name, username):
    page.goto(f"{base_url}/signup")
    page.locator("#full_name").fill(name)
    page.locator("#username").fill(username)
    page.locator("#email").fill(f"{username}@example.com")
    page.locator("#password").fill("e2e-strong-password-2026")
    page.locator("#confirm_password").fill("e2e-strong-password-2026")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/dashboard**")


def update_skills(page, base_url, username, name):
    page.goto(f"{base_url}/profile")
    page.locator("#full_name").fill(name)
    page.locator("#username").fill(username)
    page.locator("#email").fill(f"{username}@example.com")
    page.locator("#skills").fill("Education")
    page.locator("#languages").fill("English")
    page.locator("#city").fill("Accra")
    page.get_by_role("button", name="Save Profile").click()


def test_complete_social_journey_in_browser(live_app):
    from playwright.sync_api import sync_playwright

    base_url, database_path = live_app
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        requester_context = browser.new_context()
        helper_context = browser.new_context()
        requester = requester_context.new_page()
        helper = helper_context.new_page()

        register(requester, base_url, "Requester One", "requester_one")
        requester.goto(f"{base_url}/create-post")
        requester.get_by_role("button", name="Share a post").click()
        requester.locator('input[name="categories"]').first.check()
        requester.locator("#content").fill("A Playwright post with a category.")
        requester.get_by_role("button", name="Publish").click()
        requester.wait_for_url("**/dashboard**")
        requester.get_by_role("button", name="Recommended").click()
        assert requester.get_by_role("button", name="Recommended").get_attribute("aria-pressed") == "true"
        requester.get_by_role("button", name="My categories").click()
        assert requester.get_by_role("button", name="My categories").get_attribute("aria-pressed") == "true"

        register(helper, base_url, "Helper Two", "helper_two")
        update_skills(helper, base_url, "helper_two", "Helper Two")
        helper.goto(f"{base_url}/create-post?flow=help")
        helper.get_by_role("button", name="Offer or request help").click()
        helper.locator("#request-type").select_option("offer")
        helper.locator("#skill-category").select_option(label="Education")
        helper.locator("#help-description").fill("I can offer practical learning support.")
        helper.locator("#time-estimate").fill("30 minutes")
        helper.get_by_role("button", name="Share help post").click()
        helper.wait_for_url("**/help")

        requester.goto(f"{base_url}/help/matches")
        requester.get_by_role("button", name="Start a help exchange").click()
        requester.wait_for_url("**/exchanges")

        helper.goto(f"{base_url}/exchanges")
        helper.get_by_role("button", name="Accept exchange").click()
        helper.wait_for_url("**/exchanges")
        requester.goto(f"{base_url}/exchanges")
        requester.get_by_role("button", name="Confirm match").click()
        requester.wait_for_url("**/exchanges")
        requester.get_by_role("button", name="I completed this exchange").click()
        helper.goto(f"{base_url}/exchanges")
        helper.get_by_role("button", name="I completed this exchange").click()

        requester.goto(f"{base_url}/messages")
        helper_id = requester.locator('a[href^="/messages/"]').first.get_attribute("href")
        assert helper_id
        requester.goto(f"{base_url}{helper_id}")
        requester.locator("#chat-body").fill("A message from the browser journey.")
        requester.get_by_role("button", name="Send").click()
        assert requester.get_by_text("A message from the browser journey.").is_visible()

        helper_profile = helper_id.replace("/messages/", "/profile/")
        requester.goto(f"{base_url}{helper_profile}")
        requester.get_by_text("Report account").click()
        requester.locator("#profile-report-reason").fill("This account needs a moderation review.")
        requester.get_by_role("button", name="Submit report").click()

        with sqlite3.connect(database_path) as database:
            assert database.execute(
                "SELECT COUNT(*) FROM posts WHERE caption = ?",
                ("A Playwright post with a category.",),
            ).fetchone()[0] == 1
            assert database.execute(
                "SELECT status FROM exchanges"
            ).fetchone()[0] == "completed"
            assert database.execute(
                "SELECT COUNT(*) FROM messages WHERE body = ?",
                ("A message from the browser journey.",),
            ).fetchone()[0] == 1
            assert database.execute(
                "SELECT COUNT(*) FROM reports WHERE target_type = 'user'"
            ).fetchone()[0] == 1

        requester_context.close()
        helper_context.close()
        browser.close()
