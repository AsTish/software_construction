document.querySelectorAll('.password-toggle').forEach((button) => {
    const input = document.getElementById(button.getAttribute('aria-controls'));
    if (!input) return;

    button.hidden = false;
    button.addEventListener('click', () => {
        const visible = input.type === 'password';
        input.type = visible ? 'text' : 'password';
        const label = visible ? 'Скрыть пароль' : 'Показать пароль';
        button.setAttribute('aria-label', label);
        button.title = label;
        button.classList.toggle('password-visible', visible);
    });
});
