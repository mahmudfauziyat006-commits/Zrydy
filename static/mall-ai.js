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

    const setOpen = (open) => {
      panel.hidden = !open;
      launcher.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) input.focus();
      else launcher.focus();
    };

    const addMessage = (text, type, href, label) => {
      const item = document.createElement('div');
      item.className = 'mall-ai-message' + (type ? ' ' + type : '');
      item.appendChild(document.createTextNode(text || 'I’m here with you.'));
      if (href) {
        const link = document.createElement('a');
        link.href = href;
        link.textContent = label || 'Open destination';
        item.appendChild(document.createElement('br'));
        item.appendChild(link);
      }
      log.appendChild(item);
      // The panel has a constrained, independently scrolling transcript. Wait for
      // layout before moving it so the newest answer is visible without manual scrolling.
      const revealLatest = () => {
        log.scrollTop = log.scrollHeight;
        item.scrollIntoView({block: 'end', inline: 'nearest', behavior: 'auto'});
        log.scrollTop = log.scrollHeight;
      };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(revealLatest);
      else window.setTimeout(revealLatest, 0);
      return item;
    };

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
      const pending = addMessage('Thinking…', 'assistant');
      form.setAttribute('aria-busy', 'true');
      const submit = form.querySelector('button[type="submit"]');
      submit.disabled = true;
      input.disabled = true;
      try {
        // Refresh the token at send-time so a long-lived page does not reuse
        // a token from a session that has since changed or expired.
        const tokenResponse = await fetch('/mall-ai/csrf-token', {
          method: 'GET',
          credentials: 'same-origin',
          cache: 'no-store',
          headers: { 'Accept': 'application/json' }
        });
        if (!tokenResponse.ok) {
          throw new Error('Could not refresh the security token. Please reload the page and try again.');
        }
        const tokenData = await tokenResponse.json();
        const csrfToken = String(tokenData.csrf_token || '').trim();
        if (!csrfToken) {
          throw new Error('The security token was empty. Please reload the page and try again.');
        }

        const response = await fetch('/mall-ai/resolve', {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
          },
          body: JSON.stringify({ query })
        });
        const responseText = await response.text();
        let data = {};
        try {
          data = responseText ? JSON.parse(responseText) : {};
        } catch (_parseError) {
          data = { message: responseText || 'The server returned an unreadable response.' };
        }
        pending.remove();
        if (!response.ok) {
          addMessage(
            data.message || data.error || 'Zrydy AI could not process that request (HTTP ' + response.status + '). Please try again.',
            'assistant'
          );
          return;
        }
        const hasDestination = Boolean(data.url);
        const linkLabel = data.kind === 'search' ? 'View search results' :
          (data.label ? 'Open ' + data.label : 'Open destination');
        const answer = addMessage(
          data.message || 'I’m here. What would you like to do next?',
          'assistant',
          hasDestination ? data.url : null,
          linkLabel
        );
        answer.classList.add('mall-ai-latest-response');
        // Keep the latest answer in view even when the panel resized during the request.
        requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; answer.scrollIntoView({block: 'end', behavior: 'auto'}); });
      } catch (_error) {
        pending.remove();
        addMessage('I couldn’t reach Zrydy just now. Check your connection and try me again.', 'assistant');
      } finally {
        submit.disabled = false;
        input.disabled = false;
        form.removeAttribute('aria-busy');
        input.focus();
      }
    });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();