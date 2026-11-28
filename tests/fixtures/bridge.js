// Isolated UI exercise: no native tools, file writes, microphone, or providers.
// Served only by tests/preview_ui.py, never imported by the production app.
const fixture = {
  owner: 'Dev', status: 'idle', brain: 'offline', model: 'offline',
  agents: { active: 0, total: 0, min: 1, max: 3 },
  voice: { on: false, name: 'Moira', speaking: false },
  stt: { ready: true, mic: true, muted: false, mode: 'push' },
  sys: { cpu: 18, ram: 42, disk: 55, diskFree: 210, bat: 82, plugged: true }, memory: 4
};
const emit = (kind, data = {}) => window.TOOTHLESS.on({ kind, ...data });
window.pywebview = { api: {
  ready: async () => fixture,
  state: async () => fixture,
  send: async text => {
    emit('user', {text}); emit('status', {text: 'thinking'});
    setTimeout(() => emit('token', {text: 'Your workspace is ready. '}), 50);
    setTimeout(() => emit('done', {text: 'Your workspace is ready. This is a local interface test; no AI provider was called.'}), 350);
    return true;
  },
  quick: async action => {
    if (action === 'clear') emit('clear');
    else { emit('tool_start', {tool: action, args: {}}); emit('assistant', {text: 'Local control verified.'}); }
    return true;
  },
  ptt: async on => { emit('listening', {on}); return true; },
  stop: async () => { emit('status', {text: 'idle'}); return true; },
  toggle_voice: async () => { fixture.voice.on = !fixture.voice.on; return fixture.voice.on; },
  toggle_mute: async () => { fixture.stt.muted = !fixture.stt.muted; return fixture.stt.muted; },
  set_mode: async mode => { fixture.stt.mode = mode; return mode; },
  connection_settings: async () => ({provider: 'auto', model: '', has_key: false}),
  connect: async () => { throw new Error('Provider changes are disabled in UI tests'); },
  open_folder: async which => { emit('tool_end', {tool: 'open_folder', result: which}); return true; },
  open_env: async () => false,
  win: async action => action === 'top'
}};
