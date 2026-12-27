from pathlib import Path


def test_phase_one_mobile_feed_assets_are_loaded_after_the_canonical_shell():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-phase1-feed.css").read_text(encoding="utf-8")
    script = Path("static/zrydy-feed-interactions.js").read_text(encoding="utf-8")

    assert "zrydy-mobile-v4.css" in base
    assert "zrydy-phase1-feed.css" in base
    assert base.index("zrydy-mobile-v4.css") < base.index("zrydy-phase1-feed.css")
    assert "zrydy-feed-interactions.js" in base
    assert "data-zrydy-feed-bound" not in dashboard
    assert "zrydy-post-card" in dashboard
    assert "scroll-snap-align: start" in css
    assert "min-height: min(760px, calc(100svh - 166px))" in css
    assert "Tap the video to play or pause" in script
    assert "IntersectionObserver" in script
    assert "video.play()" in script
    assert "video.pause()" in script


def test_dashboard_videos_remain_user_controlled_and_mobile_friendly():
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")

    assert 'class="post-media post-filter-' in dashboard
    assert "controls playsinline" in dashboard
    assert "autoplay" not in dashboard.lower()
