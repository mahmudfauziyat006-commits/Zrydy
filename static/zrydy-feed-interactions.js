/* Zrydy Phase 1 feed interactions.
   Feed videos are user-controlled: tap/click or press Space/Enter to play/pause.
   Only the most visible feed video may play; hidden tabs and off-screen videos pause. */
(() => {
  'use strict';

  const selector = '.zrydy-feed-layout .zrydy-post-card video.post-media';
  const videos = [];
  let observer = null;

  function pauseOtherVideos(current) {
    videos.forEach((video) => {
      if (video !== current && !video.paused) video.pause();
    });
  }

  function togglePlayback(video) {
    if (video.paused || video.ended) {
      pauseOtherVideos(video);
      const attempt = video.play();
      if (attempt && typeof attempt.catch === 'function') {
        attempt.catch(() => {
          video.dataset.playbackError = 'true';
          video.dataset.playState = 'paused';
        });
      }
    } else {
      video.pause();
    }
  }

  function bindVideo(video) {
    if (video.dataset.zrydyFeedBound === 'true') return;
    video.dataset.zrydyFeedBound = 'true';
    video.controls = false;
    video.playsInline = true;
    video.preload = 'metadata';
    video.tabIndex = 0;
    video.setAttribute('role', 'button');
    video.setAttribute('aria-label', 'Video paused. Tap or press Enter to play; tap again to pause.');
    video.setAttribute('title', 'Tap to play or pause');

    let lastTapAt = 0;
    let lastTapX = 0;
    video.addEventListener('click', (event) => {
      // A nearby second tap seeks instead of toggling playback a second time.
      if (event.detail > 0) {
        const now = Date.now();
        const rect = video.getBoundingClientRect();
        const x = event.clientX - rect.left;
        if (now - lastTapAt < 340 && Math.abs(x - lastTapX) < 110) {
          const direction = x >= rect.width / 2 ? 1 : -1;
          if (Number.isFinite(video.duration) && video.duration > 0) {
            video.currentTime = Math.max(0, Math.min(video.duration, video.currentTime + direction * 10));
          }
          lastTapAt = 0;
          event.preventDefault();
          return;
        }
        lastTapAt = now;
        lastTapX = x;
      }
      togglePlayback(video);
    });
    video.addEventListener('keydown', (event) => {
      if (event.key === ' ' || event.key === 'Enter') {
        event.preventDefault();
        togglePlayback(video);
      }
    });
    video.addEventListener('play', () => {
      delete video.dataset.playbackError;
      video.dataset.playState = 'playing';
      video.setAttribute('aria-label', 'Video playing. Tap or press Enter to pause.');
      pauseOtherVideos(video);
    });
    video.addEventListener('pause', () => {
      video.dataset.playState = 'paused';
      video.setAttribute('aria-label', 'Video paused. Tap or press Enter to play.');
    });
    video.addEventListener('ended', () => {
      video.dataset.playState = 'ended';
      video.setAttribute('aria-label', 'Video ended. Tap or press Enter to replay.');
    });
    videos.push(video);
  }

  function measureHeader() {
    const header = document.querySelector('.topbar');
    if (!header) return;
    const height = Math.ceil(header.getBoundingClientRect().height);
    if (height > 0) {
      document.documentElement.style.setProperty('--zr-feed-header-height', height + 'px');
    }
  }

  function initialise() {
    if (!document.body.classList.contains('zrydy-shell-page')) return;
    const isMobile = !!(window.matchMedia && window.matchMedia('(max-width: 760px)').matches);
    // Bind playback once on every screen size; the media-controls script only
    // adds the seek bar and overlay, never a second playback click handler.
    document.querySelectorAll(selector).forEach(bindVideo);
    if (!isMobile) return;

    document.documentElement.classList.add('zrydy-feed-snap-active');
    measureHeader();

    const header = document.querySelector('.topbar');
    if (header && 'ResizeObserver' in window) {
      const resizeObserver = new ResizeObserver(measureHeader);
      resizeObserver.observe(header);
    }
    window.addEventListener('resize', measureHeader, { passive: true });
    window.addEventListener('orientationchange', measureHeader, { passive: true });

    if ('IntersectionObserver' in window) {
      observer = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (entry.intersectionRatio < 0.35 && !entry.target.paused) {
            entry.target.pause();
          }
        });
      }, { threshold: [0, 0.2, 0.35, 0.6, 0.9] });
      videos.forEach((video) => observer.observe(video));
    }

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) videos.forEach((video) => {
        if (!video.paused) video.pause();
      });
    });
    window.addEventListener('pagehide', () => {
      videos.forEach((video) => {
        if (!video.paused) video.pause();
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialise, { once: true });
  } else {
    initialise();
  }
})();