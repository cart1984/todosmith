"""The web app in a real browser: what you see and do, and what ends up in the file and its git history."""

from __future__ import annotations

from pathlib import Path

from browser_helpers import TOKEN, Server, eventually, item, long_press, mouse_drag, section, touch_drag
from playwright.sync_api import Page, expect

# ---- signing in ----


def test_sign_in(signed_out: Page) -> None:
    page = signed_out
    expect(page.locator("#signin")).to_be_visible()
    page.fill("#token", "wrong")
    page.click("#signin-form button")
    expect(page.locator("#signin-error")).to_have_text("That's not the token.")
    page.fill("#token", TOKEN)
    page.click("#signin-form button")
    expect(page.locator("#app")).to_be_visible()
    expect(page.locator("#live")).to_have_class("live on", timeout=5000)
    # the device stays signed in
    page.reload()
    expect(page.locator("#app")).to_be_visible()


# ---- what's shown ----


def test_archive_is_hidden_and_done_starts_folded(desktop: Page) -> None:
    page = desktop
    expect(section(page, "Archive")).to_have_count(0)
    expect(page.locator('.side-entry[data-title="Archive"]')).to_have_count(0)
    expect(section(page, "Done")).to_have_class("section special collapsed")
    expect(section(page, "Today")).not_to_have_class("section collapsed")
    # the sidebar counts open items
    expect(page.locator('.side-entry[data-title="By February 3"] .n')).to_have_text("3")


def test_folding_is_remembered_on_the_device(desktop: Page) -> None:
    page = desktop
    page.locator('.side-entry[data-title="Done"]').click()  # unfolds it and scrolls there
    expect(section(page, "Done")).to_have_class("section special")
    expect(section(page, "Done").locator(".done-date").first).to_contain_text("from Today")
    section(page, "Today").locator(".section-toggle").click()
    page.reload()
    expect(section(page, "Done")).to_have_class("section special")
    expect(section(page, "Today")).to_have_class("section collapsed")


# ---- changing items ----


def test_add(desktop: Page, server: Server) -> None:
    page = desktop
    page.select_option("#add-section", "By February 3")
    page.fill("#add-text", "Order sweet vermouth")
    page.press("#add-text", "Enter")
    expect(section(page, "By February 3").locator(".item-text").last).to_have_text("Order sweet vermouth")
    assert server.log()[0] == 'add: "Order sweet vermouth" to By February 3'
    # the section choice is remembered
    page.reload()
    expect(page.locator("#add-section")).to_have_value("By February 3")


def test_tick_and_untick_from_done(desktop: Page, server: Server) -> None:
    page = desktop
    item(page, "Catch the boy falling from the tree").locator(".check").check()
    expect(section(page, "Done").locator(".count")).to_have_text("3")
    assert server.log()[0] == 'done: "Catch the boy falling from the tree"'
    assert "(done " in server.file.read_text() and ", from By February 3)" in server.file.read_text()
    # unticking it in Done puts it back at the top of its section
    page.locator('.side-entry[data-title="Done"]').click()
    item(page, "Catch the boy falling from the tree").locator(".check").uncheck()
    expect(section(page, "By February 3").locator(".item-text").first).to_have_text(
        "Catch the boy falling from the tree"
    )
    assert server.log()[0] == 'reopen: "Catch the boy falling from the tree" to By February 3'


def test_edit_inline(desktop: Page) -> None:
    page = desktop
    item(page, "Learn French poetry").locator(".item-body").click()
    page.locator(".editor input").fill("Learn French poetry by heart")
    page.locator(".editor textarea").fill("Start with the one about spring")
    page.locator(".editor .primary").click()
    edited = item(page, "Learn French poetry by heart")
    expect(edited.locator(".item-notes")).to_have_text("Start with the one about spring")
    # Esc cancels
    edited.locator(".item-body").click()
    page.locator(".editor input").fill("Something else")
    page.keyboard.press("Escape")
    expect(item(page, "Learn French poetry by heart")).to_have_count(1)


def test_edit_by_hand_shows_up_live(desktop: Page, server: Server) -> None:
    page = desktop
    text = server.file.read_text().replace("## Spring 2027\n", "## Spring 2027\n\n- [ ] Plant tomatoes\n", 1)
    server.file.write_text(text)
    expect(item(page, "Plant tomatoes")).to_have_count(1, timeout=4000)


# ---- the item menu ----


def open_item_menu(page: Page, text: str) -> None:
    item(page, text).hover()
    item(page, text).locator(".item-menu").click()


