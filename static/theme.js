(function () {
    const body = document.body;
    const preferences = document.getElementById('zrydy-user-preferences');
    const savedTheme = preferences ? preferences.dataset.theme : localStorage.getItem('zrydy-theme');
    const toggles = function () { return document.querySelectorAll('[data-theme-toggle]'); };

    function updateThemeControls(theme) {
        toggles().forEach(function (toggle) {
            const nextMode = theme === 'dark' ? 'light' : 'dark';
            if (toggle.classList.contains('dock-theme')) {
                toggle.setAttribute('aria-label', 'Switch to ' + nextMode + ' mode');
            } else {
                toggle.textContent = nextMode === 'light' ? 'Light mode' : 'Dark mode';
                toggle.setAttribute('aria-label', 'Switch to ' + nextMode + ' mode');
            }
            toggle.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
        });
        const dashboardToggle = document.getElementById('theme-toggle');
        if (dashboardToggle) {
            dashboardToggle.textContent = theme === 'dark' ? 'Light mode' : 'Dark mode';
            dashboardToggle.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
        }
    }

    function applyTheme(theme) {
        body.classList.toggle('dark-mode', theme === 'dark');
        body.classList.toggle('light-mode', theme === 'light');
        if (preferences) {
            body.classList.toggle('zrydy-high-contrast', preferences.dataset.highContrast === 'true');
            body.classList.toggle('zrydy-reduced-motion', preferences.dataset.reduceMotion === 'true');
            body.classList.toggle('zrydy-large-text', preferences.dataset.largerText === 'true');
            body.classList.toggle('zrydy-low-data', preferences.dataset.lowData === 'true');
        }
        updateThemeControls(theme);
    }

    function setTheme(theme) {
        const next = theme === 'light' ? 'light' : 'dark';
        if (!preferences) localStorage.setItem('zrydy-theme', next);
        applyTheme(next);
    }

    applyTheme(savedTheme === 'light' ? 'light' : 'dark');
    document.addEventListener('click', function (event) {
        const passwordToggle = event.target.closest('[data-password-toggle]');
        if (!passwordToggle) return;
        const input = document.getElementById(passwordToggle.dataset.passwordToggle);
        if (!input || input.disabled) return;
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        passwordToggle.textContent = show ? 'Hide' : 'Show';
        const label = input.labels && input.labels[0] ? input.labels[0].textContent.trim().toLowerCase() : 'password';
        passwordToggle.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + label);
        passwordToggle.setAttribute('aria-pressed', show ? 'true' : 'false');
        input.focus();
    });

    document.addEventListener('click', function (event) {
        const createButton = event.target.closest('#desktop-create, #mobile-create');
        if (!createButton) return;
        const createUrl = createButton.dataset.createUrl;
        if (createUrl) window.location.assign(createUrl);
    });
    window.zrydySetTheme = setTheme;
    function toggleTheme() {
        const next = body.classList.contains('dark-mode') ? 'light' : 'dark';
        if (!preferences) {
            setTheme(next);
            return;
        }
        const csrf = preferences.querySelector('input[name="csrf_token"]');
        fetch(preferences.dataset.themeUrl, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrf ? csrf.value : '',
                'X-Requested-With': 'fetch'
            },
            body: JSON.stringify({theme: next})
        }).then(function (response) {
            if (!response.ok) throw new Error('Theme could not be saved.');
            return response.json();
        }).then(function (result) {
            preferences.dataset.theme = result.theme;
            setTheme(result.theme);
            if (window.zrydyToast) window.zrydyToast('Theme saved and applied.');
        }).catch(function () {
            if (window.zrydyToast) window.zrydyToast('Theme could not be saved. Please try again.');
        });
    }

    document.addEventListener('click', function (event) {
        const toggle = event.target.closest('[data-theme-toggle], #theme-toggle, #profile-theme-toggle');
        if (toggle) {
            event.preventDefault();
            toggleTheme();
        }
        if (event.target.closest('#theme-toggle')) updateThemeControls(body.classList.contains('dark-mode') ? 'dark' : 'light');
    });

    document.querySelectorAll('.flash').forEach(function (flash) {
        flash.setAttribute('role', /error|danger/i.test(flash.className) ? 'alert' : 'status');
        flash.setAttribute('aria-live', /error|danger/i.test(flash.className) ? 'assertive' : 'polite');
    });

    if (!body.classList.contains('social-body')) return;

    // Keep online presence and unread badges fresh without reloading the page.
    if (preferences && preferences.dataset.presenceUrl) {
        const presenceUrl = preferences.dataset.presenceUrl;
        const csrfInput = preferences.querySelector('input[name="csrf_token"]');
        const csrfToken = csrfInput ? csrfInput.value : '';
        const sendPresence = function () {
            if (document.visibilityState === 'hidden') return;
            fetch(presenceUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {'X-CSRFToken': csrfToken, 'X-Requested-With': 'fetch'}
            }).catch(function () {});
        };
        sendPresence();
        window.setInterval(sendPresence, 45000);
        document.addEventListener('visibilitychange', sendPresence);
    }

    if (preferences && preferences.dataset.notificationsUrl) {
        const notificationsUrl = preferences.dataset.notificationsUrl;
        const updateUnreadBadges = function () {
            fetch(notificationsUrl, {credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}})
                .then(function (response) { if (!response.ok) throw new Error('Unread counts unavailable'); return response.json(); })
                .then(function (data) {
                    const updates = [
                        ['messages', Number(data.message_count || 0)],
                        ['notifications', Number(data.notification_count || 0)]
                    ];
                    updates.forEach(function (entry) {
                        const type = entry[0], count = entry[1];
                        document.querySelectorAll('[data-unread-type="' + type + '"]').forEach(function (badge) {
                            badge.textContent = count > 99 ? '99+' : (count ? String(count) : '');
                            badge.hidden = count < 1;
                        });
                        const legacy = document.querySelector(type === 'messages' ? '#messages-link b' : '#notification-link b');
                        if (legacy) legacy.textContent = count > 99 ? '99+' : (count ? String(count) : '');
                    });
                }).catch(function () {});
        };
        updateUnreadBadges();
        window.setInterval(updateUnreadBadges, 30000);
    }

    if (preferences && preferences.dataset.lowData === 'true') {
        document.querySelectorAll('img').forEach(function (image) {
            if (!image.hasAttribute('loading')) image.loading = 'lazy';
            image.decoding = 'async';
            if (!image.hasAttribute('fetchpriority')) image.setAttribute('fetchpriority', 'low');
        });
    }

    const toast = document.createElement('div');
    toast.className = 'zrydy-toast-region';
    toast.setAttribute('role', 'status');
    toast.setAttribute('aria-live', 'polite');
    toast.setAttribute('aria-atomic', 'true');
    toast.hidden = true;
    document.body.appendChild(toast);
    let toastTimer;
    window.zrydyToast = function (message) {
        toast.textContent = message;
        toast.hidden = false;
        toast.classList.add('visible');
        window.clearTimeout(toastTimer);
        toastTimer = window.setTimeout(function () {
            toast.hidden = true;
            toast.classList.remove('visible');
        }, 3600);
    };

    const mainContent = document.getElementById('main-content');
    function showLoadingState(message) {
        if (!mainContent || mainContent.querySelector('[data-navigation-state="loading"]')) return;
        mainContent.setAttribute('aria-busy', 'true');
        const status = document.createElement('p');
        status.className = 'muted';
        status.setAttribute('role', 'status');
        status.dataset.navigationState = 'loading';
        status.textContent = message;
        const skeleton = document.createElement('div');
        skeleton.className = 'zrydy-skeleton';
        skeleton.setAttribute('aria-hidden', 'true');
        mainContent.prepend(skeleton);
        mainContent.prepend(status);
    }

    document.addEventListener('click', function (event) {
        const link = event.target.closest('a[href]');
        if (!link || link.hasAttribute('data-modal-open') || link.target || event.defaultPrevented ||
            event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        const destination = new URL(link.href, window.location.href);
        if (destination.origin === window.location.origin &&
            (destination.pathname !== window.location.pathname || destination.search !== window.location.search)) {
            showLoadingState('Loading page…');
        }
    });

    document.querySelectorAll('[role="tablist"]').forEach(function (tablist) {
        const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
        tabs.forEach(function (tab, index) {
            const panel = document.getElementById(tab.getAttribute('aria-controls'));
            if (!panel) return;
            const selected = tab.getAttribute('aria-selected') === 'true' || (!tabs.some(function (item) { return item.getAttribute('aria-selected') === 'true'; }) && index === 0);
            tab.setAttribute('aria-selected', selected ? 'true' : 'false');
            tab.tabIndex = selected ? 0 : -1;
            panel.hidden = !selected;
        });
        tablist.addEventListener('keydown', function (event) {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            const available = tabs.filter(function (tab) { return document.getElementById(tab.getAttribute('aria-controls')); });
            if (!available.length) return;
            const selectedIndex = Math.max(0, available.findIndex(function (tab) { return tab.getAttribute('aria-selected') === 'true'; }));
            const nextIndex = event.key === 'Home' ? 0 : event.key === 'End' ? available.length - 1 : (selectedIndex + (event.key === 'ArrowRight' ? 1 : -1) + available.length) % available.length;
            event.preventDefault();
            available[nextIndex].click();
            available[nextIndex].focus();
        });
        tablist.addEventListener('click', function (event) {
            const chosen = event.target.closest('[role="tab"]');
            if (!chosen || !tabs.includes(chosen)) return;
            tabs.forEach(function (tab) {
                const panel = document.getElementById(tab.getAttribute('aria-controls'));
                const selected = tab === chosen;
                tab.setAttribute('aria-selected', selected ? 'true' : 'false');
                tab.tabIndex = selected ? 0 : -1;
                if (panel) panel.hidden = !selected;
            });
        });
    });

    document.addEventListener('click', function (event) {
        const opener = event.target.closest('[data-modal-open]');
        if (opener) {
            const dialog = document.getElementById(opener.getAttribute('data-modal-open'));
            if (dialog && typeof dialog.showModal === 'function') {
                dialog.returnFocusTo = opener;
                dialog.showModal();
            }
        }
        if (event.target.closest('[data-modal-close]')) {
            const dialog = event.target.closest('dialog');
            if (dialog && dialog.open) dialog.close();
        }
    });
    document.addEventListener('close', function (event) {
        const dialog = event.target;
        if (dialog && dialog.tagName === 'DIALOG' && dialog.returnFocusTo) {
            dialog.returnFocusTo.focus();
            delete dialog.returnFocusTo;
        }
    }, true);

    document.querySelectorAll('form[data-auto-save]').forEach(function (form) {
        form.addEventListener('change', function (event) {
            if (!event.target.matches('input[type="hidden"]')) {
                form.requestSubmit();
            }
        });
    });
    document.addEventListener('submit', function (event) {
        const form = event.target.closest('form[data-confirm]');
        if (form && !window.confirm(form.dataset.confirm)) event.preventDefault();
        if (!event.defaultPrevented && event.target && event.target.tagName === 'FORM') {
            event.target.setAttribute('aria-busy', 'true');
            showLoadingState('Saving your changes…');
        }
    });

    const focusTimer = document.querySelector('[data-focus-session-minutes]');
    if (focusTimer) {
        const duration = Number.parseInt(focusTimer.dataset.focusSessionMinutes, 10);
        if (Number.isFinite(duration) && duration > 0) {
            const endAt = Date.now() + duration * 60 * 1000;
            let timerId;
            function updateFocusTimer() {
                const remaining = Math.max(0, Math.ceil((endAt - Date.now()) / 1000));
                if (remaining === 0) {
                    focusTimer.textContent = 'Focus session complete. Take a short break.';
                    focusTimer.setAttribute('role', 'status');
                    focusTimer.setAttribute('aria-live', 'polite');
                    window.clearInterval(timerId);
                    return;
                }
                const minutes = Math.floor(remaining / 60);
                const seconds = remaining % 60;
                focusTimer.textContent = 'Focus session · ' + minutes + ':' + String(seconds).padStart(2, '0') + ' remaining';
            }
            updateFocusTimer();
            timerId = window.setInterval(updateFocusTimer, 1000);
        }
    }

    const dialog = document.createElement('dialog');
    dialog.className = 'zrydy-command-palette';
    dialog.setAttribute('aria-labelledby', 'zrydy-command-title');
    dialog.innerHTML = '<div class="zrydy-command-inner"><button class="zrydy-command-close" type="button" aria-label="Close command menu">Close</button><h2 id="zrydy-command-title">Quick navigation</h2><label for="zrydy-command-search">Search actions</label><input id="zrydy-command-search" type="search" autocomplete="off" placeholder="Search pages and actions"><nav class="zrydy-command-list" aria-label="Quick actions"></nav></div>';
    const commandList = dialog.querySelector('.zrydy-command-list');
    const added = new Set();
    document.querySelectorAll('.zrydy-rail-nav a[href], .zrydy-mobile-dock a[href], .topbar a.brand[href]').forEach(function (link) {
        const href = link.href;
        const label = link.textContent.trim().replace(/\s+/g, ' ');
        if (!href || !label || added.has(href)) return;
        added.add(href);
        const item = document.createElement('a');
        item.href = href;
        item.textContent = label;
        item.dataset.searchText = label.toLowerCase();
        commandList.appendChild(item);
    });
    const themeAction = document.createElement('button');
    themeAction.type = 'button';
    themeAction.textContent = 'Toggle color theme';
    themeAction.dataset.searchText = 'toggle color theme appearance';
    themeAction.addEventListener('click', function () {
        toggleTheme();
        dialog.close();
    });
    commandList.appendChild(themeAction);
    const search = dialog.querySelector('#zrydy-command-search');
    search.addEventListener('input', function () {
        const query = search.value.trim().toLowerCase();
        commandList.querySelectorAll('a, button').forEach(function (item) {
            item.hidden = !item.dataset.searchText.includes(query);
        });
    });
    dialog.querySelector('.zrydy-command-close').addEventListener('click', function () { dialog.close(); });
    document.body.appendChild(dialog);

    let restoreFocus = null;
    function openPalette() {
        if (dialog.open) return;
        restoreFocus = document.activeElement;
        dialog.showModal();
        search.value = '';
        search.dispatchEvent(new Event('input'));
        search.focus();
    }
    dialog.addEventListener('close', function () {
        if (restoreFocus && typeof restoreFocus.focus === 'function') restoreFocus.focus();
    });
    document.addEventListener('keydown', function (event) {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
            event.preventDefault();
            openPalette();
        }
    });
    // Capture feed gestures before page widgets can swallow them.
    const feedCards = Array.from(document.querySelectorAll('body.zrydy-shell-page .zrydy-feed-layout .post-grid > .post-card'));
    if (feedCards.length) {
        document.documentElement.classList.add('zrydy-post-scroll');
        let feedMoveLocked = false;
        let wheelGestureTimer = null;
        let touchStartY = null;
        function nearestFeedCard() {
            const anchor = Math.min(window.innerHeight * 0.22, 180);
            let best = 0, distance = Infinity;
            feedCards.forEach(function (card, index) {
                const rect = card.getBoundingClientRect();
                const d = Math.abs(rect.top - anchor);
                if (d < distance) { distance = d; best = index; }
            });
            return best;
        }
        function moveFeed(direction) {
            if (feedMoveLocked) return;
            const current = nearestFeedCard();
            const next = Math.max(0, Math.min(feedCards.length - 1, current + direction));
            if (next === current) return;
            feedMoveLocked = true;
            feedCards[next].scrollIntoView({
                behavior: body.classList.contains('zrydy-reduced-motion') ? 'auto' : 'smooth',
                block: 'start'
            });
            window.setTimeout(function () { feedMoveLocked = false; }, 900);
        }
        function isInteractive(target) {
            return target && target.closest && target.closest('input, textarea, select, button, a, summary, audio, video, [contenteditable="true"], [role="textbox"], .modal, dialog');
        }
        document.addEventListener('wheel', function (event) {
            if (isInteractive(event.target) || Math.abs(event.deltaY) < Math.abs(event.deltaX) || Math.abs(event.deltaY) < 12) return;
            event.preventDefault();
            if (wheelGestureTimer) return;
            moveFeed(event.deltaY > 0 ? 1 : -1);
            wheelGestureTimer = window.setTimeout(function () { wheelGestureTimer = null; }, 850);
        }, {passive:false, capture:true});
        document.addEventListener('touchstart', function (event) {
            if (event.touches.length === 1 && !isInteractive(event.target)) touchStartY = event.touches[0].clientY;
            else touchStartY = null;
        }, {passive:true, capture:true});
        document.addEventListener('touchend', function (event) {
            if (touchStartY === null || !event.changedTouches.length) return;
            const delta = touchStartY - event.changedTouches[0].clientY;
            touchStartY = null;
            if (Math.abs(delta) > 45 && !isInteractive(event.target)) moveFeed(delta > 0 ? 1 : -1);
        }, {passive:true, capture:true});
        document.addEventListener('keydown', function (event) {
            if (!['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp'].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || isInteractive(event.target)) return;
            event.preventDefault();
            moveFeed(event.key === 'ArrowDown' || event.key === 'PageDown' ? 1 : -1);
        }, true);
    }

})();
