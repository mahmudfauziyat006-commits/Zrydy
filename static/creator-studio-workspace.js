/* Zrydy single-screen creator workspace.
   Reuses the existing form controls and editor logic; this file only composes the UI. */
(() => {
  const form = document.querySelector('.create-post-card form');
  if (!form || form.dataset.singleScreenReady === 'true') return;
  form.dataset.singleScreenReady = 'true';

  const workspace = document.createElement('div');
  workspace.className = 'zrydy-editor-workspace';
  workspace.setAttribute('aria-label', 'Single-screen Creator Studio');

  const rail = document.createElement('nav');
  rail.className = 'zrydy-editor-rail';
  rail.setAttribute('aria-label', 'Editor tools');

  const stage = document.createElement('section');
  stage.className = 'zrydy-editor-stage';
  stage.setAttribute('aria-label', 'Media preview');

  const stageTop = document.createElement('div');
  stageTop.className = 'zrydy-editor-stage-top';
  stageTop.innerHTML = '<span>CANVAS PREVIEW</span><span class="zrydy-editor-live">● LIVE PREVIEW</span>';

  const stageContent = document.createElement('div');
  stageContent.className = 'zrydy-editor-stage-content';

  const assets = document.createElement('div');
  assets.className = 'zrydy-editor-assets';
  assets.innerHTML = '<div class="zrydy-editor-assets-heading">POST ASSETS</div><div class="zrydy-editor-asset-row"><span>▧ Media</span><strong id="zrydy-editor-media-name">No media selected</strong></div><div class="zrydy-editor-asset-row"><span>♫ Audio</span><strong id="zrydy-editor-audio-name">No soundtrack</strong></div>';

  const inspector = document.createElement('aside');
  inspector.className = 'zrydy-editor-inspector';
  inspector.setAttribute('aria-label', 'Editing controls');

  const panelDefs = [
    { id: 'media', label: 'Media', icon: '▧', title: 'Add media' },
    { id: 'adjust', label: 'Adjust', icon: '✦', title: 'Edit media' },
    { id: 'audio', label: 'Audio', icon: '♫', title: 'Sound and voice' },
    { id: 'details', label: 'Details', icon: '☷', title: 'Post details' }
  ];
  const panels = {};
  panelDefs.forEach((def, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'zrydy-editor-tool' + (index === 0 ? ' is-active' : '');
    button.dataset.editorTab = def.id;
    button.setAttribute('aria-controls', 'zrydy-editor-panel-' + def.id);
    button.setAttribute('aria-selected', index === 0 ? 'true' : 'false');
    button.innerHTML = '<span aria-hidden="true">' + def.icon + '</span><small>' + def.label + '</small>';
    rail.appendChild(button);

    const panel = document.createElement('section');
    panel.className = 'zrydy-editor-panel' + (index === 0 ? ' is-active' : '');
    panel.id = 'zrydy-editor-panel-' + def.id;
    panel.dataset.editorPanel = def.id;
    panel.hidden = index !== 0;
    panel.innerHTML = '<div class="zrydy-editor-panel-heading"><span>' + def.title + '</span><span class="zrydy-editor-panel-dot"></span></div>';
    inspector.appendChild(panel);
    panels[def.id] = panel;
  });

  const hiddenInputs = Array.from(form.querySelectorAll(':scope > input[type="hidden"]'));
  const anchor = hiddenInputs.length ? hiddenInputs[hiddenInputs.length - 1] : null;
  if (anchor) anchor.insertAdjacentElement('afterend', workspace);
  else form.insertBefore(workspace, form.firstChild);

  workspace.append(rail, stage, inspector);
  stage.append(stageTop, stageContent, assets);

  const move = (selector, target) => {
    const node = form.querySelector(selector);
    if (node) target.appendChild(node);
    return node;
  };
  const moveLabel = (forId, target) => move('label[for="' + forId + '"]', target);

  // Keep the caption and its helpers inside Details so the editor is one coherent workspace.
  moveLabel('caption', panels.details);
  move('#caption', panels.details);
  move('.creator-caption-meta', panels.details);
  move('.creator-caption-tools', panels.details);

  // Media controls stay in the same form, so existing upload and drag/drop behavior remains intact.
  moveLabel('media', stageContent);
  move('#creator-upload-zone', stageContent);
  move('#creator-selected-media', panels.media);
  move('.creator-slideshow-group', panels.media);

  // The actual preview remains in the centre canvas. Editing controls live in the Adjust inspector.
  const preview = move('#creator-preview', stageContent);
  if (preview) {
    move('#creator-filter', panels.adjust);
    moveLabel('creator-filter', panels.adjust);
    move('.creator-edit-toolbar', panels.adjust);
    move('.creator-adjustments', panels.adjust);
    move('#creator-edit-status', panels.adjust);
    move('.creator-overlay-group', panels.adjust);
    move('#creator-video-trim', panels.adjust);
    move('#creator-clear', panels.adjust);
  }

  // Existing media on an edited post remains visible in the central canvas.
  move('.me-current-draft-media', stageContent);

  moveLabel('soundtrack', panels.audio);
  move('#soundtrack', panels.audio);
  move('#soundtrack-preview', panels.audio);
  move('.creator-audio-group', panels.audio);
  const existingAudioLabel = Array.from(form.querySelectorAll('p.muted')).find(node => /Current background sound/.test(node.textContent || ''));
  if (existingAudioLabel) {
    panels.audio.appendChild(existingAudioLabel);
    const existingAudioPlayer = existingAudioLabel.nextElementSibling;
    if (existingAudioPlayer && existingAudioPlayer.matches('audio')) panels.audio.appendChild(existingAudioPlayer);
  }

  move('.toggle-row', panels.details);
  moveLabel('privacy', panels.details);
  move('#privacy', panels.details);

  // Keep the camera dialog inside the form and outside the visible editing columns.
  move('#creator-camera-modal', workspace);

  // A compact, live asset list makes the workspace feel like an editor without faking timeline controls.
  const mediaName = document.getElementById('zrydy-editor-media-name');
  const audioName = document.getElementById('zrydy-editor-audio-name');
  const updateFileName = (input, output, fallback) => {
    if (!input || !output) return;
    const file = input.files && input.files[0];
    output.textContent = file ? file.name : fallback;
    output.title = output.textContent;
  };
  ['media', 'camera-media'].forEach(id => {
    const input = document.getElementById(id);
    if (input) input.addEventListener('change', () => updateFileName(input, mediaName, 'No media selected'));
  });
  const soundtrack = document.getElementById('soundtrack');
  if (soundtrack) soundtrack.addEventListener('change', () => updateFileName(soundtrack, audioName, 'No soundtrack'));
  updateFileName(document.getElementById('media'), mediaName, 'No media selected');
  updateFileName(soundtrack, audioName, 'No soundtrack');

  rail.addEventListener('click', event => {
    const button = event.target.closest('[data-editor-tab]');
    if (!button) return;
    const tab = button.dataset.editorTab;
    rail.querySelectorAll('[data-editor-tab]').forEach(item => {
      const active = item === button;
      item.classList.toggle('is-active', active);
      item.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    Object.entries(panels).forEach(([id, panel]) => {
      const active = id === tab;
      panel.hidden = !active;
      panel.classList.toggle('is-active', active);
    });
  });

  // Start with the canvas and the relevant first tool visible; never navigate away to edit.
  const mediaInput = document.getElementById('media');
  if (mediaInput && mediaInput.files && mediaInput.files.length) {
    const adjustButton = rail.querySelector('[data-editor-tab="adjust"]');
    if (adjustButton) adjustButton.click();
  }
})();
