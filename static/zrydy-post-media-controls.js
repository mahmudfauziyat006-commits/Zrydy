/* Zrydy in-post media controls: compact overlay actions, seek gestures and download links. */
(() => {
  'use strict';
  const cards = document.querySelectorAll('.zrydy-feed-layout .zrydy-post-card');
  cards.forEach((card) => {
    const main = card.querySelector('.post-main');
    const media = main && main.querySelector(':scope > .post-media');
    const actions = card.querySelector(':scope > .post-actions');
    if (!main) return;

    if (media) {
      const stage = document.createElement('div');
      stage.className = 'zrydy-media-stage';
      media.parentNode.insertBefore(stage, media);
      stage.appendChild(media);
      if (actions) {
        stage.appendChild(actions);
        actions.classList.remove('zrydy-actions-below');
        actions.classList.add('zrydy-overlay-ready');
      }
      const mediaUrl = media.currentSrc || media.src || (media.querySelector('source') && media.querySelector('source').src);
      if (mediaUrl && !stage.querySelector('.zrydy-download-media')) {
        const download = document.createElement('a');
        download.className = 'zrydy-download-media';
        download.href = mediaUrl;
        download.setAttribute('download', '');
        download.setAttribute('aria-label', 'Download this media');
        download.title = 'Download media';
        download.textContent = '⇩';
        if (actions) actions.appendChild(download);
        else {
          const wrap = document.createElement('aside');
          wrap.className = 'post-actions zrydy-overlay-ready';
          wrap.setAttribute('aria-label', 'Media actions');
          wrap.appendChild(download);
          stage.appendChild(wrap);
        }
      }

      if (media.tagName === 'VIDEO') {
        const video = media;
        video.controls = false;
        video.playsInline = true;
        video.setAttribute('aria-label', 'Tap to play or pause. Double-tap left or right to seek.');
        const seek = document.createElement('input');
        seek.type = 'range';
        seek.className = 'zrydy-video-seek';
        seek.min = '0'; seek.max = '1000'; seek.value = '0';
        seek.step = '1';
        seek.setAttribute('aria-label', 'Seek through video');
        seek.addEventListener('pointerdown', (event) => event.stopPropagation());
        seek.addEventListener('input', () => {
          if (Number.isFinite(video.duration) && video.duration > 0) {
            video.currentTime = (Number(seek.value) / 1000) * video.duration;
          }
        });
        stage.appendChild(seek);
        const syncSeek = () => {
          if (Number.isFinite(video.duration) && video.duration > 0 && !seek.matches(':active')) {
            seek.value = String(Math.round((video.currentTime / video.duration) * 1000));
          }
        };
        video.addEventListener('timeupdate', syncSeek);
        video.addEventListener('durationchange', syncSeek);

        // Playback and double-tap seeking are handled centrally by
        // zrydy-feed-interactions.js so each video has exactly one click listener.
      }
    } else if (actions) {
      // Text-only posts keep a compact inline toolbar; no empty side column.
      actions.classList.remove('zrydy-overlay-ready');
      main.appendChild(actions);
    }
  });
})();
