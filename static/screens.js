(() => {
    const {types, items} = JSON.parse(document.getElementById('screen-data').textContent);
    const root = document.querySelector('.screens');
    const preset = root.querySelector('#presetSelect');
    preset.addEventListener('change', () => {
        const url = new URL(location.href);
        url.searchParams.set('preset', preset.value);
        location.assign(url);
    });
    // Keep history navigation in sync with the server-rendered rows.
    window.addEventListener('pageshow', () => {
        if (!preset.disabled) preset.selectedIndex = Array.from(preset.options).findIndex(option => option.defaultSelected);
    });

    const deploy = root.querySelector('#deploy');
    if (deploy) {
        const all = deploy.querySelector('#selectAll');
        const devices = Array.from(deploy.querySelectorAll('[name=terminal_id]'));
        const submit = deploy.querySelector('button');
        function updateSelection() {
            const count = devices.filter(input => input.checked).length;
            all.checked = count === devices.length;
            all.indeterminate = count > 0 && !all.checked;
            deploy.querySelector('#selection').textContent = `총 ${devices.length}대 중 ${count}대 선택`;
            const clear = !count && devices.some(input => input.defaultChecked);
            submit.textContent = clear ? '배포 해제' : '화면 배포';
            submit.disabled = !count && !clear;
        }
        deploy.addEventListener('change', event => {
            if (event.target === all) devices.forEach(input => input.checked = all.checked);
            updateSelection();
        });
        window.addEventListener('pageshow', updateSelection);
    }

    const edit = root.querySelector('#edit');
    const fields = edit?.querySelector('form').elements;
    const help = {
        bus_station_arrival: '부가설명은 번호 뒤에 괄호로 표시하고 음성으로 안내합니다. 곧 도착하는 버스가 있으면 표시 5초 후부터 30초 간격으로 안내하며, 다른 화면으로 바뀌면 중단합니다.',
        bus_station_weather: '선택한 정류소 위치의 날씨와 대기질을 표시합니다.',
        everline: '역 코드 3개를 입력하세요. 예시 Y120, Y121, Y122',
        text: '줄을 바꾸려면 Enter를 누르세요.'
    };

    function setType(row = {}) {
        const command = fields.command.value;
        const [name, ...labels] = types[command];
        labels.forEach((label, i) => {
            const input = fields['value' + (i + 1)];
            const hidden = !label || (i === 0 && command === 'text');
            input.parentElement.hidden = input.disabled = hidden;
            input.previousElementSibling.textContent = `값${i + 1} (${label})`;
            input.required = !hidden && !(i === 1 && command === 'bus_station_arrival');
            const repeat = i === 2 && command !== 'everline';
            input.type = repeat ? 'number' : 'text';
            input.min = repeat ? '1' : '';
            input.value = row[input.name] || (repeat ? (command === 'bus_station_arrival' ? '3' : '1') : '');
        });
        fields.message.parentElement.hidden = fields.message.disabled = command !== 'text';
        fields.message.required = command === 'text';
        fields.message.value = command === 'text' ? (row.value1 || '').replace(/\\n/g, '\n') : '';
        fields.desc.placeholder = name;
        document.getElementById('type-help').textContent = help[command];
    }

    fields?.command.addEventListener('change', () => setType());
    root.addEventListener('click', event => {
        if (event.target.closest('form')) return;
        const target = event.target.closest('[data-item]');
        if (!target) return;
        const row = items.find(i => String(i.id) === target.dataset.item);
        document.getElementById('edit-title').textContent = row ? '화면 정보 수정' : '화면 추가';
        fields.item_id.value = row?.id || '';
        fields.command.value = row?.command || 'bus_station_arrival';
        fields.order_id.value = row?.order_id ?? ((items.at(-1)?.order_id || 0) + 1);
        fields.desc.value = row?.desc || '';
        fields.value4.value = row?.value4 || 5;
        fields.is_active.checked = !row || !!row.is_active;
        setType(row);
        edit.querySelector('[data-bs-target="#remove"]').hidden = !row;
        if (row) {
            root.querySelector('#remove [name=item_id]').value = row.id;
            document.getElementById('remove-name').textContent = row.desc;
        }
        bootstrap.Modal.getOrCreateInstance(edit).show();
    });

    root.addEventListener('show.bs.modal', event => {
        event.target.querySelector('.form-error').textContent = '';
    });

    root.addEventListener('submit', async event => {
        event.preventDefault();
        const form = event.target;
        const body = new FormData(form);
        if (body.has('message')) body.set('value1', body.get('message'));
        const button = event.submitter || form.querySelector('button:not([type=button])');
        const error = form.querySelector('.form-error');
        button.disabled = true;
        try {
            const response = await fetch(form.getAttribute('action') || location.pathname, {
                method: 'POST', headers: {'X-Requested-With': 'XMLHttpRequest'}, body
            });
            if (response.redirected) return location.assign(response.url);
            const result = await response.json();
            if (!response.ok) throw new Error(result.message);
            location.assign(result.location);
        } catch (failure) {
            const message = failure.message || '저장하지 못했습니다. 연결을 확인하고 다시 시도하세요.';
            if (error) error.textContent = message;
            else alert(message);
            button.disabled = false;
        }
    });
})();
