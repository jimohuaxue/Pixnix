"""Browser-local appearance is independent of the library's saved preferences."""

from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_theme_tracks_system_until_overridden(request):
    p = request.getfixturevalue("browser_page")
    p.emulate_media(color_scheme="dark")
    bar = p.locator(".appbar")
    expect(bar).to_have_css("background-color", "rgb(21, 21, 23)", timeout=2000)
    expect(p.locator(".library .side")).to_have_css("background-color", "rgb(27, 27, 28)")
    p.emulate_media(color_scheme="light")
    expect(bar).to_have_css("background-color", "rgb(255, 255, 255)")
    p.get_by_title("设置", exact=True).click()
    dlg = p.get_by_role("dialog")
    dark = dlg.get_by_role("button", name="深色", exact=True)
    dark.click()
    expect(dark).to_have_attribute("aria-pressed", "true")
    expect(bar).to_have_css("background-color", "rgb(21, 21, 23)")
    p.keyboard.press("Escape")
    p.reload()
    expect(bar).to_have_css("background-color", "rgb(21, 21, 23)")
    p.get_by_title("设置", exact=True).click()
    expect(dark).to_have_attribute("aria-pressed", "true")
    dlg.get_by_role("button", name="浅色", exact=True).click()
    p.emulate_media(color_scheme="dark")
    expect(bar).to_have_css("background-color", "rgb(255, 255, 255)")
    dlg.get_by_role("button", name="跟随系统", exact=True).click()
    expect(bar).to_have_css("background-color", "rgb(21, 21, 23)")
