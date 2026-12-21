// Only this tab's receiver is muted. No device playback command is sent.
const button = document.getElementById('preview-speaker');
const audio = document.getElementById('preview-audio');
let socket, iceServers, peer, timer;
let announcements = false;
let context, nextTime = 0;
const playing = new Set();
let number = 0;
let muted = false;

function paint() {
    const enabled = Boolean(peer || context);
    const label = enabled ? '재생 중' : '음소거';
    button.disabled = !iceServers;
    button.title = label;
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-pressed', String(enabled));
    button.firstElementChild.className = 'bi fs-4 bi-volume-' + (enabled ? 'up' : 'mute') + '-fill';
}

function clearAnnouncement() {
    for (const source of playing) source.stop();
    playing.clear();
    nextTime = 0;
}

function receiveAnnouncement(request, frame) {
    if (request !== number || !context) return;
    // Let the last scheduled samples finish after the device signals EOF.
    if (!frame) return;
    const raw = atob(frame.pcm);
    const buffer = context.createBuffer(1, raw.length / 2, frame.rate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < channel.length; ++i) {
        const sample = raw.charCodeAt(i * 2) | (raw.charCodeAt(i * 2 + 1) << 8);
        channel[i] = (sample << 16) / 2147483648;
    }
    const now = context.currentTime;
    if (nextTime > now + .45) clearAnnouncement();
    if (nextTime < now) nextTime = now + .08;
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    playing.add(source);
    source.onended = () => playing.delete(source);
    source.start(nextTime);
    nextTime += buffer.duration;
}

function stop() {
    clearTimeout(timer);
    audio.pause();
    audio.srcObject = null;
    if (peer || context) {
        const previous = peer;
        peer = null;
        previous?.close();
        clearAnnouncement();
        context?.close();
        context = null;
        if (socket?.connected) socket.emit('audio_stop', number);
    }
    paint();
}

async function start() {
    if (peer || context || !socket?.connected || !iceServers || muted) return;
    const current = ++number;
    try {
        if (announcements) {
            // Unlock the output during the gesture, even if the next bus is minutes away.
            const output = context = new AudioContext();
            if (output.state === 'suspended' && !navigator.userActivation?.hasBeenActive) return stop();
            paint();
            timer = setTimeout(stop, 8000);
            await output.resume();
            if (context !== output) return;
            socket.emit('audio_offer', {number: current, announcements: true}, accepted => {
                if (context !== output) {
                    if (accepted && socket?.connected) socket.emit('audio_stop', current);
                } else if (accepted) clearTimeout(timer);
                else stop();
            });
            return;
        }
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
    announcements = false;
    stop();
}

button.addEventListener('click', () => {
    muted = Boolean(peer || context);
    if (muted) stop();
    else start();
});

export const speaker = {
    attach(client) {
        socket = client;
        client.on('audio_ready', (servers, relay = false) => {
            iceServers = servers;
            announcements = relay;
            paint();
            start();
        });
        client.on('audio_answer', answer);
        client.on('announcement_frame', receiveAnnouncement);
        client.on('stream_online', online => { if (!online) offline(); });
        client.on('disconnect', offline);
    },
    detach() {
        offline();
        socket = null;
    }
};