def test_move_to_the_top_or_bottom(desktop: Page, server: Server) -> None:
    page = desktop
    open_item_menu(page, "Learn French poetry")
    page.locator('#sheet button:has-text("Move to…")').click()
    expect(page.locator('#sheet .move-row[data-title="Archive"]')).to_have_count(0)  # Archive has its own entry
    expect(page.locator('#sheet .move-row[data-title="By February 3"] .here')).to_be_visible()
    page.locator('#sheet button[aria-label="Bottom of Today"]').click()
    expect(section(page, "Today").locator(".item-text").last).to_have_text("Learn French poetry")
    open_item_menu(page, "Learn French poetry")
    page.locator('#sheet button:has-text("Move to…")').click()
    page.locator('#sheet button[aria-label="Top of Today"]').click()
    expect(section(page, "Today").locator(".item-text").first).to_have_text("Learn French poetry")
    assert server.log()[0] == 'move: "Learn French poetry" to Today'


def test_archive_an_item(desktop: Page, server: Server) -> None:
    page = desktop
    open_item_menu(page, "Learn ice sculpting")
    page.locator('#sheet button:has-text("Move to Archive")').click()
    expect(item(page, "Learn ice sculpting")).to_have_count(0)
    assert "## Archive\n\n- [ ] Learn ice sculpting\n" in server.file.read_text()


def test_delete_asks_first(desktop: Page, server: Server) -> None:
    page = desktop
    open_item_menu(page, "Learn ice sculpting")
    page.locator('#sheet button:has-text("Delete…")').click()
    page.locator('#sheet button:text-is("Cancel")').click()
    expect(item(page, "Learn ice sculpting")).to_have_count(1)
    open_item_menu(page, "Learn ice sculpting")
    page.locator('#sheet button:has-text("Delete…")').click()
    page.locator('#sheet button:text-is("Delete")').click()
    expect(item(page, "Learn ice sculpting")).to_have_count(0)
    assert server.log()[0] == 'delete: "Learn ice sculpting" from Spring 2027'


# ---- the section menu ----


def open_section_menu(page: Page, title: str) -> None:
    section(page, title).locator(".section-header").hover()
    section(page, title).locator(".section-menu").click()


def test_archive_everything_in_done(desktop: Page, server: Server) -> None:
    page = desktop
    open_section_menu(page, "Done")
    page.locator('#sheet button:has-text("Move all to Archive")').click()
    expect(section(page, "Done").locator(".count")).to_have_text("0")
    assert server.log()[0] == "archive: 2 item(s) from Done"


def test_sections_stay_in_front_of_the_hidden_archive(desktop: Page, server: Server) -> None:
    page = desktop
    open_section_menu(page, "Done")
    expect(page.locator('#sheet button:has-text("Move down")')).to_be_disabled()
    page.keyboard.press("Escape")
    open_section_menu(page, "Spring 2027")
    page.locator('#sheet button:has-text("Move down")').click()
    expect(page.locator(".side-entry").last).to_have_attribute("data-title", "Spring 2027")
    # a new section from the sidebar goes above Done
    page.locator(".side-add").click()
    page.locator("#sheet input").fill("Next leap year")
    page.locator('#sheet button:text-is("Add")').click()
    expect(section(page, "Next leap year")).to_have_count(1)
    headings = [line for line in server.file.read_text().splitlines() if line.startswith("## ")]
    assert headings[-4:] == ["## Next leap year", "## Done", "## Spring 2027", "## Archive"], headings


def test_rename_a_section_keeps_the_way_back(desktop: Page, server: Server) -> None:
    page = desktop
    item(page, "Report on the groundhog").locator(".check").check()
    open_section_menu(page, "Today")
    page.locator('#sheet button:has-text("Rename…")').click()
    page.locator("#sheet input").fill("Every day")
    page.locator('#sheet button:text-is("Rename")').click()
    expect(section(page, "Every day")).to_have_count(1)
    assert "- [x] Report on the groundhog (done " in server.file.read_text()
    assert ", from Every day)" in server.file.read_text()


# ---- drag and drop with a mouse ----


def test_drag_within_a_section(desktop: Page, server: Server) -> None:
    page = desktop
    src = item(page, "Fix the flat tire for the three ladies").locator(".handle")
    mouse_drag(page, src, item(page, "Learn French poetry"), offset_y=0.2)
    expect(section(page, "By February 3").locator(".item-text").first).to_have_text(
        "Fix the flat tire for the three ladies"
    )
    # the page shows the drop at once; the server's commit follows
    eventually(lambda: server.log()[0] == 'move: "Fix the flat tire for the three ladies" to By February 3')


