const chart = document.getElementById('chart');
const guide = document.getElementById('guide');
const tooltip = document.getElementById('chart-tooltip');
const empty = document.getElementById('empty-chart');
const selected = document.getElementById('graph-metric');
let cursor = null;
let points = [];
let unit = '%';

function stamp(ts, duration) {
    const kst = new Date((ts + 9 * 3600) * 1000).toISOString();
    const date = kst.slice(5, 10).replace('-', '/');
    const time = kst.slice(11, 16);
    if (duration > 604800) return date;
    if (duration > 86400) return date + ' ' + time;
    if (duration >= 3600) return time;
    return (duration ? '' : date + ' ') + kst.slice(11, 19);
}

function positionGuide() {
    guide.setAttribute('visibility', 'hidden');
    tooltip.hidden = true;
    if (cursor === null || !points.length) return;
    const nearest = points.reduce((a, b) => Math.abs(b.x - cursor) < Math.abs(a.x - cursor) ? b : a);
    const {x, y, ts, value} = nearest;
    guide.setAttribute('visibility', 'visible');
    guide.setAttribute('transform', `translate(${x} 0)`);
    guide.querySelector('line').setAttribute('y2', chart.clientHeight - 30);
    guide.querySelector('circle').setAttribute('cy', y);
    tooltip.textContent = `${stamp(ts)}  ·  ${value.toFixed(1)}${unit}`;
    tooltip.hidden = false;
    tooltip.style.left = Math.max(0, Math.min(x - tooltip.offsetWidth / 2, chart.clientWidth - tooltip.offsetWidth)) + 'px';
    tooltip.style.top = Math.max(0, y - 48) + 'px';
}

chart.addEventListener('pointermove', event => {
    cursor = event.clientX - chart.getBoundingClientRect().left;
    positionGuide();
});
chart.addEventListener('keydown', event => {
    if (!points.length || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === 'ArrowLeft'
        ? points.findLast(p => cursor === null || p.x < cursor) || points[0]
        : points.find(p => cursor === null || p.x > cursor) || points.at(-1);
    cursor = next.x;
    positionGuide();
});
for (const event of ['pointerleave', 'blur']) {
    chart.addEventListener(event, () => {
        cursor = null;
        positionGuide();
    });
}

function drawGrid(now, duration, low, high, x, y) {
    const ticks = chart.clientWidth < 460 ? 2 : duration === 604800 ? 4 : 5;
    let grid = '';
    for (let i = 0; i <= 4; i++) {
        const value = low + (high - low) * i / 4;
        grid += `<line x1="48" y1="${y(value)}" x2="${x(now)}" y2="${y(value)}"/>
                 <text x="39" y="${y(value) + 4}" text-anchor="end">${value}${unit}</text>`;
    }
    for (let i = 0; i <= ticks; i++) {
        const ts = now - duration * (1 - i / ticks);
        const anchor = i === 0 ? 'start' : i === ticks ? 'end' : 'middle';
        const label = stamp(ts, chart.clientWidth < 460 && duration > 86400 ? 2592000 : duration);
        grid += `<text x="${x(ts)}" y="${chart.clientHeight - 5}" text-anchor="${anchor}">${label}</text>`;
    }
    document.getElementById('chart-grid').innerHTML = grid;
}

// Null readings and quiet periods break the path instead of falling to zero.
function segments(samples, key, maxGap) {
    const runs = [];
    let previous;
    for (const sample of samples) {
        if (Number.isFinite(sample[key])) {
            if (!previous || sample.ts - previous.ts > maxGap) runs.push([]);
            runs.at(-1).push({ts: sample.ts, value: sample[key]});
            previous = sample;
        } else {
            previous = null;
        }
    }
    return runs;
}

function path(run, x, y) {
    const coords = run.map(p => `${x(p.ts).toFixed(1)} ${y(p.value).toFixed(1)}`);
    return 'M' + coords.join('L') + (coords.length === 1 ? 'h0.1' : '');
}

function summary(values) {
    const format = value => values.length ? Number(value.toFixed(1)) + unit : '—';
    const avg = values.reduce((a, b) => a + b, 0) / (values.length || 1);
    document.getElementById('chart-summary').textContent =
        `min: ${format(Math.min(...values))} | avg: ${format(avg)} | max: ${format(Math.max(...values))}`;
}

export function renderChart(samples, now, duration, step, message) {
    const start = now - duration;
    const key = selected.value;
    unit = key === 'temperature' ? '°C' : '%';
    const maxGap = Math.max(10, 2 * step);
    chart.setAttribute('aria-label', selected.selectedOptions[0].textContent);
    const series = segments(samples, key, maxGap);
    const values = series.flat().map(p => p.value);
    summary(values);
    empty.hidden = Boolean(values.length);
    empty.textContent = message || '이 기간에 수집된 값이 없습니다.';
    chart.style.visibility = values.length ? 'visible' : 'hidden';
    points = [];
    if (!values.length) {
        positionGuide();
        return;
    }
    const bottom = chart.clientHeight - 30;
    const low = Math.floor(Math.min(0, ...values) / 20) * 20;
    const high = Math.ceil(Math.max(100, ...values) / 20) * 20;
    const x = t => 48 + (t - start) / duration * (chart.clientWidth - 57);
    const y = v => bottom - (v - low) / (high - low) * (bottom - 14);
    drawGrid(now, duration, low, high, x, y);
    let line = '', area = '';
    for (const run of series) {
        const d = path(run, x, y);
        line += d;
        area += `${d}L${x(run.at(-1).ts)} ${bottom}H${x(run[0].ts)}Z`;
        for (const p of run) points.push({...p, x: x(p.ts), y: y(p.value)});
    }
    document.getElementById('chart-line').setAttribute('d', line);
    document.getElementById('chart-area').setAttribute('d', area);
    const end = points.at(-1);
    document.getElementById('chart-end').setAttribute('cx', end.x);
    document.getElementById('chart-end').setAttribute('cy', end.y);
    positionGuide();
}
