(() => {
    const password = document.getElementById('password');
    const confirm = document.getElementById('confirm_password');

    function feedback(input, message) {
        input.setCustomValidity(message);
        input.setAttribute('aria-invalid', String(!!message));
        input.classList.toggle('is-invalid', !!message);
        document.getElementById(input.getAttribute('aria-describedby')).textContent = message;
    }

    function validatePassword() {
        const value = password.value;
        let message = '';
        if (value.length < 8) message = '8자리 이상이어야 합니다.';
        else if (/\s/.test(value)) message = '공백은 허용하지 않습니다.';
        else if (/[^\x21-\x7e]/.test(value)) message = '영숫자, 기호만 사용 가능합니다.';
        feedback(password, message);
    }

    function validateConfirmation() {
        feedback(confirm, confirm.value && confirm.value === password.value ? '' : '비밀번호가 일치하지 않습니다.');
    }

    password.addEventListener('input', () => {
        validatePassword();
        if (confirm.value) validateConfirmation();
    });
    confirm.addEventListener('input', validateConfirmation);
    for (const input of [password, confirm]) {
        input.addEventListener('invalid', event => {
            event.preventDefault();
            if (input === password) validatePassword();
            else validateConfirmation();
        });
    }
})();
