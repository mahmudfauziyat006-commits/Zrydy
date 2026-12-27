/* Zrydy Phase 1 feed video behaviour.
   Videos never autoplay: tap the media to play/pause. Off-screen videos pause. */
(() => {
  'use strict';

  const selector = '.zrydy-feed-layout .zrydy-post-card video.post-media';

  function bindVideo(video) {
    if (video.dataset.zrydyFeedBound === 'true') return;
    video.dataset.zrydyFeedBound = 'true';
    video.playsInline = true;
    if (!video.getAttribute('preload')) video.setAttribute('preload', 'metadata');
    video.setAttribute('aria-label', 'Tap the video to play or pause');
    video.setAttribute('title', 'Tap to play or pause');

    video.addEventListener('click', () => {
      if (video.paused) {
        const attempt = video.play();
        if (attempt && typeof attempt.catch === 'function') {
          attempt.catch(() => {
            video.dataset.playbackError = 'true';
          });
        }
      } else {
        video.pause();
      }
    });

    video.addEventListener('play', () => {
      delete video.dataset.playbackError;
      video.dataset.playState = 'playing';
    });
    video.addEventListener('pause', () => {
      video.dataset.playState = 'paused';
    });
    video.addEventListener('ended', () => {
      video.dataset.playState = 'ended';
    });
  }

  function initialise() {
    const videos = Array.from(document.querySelectorAll(selector));
    videos.forEach(bindVideo);

    if ('IntersectionObserver' in window) {
      const observer = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting || entry.intersectionRatio < 0.2) {
            if (!entry.target.paused) entry.target.pause();
          }
        });
      }, { threshold: [0, 0.2, 0.5] });
      videos.forEach((video) => observer.observe(video));
    }

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        videos.forEach((video) => {
          if (!video.paused) video.pause();
        });
      }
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
