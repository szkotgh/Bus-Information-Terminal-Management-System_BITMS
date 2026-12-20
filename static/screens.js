(() => {
    const {types, items} = JSON.parse(document.getElementById('screen-data').textContent);
    const root = document.querySelector('.screens');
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
            input.previousElementSibling.textContent = label;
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
        const button = event.target.closest('button');
        if (!button) return;
        const data = button.dataset;
        if ('close' in data) return button.closest('dialog').close();
        let id = data.open;
        if (data.item) {
            const row = items.find(i => String(i.id) === data.item);
            document.getElementById('edit-title').textContent = row ? '화면 편집' : '화면 추가';
            fields.item_id.value = row?.id || '';
            fields.command.value = row?.command || 'bus_station_arrival';
            fields.order_id.value = row?.order_id ?? ((items.at(-1)?.order_id || 0) + 1);
            fields.desc.value = row?.desc || '';
            fields.value4.value = row?.value4 || 5;
            fields.is_active.checked = !row || !!row.is_active;
            setType(row);
            id = 'edit';
        }
        if (data.remove) {
            const row = items.find(i => String(i.id) === data.remove);
            root.querySelector('#remove [name=item_id]').value = row.id;
            document.getElementById('remove-name').textContent = row.desc;
            id = 'remove';
        }
        if (!id) return;
        const dialog = document.getElementById(id);
        dialog.querySelector('.form-error').textContent = '';
        dialog.showModal();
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
