(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const log = $('#log');
  const input = $('#input');
  const dialog = $('#connections');
  const mic = $('#mic');
  let api = null;
  let live = null;
  let owner = '';
  let mode = 'idle';
  let configured = false;
  let speaking = false;
  let listening = false;
  let holding = false;
  let micQueue = Promise.resolve();
  let sending = false;
  let level = 0;
  let maxAgents = 3;
  let brainSignature = '';
  let toastTimer;

  function toast(message) {
    clearTimeout(toastTimer);
    $('#toast').textContent = message;
    $('#toast').hidden = false;
    toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 4500);
  }

  async function call(name, ...args) {
    if (!api) {
      toast('Open TOOTHLESS on your Mac to use this control.');
      return undefined;
    }
    try {
      return await api[name](...args);
    } catch (error) {
      toast('The app did not respond. Please try again.');
      console.error(`App bridge: ${name} failed`);
      return undefined;
    }
  }

  function setConversation(on) {
    document.body.classList.toggle('in-conversation', on);
  }

  function addMessage(kind, text, label) {
    setConversation(true);
    const message = document.createElement('article');
    message.className = `msg ${kind}`;
    if (label) {
      const who = document.createElement('div');
      who.className = 'message-label';
      who.textContent = label;
      message.append(who);
    }
    const content = document.createElement('div');
    content.className = 'message-text';
    content.textContent = text;
    message.append(content);
    log.append(message);
    log.scrollTop = log.scrollHeight;
    return message;
  }

  function finishStream() {
    if (live) live.classList.remove('live');
    live = null;
  }

  function activity(name, detail) {
    $('#feed .activity-empty')?.remove();
    const row = document.createElement('div');
    const stamp = document.createElement('span');
    stamp.className = 't';
    stamp.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const title = document.createElement('b');
    title.textContent = name;
    const body = document.createElement('i');
    body.textContent = detail ? ` · ${String(detail).slice(0, 180)}` : '';
    row.append(stamp, title, body);
    $('#feed').prepend(row);
    while ($('#feed').children.length > 60) $('#feed').lastChild.remove();
    $('#feedCount').textContent = $('#feed').children.length;
  }

  const statusLabels = {
    idle: 'Standing by', thinking: 'Thinking', working: 'Working on it',
    listening: 'Listening', speaking: 'Speaking', transcribing: 'Taking a moment',
    booting: 'Starting up', 'linking brain': 'Checking connection', error: 'Needs attention'
  };
  function setStatus(next) {
    mode = next || 'idle';
    const label = statusLabels[mode] || mode;
    $('#coreState').textContent = label;
    $('#ticker').textContent = mode === 'idle' ? 'Your space to think and do' : label;
    document.body.dataset.state = mode;
    const busy = ['thinking', 'working', 'speaking', 'transcribing'].includes(mode);
    $('#stopBtn').hidden = !busy;
    $('#send').hidden = busy;
    requestDraw();
  }

  function voiceState(on) {
    $('#voiceBtn').setAttribute('aria-pressed', String(on));
  }
  function muteState(muted) {
    $('#muteBtn').setAttribute('aria-pressed', String(muted));
    mic.classList.toggle('muted', muted);
    mic.title = muted ? 'Microphone muted. Unmute in Voice controls.' : 'Hold to talk, or hold Space';
  }
  function listeningMode(value) {
    document.querySelectorAll('[data-mode]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.mode === value));
    });
    $('#modeHelp').textContent = {
      push: 'On your terms. Hold to talk.',
      wake: 'Say “Toothless” to get my attention.',
      always: 'Listening continuously. Mute to pause.'
    }[value] || 'Hold to talk.';
  }
  function agents(active = 0, total = 0) {
    const dots = $('#agentDots');
    if (dots.children.length !== maxAgents) {
      dots.replaceChildren(...Array.from({ length: maxAgents }, () => document.createElement('i')));
    }
    [...dots.children].forEach((dot, i) => dot.classList.toggle('on', i < active));
    $('#agentSub').textContent = active ? `${active} active · ${total} tasks` : 'Ready when needed';
  }
  function brainState(event) {
    configured = event.mode !== 'offline';
    const names = { claude_cli: 'Claude', anthropic: 'Anthropic', gemini: 'Gemini', offline: 'Set up when ready' };
    $('#brainBig').textContent = names[event.mode] || event.mode;
    $('#brainSub').textContent = configured ? event.model : 'Choose an AI provider in Connections.';
    $('#brainMode').textContent = configured ? 'CONFIGURED' : 'NOT CONNECTED';
    $('#brainChip').textContent = configured ? 'Provider configured' : 'Local controls are available';
    $('#connectionDot').classList.toggle('configured', configured);
    $('#connectBtn').title = configured ? `Configured: ${names[event.mode] || event.mode}` : 'Set up your AI provider when ready';
    $('#connectionSummary').textContent = configured ? `Configured · ${event.model}` : 'Choose how Toothless thinks. You can set this up later.';
    const signature = `${event.mode}:${event.model}`;
    if (brainSignature !== signature) activity('Connection', names[event.mode] || event.mode);
    brainSignature = signature;
  }

  const events = {
    status: e => { if (e.text === 'idle') finishStream(); setStatus(e.text); },
    greeting: () => {},
    user: e => {
      finishStream();
      addMessage('user', e.text, e.source === 'voice' ? 'YOU · VOICE' : 'YOU');
    },
    token: e => {
      if (!live) {
        live = addMessage('ai', '', 'TOOTHLESS');
        live.classList.add('live');
      }
      const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
      live.querySelector('.message-text').append(document.createTextNode(e.text));
      if (follow) log.scrollTop = log.scrollHeight;
    },
    done: e => {
      if (live) {
        if (e.text) live.querySelector('.message-text').textContent = e.text;
        finishStream();
      } else if (e.text) addMessage('ai', e.text, 'TOOTHLESS');
      setStatus(speaking ? 'speaking' : 'idle');
    },
    assistant: e => {
      // Older installed processes may still emit their initial greeting as a reply.
      if (!log.children.length && /^(Toothless online\.|Fresh slate\.)/.test(e.text)) return;
      addMessage('ai', e.text, 'TOOTHLESS');
      setStatus(speaking ? 'speaking' : 'idle');
    },
    heard: e => { $('#ticker').textContent = `Heard: ${e.text.slice(0, 70)}`; },
    tool_start: e => {
      const friendly = e.tool.replaceAll('_', ' ');
      addMessage('tool', `Working · ${friendly}`);
      activity(friendly, JSON.stringify(e.args || {}));
      setStatus('working');
    },
    tool_end: e => activity(e.tool ? e.tool.replaceAll('_', ' ') : 'Completed', e.result),
    agents: e => agents(e.active, e.total),
    brain: brainState,
    stt: e => {
      $('#sttBig').textContent = e.ready ? 'Ready' : 'Unavailable';
      if (e.mode) listeningMode(e.mode);
      if (e.error) { activity('Voice unavailable', e.error); toast('Voice is unavailable. You can still type.'); }
    },
    mic: e => {
      if (e.error) { mic.classList.add('muted'); activity('Microphone', e.error); toast('Microphone unavailable. Check macOS microphone access.'); }
    },
    level: e => { level = Math.min(1, Math.max(0, Number(e.v) || 0)); requestDraw(); },
    listening: e => {
      listening = e.on;
      mic.classList.toggle('on', e.on);
      mic.setAttribute('aria-pressed', String(e.on));
      setStatus(e.on ? 'listening' : mode === 'listening' ? 'idle' : mode);
    },
    speaking: e => {
      speaking = e.on;
      if (e.on) setStatus('speaking');
      else if (mode === 'speaking') setStatus('idle');
    },
    error: e => {
      finishStream();
      addMessage('err', e.text);
      activity('Needs attention', e.text);
      setStatus('error');
    },
    clear: () => { log.replaceChildren(); finishStream(); setConversation(false); setStatus('idle'); },
    voice: e => voiceState(e.on)
  };
  window.TOOTHLESS = {
    on(event) { try { events[event.kind]?.(event); } catch (error) { console.error(error); } },
    batch(list) { list.forEach(event => window.TOOTHLESS.on(event)); }
  };

  function applyState(snapshot) {
    if (!snapshot) return;
    owner = snapshot.owner || owner;
    const hour = new Date().getHours();
    const part = hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening';
    $('#greeting').textContent = `Good ${part}${owner ? `, ${owner}` : ''}. What’s next?`;
    const system = snapshot.sys;
    if (system) {
      for (const [key, value] of [['cpu', system.cpu], ['ram', system.ram], ['disk', system.disk], ['bat', system.bat ?? 100]]) {
        $(`#${key}B`).style.width = `${Math.min(100, Math.max(0, value))}%`;
        $(`#${key}B`).classList.toggle('warn', key === 'disk' ? system.diskFree < 5 : key === 'bat' ? value < 20 : value > 85);
      }
      $('#cpuV').textContent = `${Math.round(system.cpu)}%`;
      $('#ramV').textContent = `${Math.round(system.ram)}%`;
      $('#diskV').textContent = `${system.diskFree} GB free`;
      $('#batV').textContent = system.bat == null ? 'AC power' : `${Math.round(system.bat)}%${system.plugged ? ' · charging' : ''}`;
    }
    if (snapshot.agents) {
      maxAgents = Math.max(1, Math.min(30, snapshot.agents.max));
      $('#agentsSpan').textContent = `UP TO ${maxAgents}`;
      agents(snapshot.agents.active, snapshot.agents.total);
    }
    $('#memCount').textContent = `${snapshot.memory ?? 0} FACTS`;
    if (snapshot.voice) voiceState(snapshot.voice.on);
    if (snapshot.stt) {
      muteState(snapshot.stt.muted);
      listeningMode(snapshot.stt.mode);
      $('#sttBig').textContent = snapshot.stt.ready ? snapshot.stt.mic ? 'Ready' : 'No microphone' : 'Starting';
    }
    if (snapshot.brain && snapshot.status !== 'linking brain') {
      const signature = `${snapshot.brain}:${snapshot.model}`;
      if (signature !== brainSignature) brainState({ mode: snapshot.brain, model: snapshot.model });
    }
    $('#bridgeStatus').textContent = 'Mac connected';
    $('#bridgeDot').classList.add('connected');
  }

  let polling = false;
  setInterval(async () => {
    if (!api || polling || document.hidden) return;
    polling = true;
    try { applyState(await api.state()); }
    catch { $('#bridgeStatus').textContent = 'Connection interrupted'; $('#bridgeDot').classList.remove('connected'); }
    finally { polling = false; }
  }, 2000);
  function clock() {
    $('#clock').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  clock(); setInterval(clock, 10000);

  function updateInput() {
    input.style.height = '35px';
    input.style.height = `${Math.min(120, Math.max(35, input.scrollHeight))}px`;
    $('#send').disabled = !input.value.trim() || sending;
  }
  async function send() {
    const text = input.value.trim();
    if (!text || sending) return;
    sending = true;
    updateInput();
    const accepted = await call('send', text);
    if (accepted && input.value.trim() === text) input.value = '';
    sending = false;
    updateInput();
    input.focus();
  }
  input.addEventListener('input', updateInput);
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); send(); }
  });
  $('#send').onclick = send;
  $('#stopBtn').onclick = () => call('stop');

  async function startMic() {
    if (holding) return;
    if (!api) { toast('Open the desktop app to use voice.'); return; }
    if ($('#muteBtn').getAttribute('aria-pressed') === 'true') { toast('Unmute your microphone in Voice controls first.'); return; }
    holding = true;
    micQueue = micQueue.then(() => call('ptt', true));
    const result = await micQueue;
    if (result === undefined) holding = false;
  }
  function releaseMic() {
    if (!holding) return;
    holding = false;
    micQueue = micQueue.then(() => call('ptt', false));
  }
  mic.addEventListener('pointerdown', event => { event.preventDefault(); mic.setPointerCapture(event.pointerId); startMic(); });
  window.addEventListener('pointerup', releaseMic);
  window.addEventListener('pointercancel', releaseMic);
  window.addEventListener('blur', releaseMic);
  document.addEventListener('visibilitychange', () => { if (document.hidden) releaseMic(); else requestDraw(); });
  mic.addEventListener('keydown', event => {
    if (['Space', 'Enter'].includes(event.code)) { event.preventDefault(); if (!event.repeat) startMic(); }
  });
  mic.addEventListener('keyup', event => { if (['Space', 'Enter'].includes(event.code)) { event.preventDefault(); releaseMic(); } });
  window.addEventListener('keydown', event => {
    if (dialog.open) return;
    const editing = ['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(document.activeElement.tagName);
    if (event.code === 'Space' && !editing && !event.repeat) { event.preventDefault(); startMic(); }
    if (event.key === 'Escape') {
      if (!$('#right').hidden) toggleDetails(false);
      else call('stop');
    }
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); input.focus(); }
  });
  window.addEventListener('keyup', event => { if (event.code === 'Space') releaseMic(); });
  $('#modeSeg').onclick = async event => {
    const button = event.target.closest('[data-mode]');
    if (!button) return;
    const next = await call('set_mode', button.dataset.mode);
    if (next) listeningMode(next);
  };
  $('#voiceBtn').onclick = async () => { const value = await call('toggle_voice'); if (typeof value === 'boolean') voiceState(value); };
  $('#muteBtn').onclick = async () => { const value = await call('toggle_mute'); if (typeof value === 'boolean') { releaseMic(); muteState(value); } };
  document.querySelectorAll('[data-q]').forEach(button => { button.onclick = () => call('quick', button.dataset.q); });
  document.querySelectorAll('[data-say]').forEach(button => { button.onclick = () => call('send', button.dataset.say); });
  document.querySelectorAll('[data-open]').forEach(button => { button.onclick = () => call('open_folder', button.dataset.open); });
  document.querySelectorAll('[data-env]').forEach(button => { button.onclick = () => call('open_env'); });
  document.querySelectorAll('[data-win]').forEach(button => {
    button.onclick = async () => {
      const value = await call('win', button.dataset.win);
      if (button.dataset.win === 'top' && typeof value === 'boolean') button.setAttribute('aria-pressed', String(value));
    };
  });
  $('#assistantNav').onclick = () => { toggleDetails(false); input.focus(); };
  function toggleDetails(open) {
    const visible = open ?? $('#right').hidden;
    $('#right').hidden = !visible;
    document.body.classList.toggle('show-details', visible);
    $('#detailsBtn').setAttribute('aria-expanded', String(visible));
    if (!visible && $('#right').contains(document.activeElement)) $('#detailsBtn').focus();
  }
  $('#detailsBtn').onclick = () => toggleDetails();
  $('#closeDetails').onclick = () => toggleDetails(false);

  $('#connectBtn').onclick = async () => {
    $('#connectionResult').textContent = '';
    $('#key').value = '';
    dialog.showModal();
    if (api) {
      const settings = await call('connection_settings');
      if (settings) {
        $('#provider').value = settings.provider;
        $('#model').value = settings.model;
        $('#key').disabled = !['anthropic', 'gemini'].includes(settings.provider);
        $('#savedKey').textContent = settings.has_key ? 'A key is saved. Leave blank to keep it.' : 'Your key stays on this Mac.';
      }
    }
  };
  $('#closeConnections').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { $('#key').value = ''; });
  $('#provider').onchange = () => {
    $('#key').value = '';
    $('#model').value = '';
    $('#key').disabled = !['anthropic', 'gemini'].includes($('#provider').value);
    $('#savedKey').textContent = 'Leave blank to keep the existing key for this provider.';
  };
  $('#connectionForm').onsubmit = async event => {
    event.preventDefault();
    if (!api) { $('#connectionResult').textContent = 'Open the desktop app to configure a connection.'; return; }
    const button = $('#saveConnection');
    button.disabled = true;
    button.textContent = 'Connecting…';
    $('#connectionResult').textContent = 'Checking your connection…';
    try {
      const result = await api.connect($('#provider').value, $('#key').value, $('#model').value);
      $('#key').value = '';
      $('#connectionResult').textContent = result.message;
      applyState(await api.state());
    } catch { $('#connectionResult').textContent = 'Connection failed. Please try again.'; }
    finally { button.disabled = false; button.textContent = 'Save & reconnect'; }
  };

  // A local, resolution-independent glass core. No network assets or WebGL needed.
  const canvas = $('#core');
  const ctx = canvas.getContext('2d');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  let width = 0, height = 0, frame = null, lastFrame = 0, amplitude = 0;
  function fit() {
    width = canvas.clientWidth; height = canvas.clientHeight;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    requestDraw();
  }
  function requestDraw() { if (frame === null && !document.hidden) frame = requestAnimationFrame(draw); }
  function draw(now) {
    frame = null;
    if (document.hidden) return;
    if (!reducedMotion.matches && now - lastFrame < 32) { requestDraw(); return; }
    lastFrame = now;
    const t = reducedMotion.matches ? 1.6 : now / 1000;
    const active = ['thinking', 'working', 'transcribing'].includes(mode);
    const target = listening ? level : speaking ? .25 + .2 * Math.sin(t * 5) : active ? .2 : .04;
    amplitude += (target - amplitude) * .15;
    const r = Math.max(4, Math.min(width * .24, height * .35));
    ctx.clearRect(0, 0, width, height);
    ctx.save();
    ctx.translate(width / 2, height / 2);
    const color = mode === 'error' ? '229,180,149' : listening ? '153,233,200' : active ? '163,200,240' : '179,223,219';
    const haze = ctx.createRadialGradient(0, 0, r * .3, 0, 0, r * 1.7);
    haze.addColorStop(0, `rgba(${color},.09)`); haze.addColorStop(1, `rgba(${color},0)`);
    ctx.fillStyle = haze; ctx.fillRect(-r * 2, -r * 2, r * 4, r * 4);
    const sphere = ctx.createRadialGradient(-r * .38, -r * .45, 0, 0, 0, r);
    sphere.addColorStop(0, '#d5fff314'); sphere.addColorStop(.6, '#4066640e'); sphere.addColorStop(.94, '#96dbce35'); sphere.addColorStop(1, '#d4fff156');
    ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fillStyle = sphere; ctx.fill();
    // Refracted ribbons bend around a dark center, with quiet asymmetry.
    for (let band = 0; band < 10; band++) {
      const phase = t * (active ? .5 : .15) + band * .31;
      const gradient = ctx.createLinearGradient(-r, -r, r, r);
      gradient.addColorStop(0, `rgba(${color},.03)`);
      gradient.addColorStop(.23, `rgba(${color},${.38 + band * .04})`);
      gradient.addColorStop(.5, `rgba(${color},.04)`);
      gradient.addColorStop(.8, `rgba(${color},.9)`);
      gradient.addColorStop(1, `rgba(${color},.04)`);
      ctx.beginPath();
      for (let step = 0; step <= 160; step++) {
        const a = step / 160 * Math.PI * 2;
        const ripple = 1 + (.06 + amplitude * .08) * Math.sin(a * 3 + phase);
        const x = Math.cos(a) * r * ripple * (.78 + band * .017);
        const y = Math.sin(a) * r * ripple * (.56 + band * .035);
        const tilt = -.55 + .15 * Math.sin(phase);
        const px = x * Math.cos(tilt) - y * Math.sin(tilt);
        const py = x * Math.sin(tilt) + y * Math.cos(tilt);
        if (!step) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.closePath(); ctx.strokeStyle = gradient; ctx.lineWidth = band % 3 === 0 ? 1.2 : .55;
      ctx.shadowColor = `rgba(${color},.3)`; ctx.shadowBlur = band === 5 ? 10 : 0; ctx.stroke();
    }
    ctx.shadowBlur = 0;
    ctx.beginPath(); ctx.ellipse(0, 0, r * 1.23, r * .25, -.25, 0, Math.PI * 2);
    ctx.strokeStyle = `rgba(${color},.1)`; ctx.lineWidth = .65; ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, r * 1.15, -2.1 + t * .06, -1.5 + t * .06);
    ctx.strokeStyle = `rgba(${color},.45)`; ctx.stroke();
    const shine = ctx.createRadialGradient(-r * .37, -r * .67, 0, -r * .37, -r * .67, r * .35);
    shine.addColorStop(0, `rgba(${color},.42)`); shine.addColorStop(1, `rgba(${color},0)`);
    ctx.fillStyle = shine; ctx.beginPath(); ctx.arc(-r * .37, -r * .67, r * .35, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
    if (!reducedMotion.matches) requestDraw();
  }
  new ResizeObserver(fit).observe(canvas);
  reducedMotion.addEventListener('change', requestDraw);
  fit();
  agents();
  listeningMode('push');
  $('#key').disabled = true;
  async function boot() {
    api = window.pywebview.api;
    try { applyState(await api.ready()); input.focus(); }
    catch { toast('Could not connect to the app. Reopen TOOTHLESS.'); }
  }
  if (window.pywebview?.api) boot();
  else {
    $('#bridgeStatus').textContent = 'Interface preview';
    $('#brainBig').textContent = 'Desktop preview';
    $('#brainSub').textContent = 'Open the app to use your assistant.';
    $('#brainChip').textContent = 'No provider connected in preview';
    $('#sttBig').textContent = 'Desktop only';
    window.addEventListener('pywebviewready', boot, { once: true });
  }
})();
