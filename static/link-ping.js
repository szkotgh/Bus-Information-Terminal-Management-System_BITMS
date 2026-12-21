// Each page watches one socket. A new selection must never inherit old timings.
let active;
const seen = {t2s: 0, s2c: 0};
let next = 0;

function tick() {
    const now = performance.now();
    for (const link of Object.keys(seen)) {
        if (!active?.connected || now - seen[link] > 10000) {
            document.getElementById(link).textContent = '—';
        }
    }
    if (active?.connected && !document.hidden && now >= next) {
        next = now + 5000;
        active.emit('measure_links');
    }
}

export function watchPing(socket, online = true) {
    if (!online) document.getElementById('t2s').textContent = '—';
    if (active === socket) return;
    active = null;
    tick();
    if (!socket) return;
    active = socket;
    next = 0;
    socket.on('latency_probe', ack => ack());
    socket.on('link_ping', ({link, ms}) => {
        if (active !== socket || !Object.hasOwn(seen, link)) return;
        seen[link] = performance.now();
        document.getElementById(link).textContent = ms.toFixed(1);
    });
    socket.once('disconnect', () => {
        if (active === socket) watchPing(null);
        socket.off('latency_probe');
        socket.off('link_ping');
    });
    tick();
}

setInterval(tick, 1000);
