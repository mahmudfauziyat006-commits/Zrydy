(() => {
  const mountMobileFeatureMenu = () => {
    const menu = document.querySelector('.zrydy-mobile-feature-menu');
    const header = document.querySelector('.topbar');
    if (!menu || !header) return;

    // Keep the all-features entry with the page header, not floating over content.
    if (menu.parentElement !== header) header.appendChild(menu);

    const summary = menu.querySelector(':scope > summary');
    if (summary && !summary.getAttribute('aria-label')) {
      summary.setAttribute('aria-label', 'Open all Zrydy features');
    }
  };

  const closeMenuOnOutsidePress = (event) => {
    const menu = document.querySelector('.zrydy-mobile-feature-menu');
    if (menu && menu.open && !menu.contains(event.target)) {
      menu.open = false;
    }
  };

  const init = () => {
    mountMobileFeatureMenu();
    document.addEventListener('pointerdown', closeMenuOnOutsidePress);
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        const menu = document.querySelector('.zrydy-mobile-feature-menu');
        if (menu) menu.open = false;
      }
    });
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