def test_drag_to_another_section(desktop: Page) -> None:
    page = desktop
    src = item(page, "Learn ice sculpting").locator(".handle")
    mouse_drag(page, src, item(page, "Report on the groundhog"), offset_y=0.8)
    expect(section(page, "Today").locator(".item-text").nth(1)).to_have_text("Learn ice sculpting")


def test_drop_on_a_sidebar_entry_goes_to_the_top(desktop: Page) -> None:
    page = desktop
    src = item(page, "Learn ice sculpting").locator(".handle")
    mouse_drag(page, src, page.locator('.side-entry[data-title="By February 3"]'), offset_y=0.5)
    expect(section(page, "By February 3").locator(".item-text").first).to_have_text("Learn ice sculpting")


def test_drop_on_a_folded_section_goes_to_the_top(desktop: Page) -> None:
    page = desktop
    section(page, "By February 3").locator(".section-toggle").click()
    src = item(page, "Learn ice sculpting").locator(".handle")
    mouse_drag(page, src, section(page, "By February 3").locator(".section-header"), offset_y=0.5)
    section(page, "By February 3").locator(".section-toggle").click()
    expect(section(page, "By February 3").locator(".item-text").first).to_have_text("Learn ice sculpting")


def test_drag_into_done_ticks_it(desktop: Page, server: Server) -> None:
    page = desktop
    src = item(page, "Learn ice sculpting").locator(".handle")
    mouse_drag(page, src, page.locator('.side-entry[data-title="Done"]'), offset_y=0.5)
    expect(page.locator('.side-entry[data-title="Done"] .n')).to_have_text("3")
    assert "- [x] Learn ice sculpting (done " in server.file.read_text()
    assert ", from Spring 2027)" in server.file.read_text()


def test_reorder_sections(desktop: Page, server: Server) -> None:
    page = desktop
    third = page.locator("#sections .section").nth(2)
    expect(third).to_have_attribute("data-title", "February 2027")
    # by their names in the sidebar
    side = page.locator('.side-entry[data-title="Spring 2027"]')
    mouse_drag(page, side, page.locator('.side-entry[data-title="February 2027"]'), offset_y=0.2)
    expect(third).to_have_attribute("data-title", "Spring 2027")
    assert server.log()[0] == "section: move Spring 2027 before February 2027"
    # by the handle in their header
    src = section(page, "February 2027").locator(".section-handle")
    mouse_drag(page, src, section(page, "Spring 2027"), offset_y=0.1)
    expect(third).to_have_attribute("data-title", "February 2027")


# ---- on a phone ----


def test_phone_has_no_sidebar(phone: Page) -> None:
    expect(phone.locator("#sidebar")).to_be_hidden()


def test_phone_drag_with_a_finger(phone: Page, server: Server) -> None:
    page = phone
    src = item(page, "Take piano lessons until I can play the whole song").locator(".handle")
    touch_drag(page, src, item(page, "Report on the groundhog"), offset_y=0.2)
    expect(section(page, "Today").locator(".item-text").first).to_have_text(
        "Take piano lessons until I can play the whole song"
    )


def test_phone_long_press_opens_the_menu(phone: Page) -> None:
    page = phone
    long_press(page, item(page, "Report on the groundhog").locator(".item-body"))
    expect(page.locator("#sheet")).to_be_visible()
    expect(page.locator("#sheet-title")).to_have_text("Report on the groundhog")
    page.wait_for_timeout(300)  # lifting the finger must not close it again, nor open the editor
    expect(page.locator("#sheet")).to_be_visible()
    expect(page.locator(".editor")).to_have_count(0)
    page.locator('#sheet button:has-text("Move to…")').tap()
    expect(page.locator("#sheet .move-row")).to_have_count(5)


def test_phone_tap_to_edit(phone: Page) -> None:
    page = phone
    item(page, "Report on the groundhog").locator(".item-body").tap()
    expect(page.locator(".editor")).to_be_visible()


# ---- the README's screenshots ----


def test_readme_screenshots(desktop: Page, phone: Page, readme_shots: Path | None) -> None:
    """Also a smoke test of both layouts; `--readme-shots=docs` saves them as docs/desktop.png and docs/phone.png."""
    expect(desktop.locator("#sidebar")).to_be_visible()
    expect(phone.locator("#sidebar")).to_be_hidden()
    if readme_shots:
        readme_shots.mkdir(parents=True, exist_ok=True)
        desktop.screenshot(path=str(readme_shots / "desktop.png"))
        phone.screenshot(path=str(readme_shots / "phone.png"))
