from pathlib import Path


def test_previous_feed_reaction_and_profile_styles_are_restored():
    dashboard = Path('templates/dashboard.html').read_text(encoding='utf-8')
    profile = Path('templates/profile.html').read_text(encoding='utf-8')
    base_css = Path('static/style.css').read_text(encoding='utf-8')
    shared_css = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    # The PR #23 Feed/Profile-only override must no longer be loaded.
    assert 'feed-profile-overhaul.css' not in dashboard
    assert 'feed-profile-overhaul.css' not in profile

    # Restore the earlier post card with its vertical reaction/action rail.
    assert '.post-card {' in base_css
    assert 'grid-template-columns: minmax(0, 1fr) 58px;' in base_css
    assert '.post-actions {' in base_css
    assert 'flex-direction: column;' in base_css

    # Keep the separate story editor work shipped in the same release.
    assert 'story-creator-tools' in dashboard
    assert '.story-creator-tools' in shared_css
    assert '.story-creator-preview' in shared_css

    # Force browsers to load the stylesheet version used after restoration.
    assert "v='20261210-feed-profile-light-actions-v1'" in dashboard
    assert "v='20261210-feed-profile-light-actions-v1'" in profile
