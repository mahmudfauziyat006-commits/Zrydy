(function () {
    document.querySelectorAll('[data-password-visibility]').forEach(function (button) {
        const input = document.getElementById(button.dataset.passwordVisibility);
        if (!input) return;

        button.addEventListener('click', function () {
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            button.textContent = show ? 'Hide' : 'Show';
            button.setAttribute('aria-pressed', show ? 'true' : 'false');
            const label = input.labels && input.labels.length
                ? input.labels[0].textContent.trim().toLowerCase()
                : 'password';
            button.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + label);
            input.focus({preventScroll: true});
        });
    });
})();
