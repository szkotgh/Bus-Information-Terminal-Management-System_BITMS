import {renderChart} from './terminal-chart.js';

const modal = document.getElementById('status-graph');
const metric = document.getElementById('graph-metric');
const ranges = modal.querySelectorAll('[data-window]');
const triggers = document.querySelectorAll('[data-graph]');
const historyError = document.getElementById('history-error');
const samples = new Map();
let socket, terminalId, timer;
let duration = 300;
let step = 1;
let requestId = 0;
let loading = false;
let offset = 0;
let bucketOffset = 0;

function bucketAt(ts) {
    return Math.floor((ts + bucketOffset) / step);
}

function insert(point) {
    const bucket = bucketAt(point.ts);
    if (!samples.has(bucket) || samples.get(bucket).ts <= point.ts) samples.set(bucket, point);
}

function refresh() {
    if (!timer) return;
    const now = Math.floor(Date.now() / 1000) + offset;
    const expired = bucketAt(now - duration);
    for (const key of samples.keys()) {
        if (key <= expired) samples.delete(key);
    }
    const ordered = [...samples.values()].sort((a, b) => a.ts - b.ts);
    renderChart(ordered, now, duration, step, loading ? '이력을 불러오는 중입니다.' : '');
}

function loadHistory() {
    const id = ++requestId;
    historyError.hidden = true;
    loading = true;
    refresh();
    socket.timeout(8000).emit('status_history', terminalId, duration, (error, result) => {
        if (id !== requestId) return;
        loading = false;
        if (error || !result) {
            historyError.hidden = false;
        } else {
            // Merge reports received while the query was in flight.
            const received = [...samples.values()];
            samples.clear();
            step = result.step;
            bucketOffset = result.offset;
            const newest = Math.max(result.now, ...received.map(point => point.ts));
            offset = newest - Math.floor(Date.now() / 1000);
            result.points.forEach(insert);
            received.forEach(insert);
        }
        refresh();
    });
}

function clearChart() {
    requestId++;
    samples.clear();
    loading = false;
    step = duration / 300;
    offset = bucketOffset = 0;
    historyError.hidden = true;
}

export const graph = {
    connect(current, id) {
        socket = current;
        terminalId = id;
        for (const button of triggers) button.disabled = false;
        if (timer) loadHistory();
    },
    reset() {
        for (const button of triggers) button.disabled = true;
        bootstrap.Modal.getInstance(modal)?.hide();
        clearChart();
    },
    receive(point) {
        if (!timer || !point) return;
        offset = point.ts - Math.floor(Date.now() / 1000);
        insert(point);
        refresh();
    }
};

for (const button of triggers) {
    button.addEventListener('click', () => {
        metric.value = button.dataset.graph;
        const terminal = document.getElementById('terminal-select').selectedOptions[0].textContent;
        document.getElementById('graph-title').textContent = '단말기 상태 그래프 · ' + terminal;
        bootstrap.Modal.getOrCreateInstance(modal).show(button);
    });
}
for (const button of ranges) {
    button.addEventListener('click', () => {
        duration = Number(button.dataset.window);
        for (const range of ranges) {
            range.classList.toggle('active', button === range);
            range.setAttribute('aria-pressed', String(button === range));
        }
        clearChart();
        loadHistory();
    });
}
modal.addEventListener('show.bs.modal', () => {
    timer = setInterval(refresh, 1000);
    loadHistory();
});
modal.addEventListener('hidden.bs.modal', () => {
    clearInterval(timer);
    timer = null;
    clearChart();
});
metric.addEventListener('change', refresh);
historyError.querySelector('button').addEventListener('click', loadHistory);
new ResizeObserver(refresh).observe(document.getElementById('chart'));
