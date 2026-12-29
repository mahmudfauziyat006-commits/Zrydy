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
    assert "zrydy-post-card" in dashboard
    assert "scroll-snap-align: start" in css
    assert "scroll-snap-stop: always" in css
    assert "100svh" in css
    assert "--zr-feed-header-height" in css
    assert "ResizeObserver" in script
    assert "IntersectionObserver" in script
    assert "video.play()" in script
    assert "video.pause()" in script
    assert "video.controls = false" in script
    assert "pauseOtherVideos" in script


def test_dashboard_videos_remain_user_controlled_and_mobile_friendly():
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")

    assert 'class="post-media post-filter-' in dashboard
    assert "controls playsinline preload=" in dashboard
    assert "autoplay" not in dashboard.lower()


def test_mobile_experience_groups_features_by_personal_business_and_shared_context():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")

    assert "zrydy-mobile-experience.css" in base
    assert "zrydy-mobile-menu-group" in base
    assert "Personal" in base
    assert "Business" in base
    assert "Shared services" in base
    assert "{% if zrydy_account_mode == 'business' and zrydy_owned_business %}" in base
    assert "Personal space" in base
    assert "Business workspace" in base
    assert "Business discovery" in base
    assert "View public business page" in base
    assert "Discover businesses" in base
    assert "Edit business profile" in base
    assert "--zr-space-4: 16px" in css
    assert "gap: 18px" in css
    assert "grid-template-columns: minmax(0, 1fr)" in css
    assert "mall-ai-launcher span:last-child" in css


def test_personal_and_business_surfaces_have_mobile_specific_spacing_rules():
    css = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")
    assert ".me-profile-main" in css
    assert ".me-stat-grid" in css
    assert ".biz-directory-head" in css
    assert ".biz-grid" in css
    assert ".biz-hero" in css
    assert ".business-form" in css
    assert "env(safe-area-inset-bottom)" in css


def test_account_mode_switch_is_owned_business_only_and_csrf_protected():
    app = Path("app.py").read_text(encoding="utf-8")
    base = Path("templates/base.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")

    assert "@app.route('/account/mode', methods=['POST'])" in app
    assert "requested_mode not in {'personal', 'business'}" in app
    assert "WHERE owner_id = ?" in app
    assert "zrydy_account_mode" in app
    assert "zrydy-account-switcher" in base
    assert "name=\"csrf_token\"" in base
    assert ".zrydy-account-switcher-actions button" in css


def test_business_workspace_uses_owned_profile_and_real_existing_actions():
    app = Path("app.py").read_text(encoding="utf-8")
    page = Path("templates/business_home.html").read_text(encoding="utf-8")
    base = Path("templates/base.html").read_text(encoding="utf-8")

    assert "@app.route('/business/home')" in app
    assert "WHERE owner_id = ?" in app
    assert "render_template('business_home.html', profile=dict(row))" in app
    assert "url_for('business_manage')" in page
    assert "url_for('business_public_profile', slug=profile.slug)" in page
    assert "url_for('business_directory')" in page
    assert "Business workspace" in base
    assert "analytics" in page.lower()
    assert "not presented here as active features" in page


def test_zrydy_uses_dark_only_futuristic_theme_without_light_toggle():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-future-dark.css").read_text(encoding="utf-8")

    assert "zrydy-future-dark.css" in base
    assert "data-theme-toggle" not in base
    assert "color-scheme: dark" in css
    assert "body.light-mode" in css
    assert "display:none !important" in css
    assert "--zr-cyan:#4dd8c8" in css
    assert "backdrop-filter:blur" in css


def test_future_dark_is_loaded_on_auth_profile_and_messaging_pages():
    login = Path("templates/login.html").read_text(encoding="utf-8")
    profile = Path("templates/me.html").read_text(encoding="utf-8")
    messages = Path("templates/messages.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-future-dark.css").read_text(encoding="utf-8")

    assert "zrydy-future-dark.css" in login
    assert "zrydy-future-dark.css" in profile
    assert "zrydy-future-dark.css" in messages
    assert "data-theme-toggle" not in login
    assert "data-theme-toggle" not in profile
    assert "data-theme-toggle" not in messages
    assert "body.auth-page .auth-container" in css
    assert ".notification-panel" in css
    assert ".settings-content" in css


def test_settings_and_creator_studio_are_dark_only_and_load_future_skin():
    settings = Path("templates/settings.html").read_text(encoding="utf-8")
    creator = Path("templates/create_post.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-future-dark.css").read_text(encoding="utf-8")

    assert "zrydy-future-dark.css" in settings
    assert "zrydy-future-dark.css" in creator or "zrydy-future-dark.css" in Path("templates/base.html").read_text(encoding="utf-8")
    assert "dark-mode" in settings
    assert "name=\"theme\" value=\"dark\"" in settings
    assert "<option value=\"light\"" not in settings
    assert "data-theme-toggle" not in settings
    assert "settings-theme-note" in settings
    assert ".settings-theme-note" in css
    assert ".creator-studio" in css


