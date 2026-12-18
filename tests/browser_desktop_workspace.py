"""Verify the Mini App desktop workspace with a synthetic browser fixture."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from browser_common import launch_browser
from test_web_auth import sign_widget
from test_webapp import signed


def assert_no_horizontal_scroll(page):
    sizes = page.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
    assert sizes[0] <= sizes[1] + 1, f"Horizontal overflow: document {sizes[0]}, viewport {sizes[1]}"


def assert_visible_targets(menu, names):
    expect(menu).to_be_visible()
    boxes = []
    for name in names:
        target = menu.locator(f'[data-screen="{name}"]')
        expect(target).to_be_visible()
        expect(target).to_be_enabled()
        assert target.evaluate(
            """el => {
                const {left, top, width, height} = el.getBoundingClientRect();
                return el.contains(document.elementFromPoint(left + width / 2, top + height / 2));
            }"""
        ), f"{name} is covered or outside the viewport"
        boxes.append(target.bounding_box())
    for preceding, following in zip(boxes, boxes[1:]):
        assert following["y"] >= preceding["y"] + preceding["height"] - 1


def screenshot(page, output, label):
    if output:
        page.screenshot(path=output / f"{label}.png", animations="disabled")


def open_fixture_page(browser, base, size, theme, *, mobile=False, web_session=False):
    context = browser.new_context(
        viewport=dict(width=size[0], height=size[1]),
        device_scale_factor=1,
        color_scheme=theme,
        reduced_motion="reduce",
        is_mobile=mobile,
        has_touch=mobile,
    )
    theme_preferences = json.dumps({"theme": theme, "avatars": False})
    context.add_init_script("localStorage.setItem('nyan-interface', " + json.dumps(theme_preferences) + ");")
    if web_session:
        login = context.request.post(base + "/api/auth/telegram/widget", data=sign_widget(100))
        assert login.ok, f"Synthetic browser sign-in returned {login.status}"
    else:
        context.add_init_script(
            "window.Telegram = {WebApp: {initData: " + json.dumps(signed(100)) + ","
            "initDataUnsafe: {user: {id: 100}}, platform: " + json.dumps("ios" if mobile else "tdesktop") + ","
            "ready(){}, expand(){}, isVersionAtLeast(){return false;},"
            "BackButton:{onClick(){},show(){},hide(){}}, openTelegramLink(){}, showAlert(){}, close(){}}};"
        )
    page = context.new_page()
    page.set_default_timeout(8_000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://telegram.org/**", lambda route: route.abort())
    response = page.goto(base + "/app#chats", wait_until="domcontentloaded")
    assert response and response.ok, f"Fixture returned {response.status if response else 'no response'}"
    expect(page.locator("#content")).to_have_attribute("aria-busy", "false")
    list_selector = "#content" if mobile else "#desktop-chat-list"
    expect(page.locator(f"{list_selector} .chat-row").first).to_be_visible()
    return context, page, errors


def check_desktop(browser, base, size, theme, output, *, web_session=False):
    context, page, errors = open_fixture_page(browser, base, size, theme, web_session=web_session)
    try:
        prefix = f"desktop-{size[0]}-{theme}"
        nav = page.locator("#desktop-navigation")
        list_panel = page.locator("#desktop-chat-list")
        first_chat = list_panel.locator(".chat-row").first
        screens = ("chats", "archive", "analytics", "settings", "info")
        expect(page.locator("#navigation")).to_be_hidden()
        assert_visible_targets(nav, screens)
        expect(nav.locator('[data-screen="chats"]')).to_have_attribute("aria-current", "page")
        expect(first_chat).to_be_visible()
        assert list_panel.bounding_box()["x"] < page.locator("#content").bounding_box()["x"]
        assert_no_horizontal_scroll(page)
        screenshot(page, output, prefix + "-chats")

        list_search = list_panel.get_by_role("searchbox", name="Поиск по чатам")
        list_scroll = list_panel.locator(".desktop-list-scroll")
        document_scroll = page.evaluate("scrollY")
        search_top = list_search.bounding_box()["y"]
        assert list_scroll.evaluate("el => { el.scrollTop = 320; return el.scrollTop; }") >= 300
        assert page.evaluate("scrollY") == document_scroll
        assert list_search.bounding_box()["y"] == search_top
        list_scroll.evaluate("el => { el.scrollTop = 0; }")

        list_search.fill("Синтетический чат 0")
        expect(list_panel.locator(".chat-row")).to_have_count(1)
        first_chat.click()
        expect(page).to_have_url(re.compile(r"#chat/"))
        expect(page.locator("#chat-context h1")).to_have_text("Синтетический чат 0")
        expect(page.get_by_role("tab", name="Обзор и медиа")).to_be_visible()
        expect(page.locator("#content")).to_have_attribute("aria-busy", "false")
        expect(first_chat).to_be_visible()
        expect(first_chat).to_have_attribute("aria-current", "true")
        list_panel.get_by_role("button", name="Очистить поиск").click()
        expect(list_search).to_have_value("")
        expect(list_panel.locator(".chat-row").nth(1)).to_be_visible()
        assert_visible_targets(nav, screens)
        assert_no_horizontal_scroll(page)
        screenshot(page, output, prefix + "-chat")

        nav.locator('[data-screen="analytics"]').click()
        expect(page).to_have_url(re.compile(r"#analytics$"))
        expect(nav.locator('[data-screen="analytics"]')).to_have_attribute("aria-current", "page")
        expect(page.locator("#content .hub-segments").first).to_be_visible()
        assert_no_horizontal_scroll(page)
        screenshot(page, output, prefix + "-analytics")

        nav.locator('[data-screen="archive"]').click()
        expect(page).to_have_url(re.compile(r"#archive$"))
        expect(nav.locator('[data-screen="archive"]')).to_have_attribute("aria-current", "page")
        expect(page.locator("#content .archive-toolbar")).to_be_visible()
        assert_no_horizontal_scroll(page)
        screenshot(page, output, prefix + "-archive")

        nav.locator('[data-screen="settings"]').click()
        expect(page).to_have_url(re.compile(r"#settings$"))
        expect(nav.locator('[data-screen="settings"]')).to_have_attribute("aria-current", "page")
        expect(page.locator("#settings-page")).to_be_visible()
        expect(page.get_by_role("switch", name="Получать уведомления")).to_be_enabled()
        assert_no_horizontal_scroll(page)
        screenshot(page, output, prefix + "-settings")

        nav.locator('[data-screen="chats"]').click()
        expect(first_chat).to_be_visible()
        if size[0] == 1024:
            page.set_viewport_size(dict(width=1023, height=size[1]))
            expect(nav).to_be_hidden()
            expect(list_panel).to_be_hidden()
            expect(page.locator("#navigation")).to_be_visible()
            expect(page.locator("#content .chat-row").first).to_be_visible()
            page.set_viewport_size(dict(width=size[0], height=size[1]))
            expect(first_chat).to_be_visible()
            assert_visible_targets(nav, screens)
        assert not errors, errors
        print(prefix, "browser session" if web_session else "Telegram desktop", "passed")
    finally:
        context.close()


def check_mobile(browser, base, output):
    context, page, errors = open_fixture_page(browser, base, (390, 844), "light", mobile=True)
    try:
        mobile = page.locator("#navigation")
        expect(page.locator("#desktop-navigation")).to_be_hidden()
        expect(page.locator("#desktop-chat-list")).to_be_hidden()
        expect(mobile).to_be_visible()
        expect(mobile.locator('[data-screen="analytics"]')).to_be_visible()
        expect(mobile.locator('[data-screen="settings"]')).to_be_visible()
        assert_no_horizontal_scroll(page)
        screenshot(page, output, "mobile-390-light-chats")
        mobile.locator('[data-screen="analytics"]').click()
        expect(page.locator("#content .hub-segments").first).to_be_visible()
        assert_no_horizontal_scroll(page)
        assert not errors, errors
        print("mobile-390-light passed")
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if urlsplit(args.base).hostname not in ("127.0.0.1", "localhost", "::1"):
        parser.error("--base must point at a loopback browser fixture")
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        try:
            desktop_cases = (((1024, 768), "light", False), ((1440, 900), "dark", True), ((1715, 1024), "light", True))
            for size, theme, web_session in desktop_cases:
                check_desktop(browser, args.base.rstrip("/"), size, theme, args.screenshots, web_session=web_session)
            check_mobile(browser, args.base.rstrip("/"), args.screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
