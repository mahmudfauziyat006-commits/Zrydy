(() => {
  const init = () => {
    const root = document.getElementById('mall-ai-widget');
    if (!root || root.dataset.ready === '1') return;
    root.dataset.ready = '1';
    const launcher = document.getElementById('mall-ai-launcher');
    const panel = document.getElementById('mall-ai-panel');
    const close = document.getElementById('mall-ai-close');
    const form = document.getElementById('mall-ai-form');
    const input = document.getElementById('mall-ai-query');
    const log = document.getElementById('mall-ai-log');
    const csrf = document.getElementById('mall-ai-csrf');

    const setOpen = (open) => {
      panel.hidden = !open;
      launcher.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) input.focus();
      else launcher.focus();
    };
    const addMessage = (text, type, href, label, tip) => {
      const item = document.createElement('div');
      item.className = 'mall-ai-message' + (type ? ' ' + type : '');
      item.appendChild(document.createTextNode(text));
      if (tip) {
        const note = document.createElement('p');
        note.className = 'mall-ai-tip';
        note.textContent = '💡 ' + tip;
        item.appendChild(note);
      }
      if (href) {
        const link = document.createElement('a');
        link.href = href;
        link.textContent = label || 'Open destination';
        item.appendChild(document.createElement('br'));
        item.appendChild(link);
      }
      log.appendChild(item);
      log.scrollTop = log.scrollHeight;
      return item;
    };

    addMessage('You can talk to me naturally. Ask a question, request a tip, or tell me where you want to go.', 'assistant', null, null, 'Try “How do I create a business profile?” or “Where are my privacy settings?”');

    launcher.addEventListener('click', () => setOpen(panel.hidden));
    close.addEventListener('click', () => setOpen(false));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !panel.hidden) setOpen(false);
    });
    root.querySelectorAll('[data-mall-ai-prompt]').forEach((button) => {
      button.addEventListener('click', () => {
        input.value = button.getAttribute('data-mall-ai-prompt') || '';
        form.requestSubmit();
      });
    });
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const query = input.value.trim();
      if (!query) return;
      addMessage(query, 'user');
      input.value = '';
      const pending = addMessage('Let me find the right place…', 'assistant');
      const submit = form.querySelector('button[type="submit"]');
      submit.disabled = true;
      try {
        const response = await fetch('/mall-ai/resolve', {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrf ? csrf.value : ''
          },
          body: JSON.stringify({ query })
        });
        const data = await response.json();
        pending.remove();
        if (!response.ok) {
          addMessage(data.message || 'I could not understand that request. Try a feature name or search phrase.', 'assistant', null, null, data.tip);
          return;
        }
        addMessage(data.message || 'Here is the best place to start.', 'assistant', data.url, data.label ? 'Open ' + data.label : 'Open results', data.tip);
      } catch (_error) {
        pending.remove();
        addMessage('I could not reach the navigation service. Please try again.', 'assistant');
      } finally {
        submit.disabled = false;
      }
    });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