def test_direct_and_group_chat_use_mobile_safe_dark_layout():
    direct = Path("templates/conversation.html").read_text(encoding="utf-8")
    group = Path("templates/group_conversation.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-future-dark.css").read_text(encoding="utf-8")

    assert "viewport-fit=cover" in direct
    assert "viewport-fit=cover" in group
    assert "data-theme-toggle" not in direct
    assert "data-theme-toggle" not in group
    assert "max-height:min(58dvh,calc(100dvh - 285px))" in css
    assert "env(safe-area-inset-bottom)" in css
    assert ".reply-form :is(input,textarea)" in css


def test_dark_only_controls_are_removed_from_remaining_primary_pages():
    for name in ["live.html", "friends.html", "help_board.html", "admin.html", "profile.html", "conversation.html", "group_conversation.html", "settings.html"]:
        page = Path("templates", name).read_text(encoding="utf-8")
        assert "data-theme-toggle" not in page, name


def test_mobile_feature_menu_is_vertical_and_respects_dynamic_viewport():
    mobile = Path("static/zrydy-mobile-v4.css").read_text(encoding="utf-8")
    experience = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")

    assert "min-height: 100dvh" in mobile
    assert "zrydy-mobile-feature-menu[open] .zrydy-mobile-feature-panel" in experience
    assert "display:block !important" in experience
    assert "max-height:min(68dvh,calc(100dvh - 104px - env(safe-area-inset-bottom)))" in experience
    assert "grid-template-columns:minmax(0,1fr)" in experience


def test_public_dashboard_uses_read_only_visitor_identity_and_interactions_require_login():
    app = Path("app.py").read_text(encoding="utf-8")
    dashboard_start = app.index("@app.route('/dashboard')")
    dashboard_end = app.index("@app.route('/search')", dashboard_start)
    dashboard_route = app[dashboard_start:dashboard_end]
    auth_start = app.index("def login_required(view):")
    auth_end = app.index("@app.before_request", auth_start)
    auth_guard = app[auth_start:auth_end]
    template = Path("templates/dashboard.html").read_text(encoding="utf-8")

    assert "'full_name': 'Visitor'" in dashboard_route
    assert "'username': 'visitor'" in dashboard_route
    assert "'Guest User'" not in dashboard_route
    assert "Please sign in or create an account to use this feature." in auth_guard
    assert "Your session expired. Please log in again." in auth_guard
    assert "{% if session.get('user_id') %}" in template
    assert "visitor-signin-prompt" in template
    assert "visitor-signin-action" in template


def test_mobile_feed_has_a_five_slot_dock_and_side_engagement_rail():
    css = Path("static/zrydy-phase1-feed.css").read_text(encoding="utf-8")
    assert "grid-template-columns: repeat(5, minmax(0, 1fr)) !important" in css
    assert "grid-template-columns: minmax(0, 1fr) 54px !important" in css
    assert "grid-column: 2 !important" in css
    assert "height: auto !important" in css
    assert "object-fit: contain !important" in css


def test_zrydy_premium_palette_uses_refined_ink_indigo_and_teal_tokens():
    css = Path("static/zrydy-future-dark.css").read_text(encoding="utf-8")
    assert "--zr-ink-950:#070a12" in css
    assert "--zr-purple-600:#6c63ff" in css
    assert "--zr-cyan:#4dd8c8" in css
    assert "--zr-text:#f5f6fa" in css


def test_visitor_navigation_shows_auth_choices_not_member_controls():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")

    assert "zrydy-visitor-menu-title" in base
    assert "Create a free account" in base
    assert "visitor-login-link" in dashboard
    assert "visitor-signup-link" in dashboard
    assert "visitor-welcome-card" in dashboard
    assert "{% if session.get('user_id') %}" in dashboard


def test_mobile_feed_more_menu_stays_in_flow_and_inside_viewport():
    css = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")
    assert "body.zrydy-shell-page .feed-more-menu[open] .feed-more-grid" in css
    assert "position: static !important" in css
    assert "grid-template-columns: minmax(0, 1fr) !important" in css
    assert "max-width: 100% !important" in css


def test_mobile_story_add_button_is_circular_and_creator_expands_after_selection():
    css = Path("static/zrydy-mobile-experience.css").read_text(encoding="utf-8")
    assert "aspect-ratio: 1 / 1 !important" in css
    assert "border-radius: 50% !important" in css
    assert ".story-create.has-selection" in css
    assert ".story-create.has-selection .story-composer-actions" in css


def test_private_account_can_see_own_active_story():
    app = Path("app.py").read_text(encoding="utf-8")
    assert "AND (s.user_id = ?" in app
    assert "(viewer_id, current_time, viewer_id, viewer_id, viewer_id, viewer_id)" in app
