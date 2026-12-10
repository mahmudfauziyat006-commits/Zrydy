from pathlib import Path

from playwright.sync_api import sync_playwright


def test_story_creator_tools_open_as_a_readable_editor_on_desktop_and_mobile():
    stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')
    template = Path('templates/dashboard.html').read_text(encoding='utf-8')

    assert 'Edit story' in template
    assert '.story-creator-tools[open]' in stylesheet
    assert '.story-creator-preview[hidden] {display:none!important}' in stylesheet

    markup = """
      <body class="zrydy-unified">
        <form class="story-create">
          <details class="story-creator-tools">
            <summary>Edit story</summary>
            <label>Filter<select><option>Original</option></select></label>
            <label>Text overlay<input type="text"></label>
            <img class="story-creator-preview" hidden alt="Preview">
            <button type="button">Apply edits</button>
          </details>
        </form>
      </body>
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(markup)
        page.add_style_tag(content=stylesheet)
        preview = page.locator('.story-creator-preview')
        assert preview.evaluate("(el) => getComputedStyle(el).display") == "none"

        details = page.locator('.story-creator-tools')
        details.locator('summary').click()
        box = details.bounding_box()
        assert box and box['width'] >= 300
        assert details.locator('select').is_visible()
        assert details.locator('input[type=text]').is_visible()

        page.set_viewport_size({"width": 390, "height": 844})
        mobile_box = details.bounding_box()
        assert mobile_box and mobile_box['width'] >= 300
        assert mobile_box['x'] >= 0
        assert mobile_box['x'] + mobile_box['width'] <= 390
        browser.close()
