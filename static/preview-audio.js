// Only this tab's receiver is muted. No device playback command is sent.
const button = document.getElementById('preview-speaker');
const audio = document.getElementById('preview-audio');
let socket, iceServers, peer, timer;
let number = 0;
let muted = false;

function paint() {
    const enabled = Boolean(peer);
    const label = enabled ? '재생 중' : '음소거';
    button.disabled = !iceServers;
    button.title = label;
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-pressed', String(enabled));
    button.firstElementChild.className = 'bi fs-4 bi-volume-' + (enabled ? 'up' : 'mute') + '-fill';
}

function stop() {
    clearTimeout(timer);
    audio.pause();
    audio.srcObject = null;
    if (peer) {
        const previous = peer;
        peer = null;
        previous.close();
        if (socket?.connected) socket.emit('audio_stop', number);
    }
    paint();
}

async function start() {
    if (peer || !socket?.connected || !iceServers || document.hidden || muted) return;
    const current = ++number;
    try {
        const pc = peer = new RTCPeerConnection({iceServers});
        pc.addTransceiver('audio', {direction: 'recvonly'});
        paint();
        timer = setTimeout(stop, 20000);
        pc.ontrack = ({track}) => {
            if (pc !== peer) return;
            audio.srcObject = new MediaStream([track]);
            audio.play().catch(() => {
                if (pc === peer) stop();
            });
        };
        pc.onconnectionstatechange = () => {
            if (pc !== peer) return;
            if (pc.connectionState === 'connected') clearTimeout(timer);
            if (pc.connectionState === 'failed') stop();
        };
        // Send a single SDP including ICE candidates, even on a static screen.
        let offered = false;
        const send = () => {
            if (offered || pc !== peer || !pc.localDescription) return;
            offered = true;
            socket.emit('audio_offer', {number: current, sdp: pc.localDescription.sdp}, accepted => {
                if (!accepted && pc === peer) stop();
                if (accepted && pc !== peer && socket?.connected) socket.emit('audio_stop', current);
            });
        };
        pc.onicecandidate = event => { if (!event.candidate) send(); };
        await pc.setLocalDescription(await pc.createOffer());
        if (pc.iceGatheringState === 'complete') send();
    } catch {
        if (number === current) stop();
    }
}

async function answer(data) {
    const pc = peer;
    if (!pc || data.number !== number) return;
    if (data.error) return stop();
    try {
        await pc.setRemoteDescription({type: 'answer', sdp: data.sdp});
    } catch {
        if (pc === peer) stop();
    }
}

function offline() {
    iceServers = null;
    stop();
}

button.addEventListener('click', () => {
    muted = Boolean(peer);
    if (muted) stop();
    else start();
});

export const speaker = {
    attach(client) {
        socket = client;
        client.on('audio_ready', servers => {
            iceServers = servers;
            paint();
            start();
        });
        client.on('audio_answer', answer);
        client.on('stream_online', online => { if (!online) offline(); });
        client.on('disconnect', offline);
    },
    detach() {
        offline();
        socket = null;
    }
};
