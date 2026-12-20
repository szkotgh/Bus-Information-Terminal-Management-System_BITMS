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

    root.querySelector('#textColors')?.addEventListener('click', event => {
        const button = event.target.closest('button[data-code]');
        if (!button) return;
        const input = fields.message;
        const start = input.selectionStart;
        input.setRangeText(button.dataset.code, start, start, 'end');
        input.focus();
    });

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
        const station = command === 'bus_station_arrival' || command === 'bus_station_weather';
        fields.value1.style.cursor = station ? 'pointer' : '';
        if (station) fields.value1.setAttribute('aria-haspopup', 'dialog');
        else fields.value1.removeAttribute('aria-haspopup');
    }

    function switchModal(from, to) {
        from.addEventListener('hidden.bs.modal', () => bootstrap.Modal.getOrCreateInstance(to).show(), {once: true});
        bootstrap.Modal.getOrCreateInstance(from).hide();
    }

    function setupStationSearch() {
        const modal = root.querySelector('#stationSearch');
        const form = modal.querySelector('form');
        const table = modal.querySelector('table');
        const rows = table.querySelector('tbody');
        const status = modal.querySelector('#stationStatus');
        const input = fields.value1;
        let search;

        function openSearch(event) {
            if (!input.hasAttribute('aria-haspopup')) return;
            event.preventDefault();
            switchModal(edit, modal);
        }
        input.addEventListener('click', openSearch);
        input.addEventListener('keydown', event => {
            if (event.key === 'Enter') openSearch(event);
        });
        modal.addEventListener('shown.bs.modal', () => form.elements.keyword.focus());
        modal.addEventListener('hidden.bs.modal', () => {
            search?.abort();
            form.reset();
            rows.replaceChildren();
            table.hidden = true;
            status.textContent = '';
            bootstrap.Modal.getOrCreateInstance(edit).show();
        });
        rows.addEventListener('click', event => {
            const row = event.target.closest('tr');
            if (!row) return;
            input.value = row.dataset.station;
            bootstrap.Modal.getInstance(modal).hide();
        });
        form.addEventListener('submit', async event => {
            event.preventDefault();
            const keyword = form.elements.keyword.value.trim();
            if (!keyword) return;
            search?.abort();
            search = new AbortController();
            const {signal} = search;
            rows.replaceChildren();
            table.hidden = true;
            status.textContent = '검색 중…';
            try {
                const url = new URL(form.action);
                url.searchParams.set('keyword', keyword);
                const response = await fetch(url, {signal});
                if (response.redirected) return location.assign(response.url);
                const result = await response.json();
                if (signal.aborted) return;
                if (!response.ok) throw new Error(result.message);
                for (const stop of result.data) {
                    if (!stop.stationId) continue;
                    const row = rows.insertRow();
                    row.style.cursor = 'pointer';
                    row.dataset.station = stop.stationId;
                    for (const key of ['stationName', 'regionName', 'mobileNo', 'stationId']) {
                        row.insertCell().textContent = stop[key] ?? '';
                    }
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'btn btn-sm btn-outline-primary text-nowrap';
                    button.textContent = '선택';
                    button.setAttribute('aria-label', `${stop.stationName} ${stop.stationId} 선택`);
                    row.insertCell().append(button);
                }
                table.hidden = !rows.children.length;
                status.textContent = table.hidden ? '검색 결과가 없습니다.' : '';
            } catch (error) {
                if (!signal.aborted) status.textContent = error.message || '정류소를 검색하지 못했습니다.';
            }
        });
    }

    if (edit) setupStationSearch();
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
        edit.querySelector('[data-action="copy_item"]').hidden = !row;
        if (row) {
            root.querySelector('#remove [name=item_id]').value = row.id;
            document.getElementById('remove-name').textContent = row.desc;
        }
        bootstrap.Modal.getOrCreateInstance(edit).show();
    });

    root.addEventListener('show.bs.modal', event => {
        const error = event.target.querySelector('.form-error');
        if (error) error.textContent = '';
    });

    root.addEventListener('submit', async event => {
        const form = event.target;
        if (form.method !== 'post') return;
        event.preventDefault();
        const body = new FormData(form);
        if (event.submitter?.dataset.action) body.set('action', event.submitter.dataset.action);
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
            if (result.prompt) {
                root.querySelector('#saveOnly').onclick = () => location.assign(result.location);
                switchModal(edit, root.querySelector('#publish'));
                return;
            }
            location.assign(result.location);
        } catch (failure) {
            const message = failure.message || '저장하지 못했습니다. 연결을 확인하고 다시 시도하세요.';
            if (error) error.textContent = message;
            else alert(message);
            button.disabled = false;
        }
    });
})();
