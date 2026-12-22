import { App } from '@modelcontextprotocol/ext-apps';

type Size = { width: number; height: number };
type Point = { x: number; y: number };
type Frame = Size & { seq: number; data: string; mimeType: string };
type Gesture = {
  id: number;
  kind: 'tap' | 'drag';
  at: number;
  point?: Point;
  from?: Point;
  to?: Point;
  duration_ms?: number;
  viewport?: Size;
};
type Preview = {
  server_time: number;
  stream_id?: string;
  live_url?: string;
  frame: Frame | null;
  frame_available?: boolean;
  frame_age_ms?: number | null;
  service_ready?: boolean;
  viewport: Size | null;
  busy: boolean;
  input_busy?: boolean;
  paused: boolean;
  pause_reason?: 'device_locked' | 'authentication' | 'unknown' | null;
  events: Gesture[];
  device?: { model?: string } | null;
};
type LiveState = 'connecting' | 'live' | 'paused' | 'offline';
type DeviceAppearance = 'plain' | 'rounded' | 'dynamic-island';
type EmptyState = 'connecting' | 'offline' | 'locked' | 'authentication' | 'paused' | 'unavailable';
type ToolName = 'refresh' | 'home' | 'screenshot';
type CursorEffect = { node: HTMLElement; animation?: Animation; timer?: ReturnType<typeof setTimeout> };

const root = document.getElementById('app')!;
const device = document.getElementById('device')!;
const screen = document.getElementById('screen')!;
const image = document.getElementById('image')! as HTMLImageElement;
const canvas = document.getElementById('canvas') as HTMLCanvasElement | null;
const ctx = canvas?.getContext?.('2d', { alpha: false }) ?? null;
const emptyState = document.getElementById('empty-state')!;
const emptyText = document.getElementById('empty-state-text')!;
const cursor = document.getElementById('cursor')!;
const stage = document.getElementById('stage')!;
const model = document.getElementById('model')!;
const liveText = document.getElementById('live-text')!;
const toast = document.getElementById('toast')!;
const tools: Record<ToolName, HTMLButtonElement> = {
  refresh: document.getElementById('tool-refresh') as HTMLButtonElement,
  home: document.getElementById('tool-home') as HTMLButtonElement,
  screenshot: document.getElementById('tool-screenshot') as HTMLButtonElement,
};
const app = new App(
  { name: 'iPhone Use Screen', version: '0.3.16' },
  { availableDisplayModes: ['fullscreen'] },
  { autoResize: false },
);
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let ready = false;
let disposed = false;
let inFlight = false;
let frameSeq = 0;
let frameGeneration = 0;
let streamId: string | undefined;
let eventId = 0;
let dimensions: Size | undefined;
let viewport: Size | undefined;
let deviceAppearance: DeviceAppearance = 'plain';
let timer: ReturnType<typeof setTimeout> | undefined;
let failures = 0;
let serviceUnavailable = false;
const cursorEffects = new Set<CursorEffect>();
let requestedFullscreen = false;
let lastInlineHeight = 0;
let connecting: Promise<void> | undefined;
let suspended = false;
let lastGoodFrame: { source: string; size: Size } | undefined;
let acting = false;
let toastTimer: ReturnType<typeof setTimeout> | undefined;
let liveUrl: string | undefined;
let liveWs: WebSocket | undefined;
let liveConnected = false;
let liveEverOpened = false;
let liveBlocked = false;
let wsReconnectTimer: ReturnType<typeof setTimeout> | undefined;
let wsCmdId = 0;
const wsPending = new Map<number, { resolve: (v: Record<string, unknown>) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> }>();
let wsActing = false;
let queuedWsGesture: Record<string, unknown> | undefined;
let decoding = false;
let pendingBinary: { bytes: ArrayBuffer; width: number; height: number; seq: number; generation: number } | undefined;
let activeObjectUrl: string | undefined;
const textDecoder = typeof TextDecoder === 'function' ? new TextDecoder() : undefined;
const FRAME_INTERVAL = 250;
const FAST_POLL_INTERVAL = 50;
const REQUEST_TIMEOUT = 3000;
// A screenshot or Home may queue behind the phone operation already running.
const ACTION_TIMEOUT = 12000;
const LIVE_TEXT: Record<LiveState, string> = { connecting: '连接中', live: 'Live', paused: '已暂停', offline: '未连接' };
const EMPTY_TEXT: Record<EmptyState, string> = {
  connecting: '正在连接', offline: '未连接', locked: '请在手机上接管操作',
  authentication: '请在手机上接管操作', paused: '请在手机上接管操作', unavailable: '画面暂不可用',
};
const DONE: Record<ToolName, string> = { refresh: '已刷新连接', home: '已回到主屏幕', screenshot: '截图已复制到剪贴板' };
const FAILED: Record<string, string> = {
  device_busy: '手机正在执行操作，请稍后再试',
  preview_paused: '认证接管期间已暂停',
  clipboard_unavailable: '截图未能写入剪贴板',
  pua_unreachable: '未连接到手机',
  phone_locked: '请先解锁手机',
  stale_viewport: '屏幕方向已变化，请等待新画面',
};

// Use confirmed model names from USB discovery, never a generation threshold:
// standard iPhone 14, the e models and every SE have different screen designs.
// https://support.apple.com/en-us/108044
const ISLAND_MODELS = new Set([
  'iphone 14 pro', 'iphone 14 pro max',
  'iphone 15', 'iphone 15 plus', 'iphone 15 pro', 'iphone 15 pro max',
  'iphone 16', 'iphone 16 plus', 'iphone 16 pro', 'iphone 16 pro max',
  'iphone 17', 'iphone 17 pro', 'iphone 17 pro max', 'iphone air',
  'iphone 18 pro', 'iphone 18 pro max',
]);
const ROUNDED_MODELS = new Set([
  'iphone x', 'iphone xr', 'iphone xs', 'iphone xs max',
  'iphone 11', 'iphone 11 pro', 'iphone 11 pro max',
  'iphone 12', 'iphone 12 mini', 'iphone 12 pro', 'iphone 12 pro max',
  'iphone 13', 'iphone 13 mini', 'iphone 13 pro', 'iphone 13 pro max',
  'iphone 14', 'iphone 14 plus', 'iphone 16e', 'iphone 17e',
]);

function appearanceForModel(value: string): DeviceAppearance {
  const name = value.trim().replace(/\s+/g, ' ').toLowerCase();
  if (ISLAND_MODELS.has(name)) return 'dynamic-island';
  if (ROUNDED_MODELS.has(name)) return 'rounded';
  // Older phones, SE, other devices and unknown models get an unclipped screen.
  return 'plain';
}

const validSize = (value: unknown): value is Size => {
  const size = value as Size | undefined;
  return !!size && Number.isFinite(size.width) && Number.isFinite(size.height)
    && size.width > 0 && size.height > 0;
};
const validPoint = (value: unknown): value is Point => {
  const point = value as Point | undefined;
  return !!point && Number.isFinite(point.x) && Number.isFinite(point.y);
};

function syncTools() {
  const paused = root.dataset.live === 'paused';
  tools.refresh.disabled = acting;
  // While the user authenticates on the phone nothing is captured or sent from here.
  tools.home.disabled = tools.screenshot.disabled = acting || paused;
}

const hasVisualFrame = () => !!image.src || (!!canvas && !canvas.hidden);

function showEmpty(state: EmptyState) {
  emptyState.dataset.state = state;
  emptyText.textContent = EMPTY_TEXT[state];
}

function setLive(state: LiveState) {
  if (!hasVisualFrame()) showEmpty(state === 'paused' ? 'paused' : state === 'offline' ? 'offline' : 'connecting');
  if (state !== 'paused' && hasVisualFrame()) emptyState.hidden = true;
  if (root.dataset.live === state) return;
  root.dataset.live = state;
  liveText.textContent = LIVE_TEXT[state];
  liveText.title = '';
  syncTools();
}

function notify(text: string, failed = false) {
  toast.textContent = text;
  toast.dataset.tone = failed ? 'error' : 'ok';
  toast.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastTimer = undefined; toast.hidden = true; }, 1800);
}

function applyTheme(theme: unknown) {
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
}

function syncInlineSize(context?: ReturnType<App['getHostContext']>) {
  if (context?.displayMode !== 'inline' || context?.availableDisplayModes?.includes('fullscreen')) return;
  const dims = context?.containerDimensions;
  const maxHeight = dims && 'maxHeight' in dims ? dims.maxHeight : undefined;
  if (typeof maxHeight !== 'number' || !Number.isFinite(maxHeight) || maxHeight <= 0) return;
  const height = Math.min(Math.round(maxHeight), 640);
  if (height === lastInlineHeight) return;
  lastInlineHeight = height;
  // Inline-only surfaces start compact until the view reports a usable height;
  // side-pane and global views fill their container and ignore reported sizes.
  void app.sendSizeChanged?.({ height })?.catch(() => {});
}

function finishCursor(effect: CursorEffect) {
  if (!cursorEffects.delete(effect)) return;
  effect.animation?.cancel();
  if (effect.timer) clearTimeout(effect.timer);
  effect.node.hidden = true;
  if (effect.node !== cursor) effect.node.remove();
}

function hideCursor() {
  for (const effect of cursorEffects) finishCursor(effect);
}

function clearFrame(resetOperating = true) {
  const hadDimensions = !!dimensions;
  frameGeneration++;
  pendingBinary = undefined;
  hideCursor();
  if (activeObjectUrl && typeof URL === 'function' && typeof URL.revokeObjectURL === 'function') {
    URL.revokeObjectURL(activeObjectUrl);
    activeObjectUrl = undefined;
  }
  image.removeAttribute('src');
  image.hidden = true;
  if (canvas) canvas.hidden = true;
  emptyState.hidden = false;
  device.hidden = screen.hidden = disposed;
  dimensions = undefined;
  lastGoodFrame = undefined;
  frameSeq = 0;
  root.dataset.frameSeq = '0';
  root.dataset.busy = 'false';
  if (resetOperating) root.dataset.operating = 'false';
  if (!disposed && hadDimensions) fitFrame();
}

function retainFrame() {
  hideCursor();
  root.dataset.busy = 'false';
}

const visible = () => !disposed && !suspended && !document.hidden;

// Bake each soft ring phase once per layout. Top/bottom centers retain a little light,
// then join more strongly as the existing color and dot phases crossfade.
function glowMask(width: number, height: number, radius: number, band: number, bridge: number) {
  const round = (value: number) => Math.round(value * 100) / 100;
  const bloom = Math.min(width, height) * .27;
  const corners = [[0, 0], [width, 0], [0, height], [width, height]]
    .map(([x, y]) => `<circle cx='${round(x)}' cy='${round(y)}' r='${round(bloom)}'/>`).join('');
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${round(width)}' height='${round(height)}'>`
    + `<defs><linearGradient id='x'><stop stop-color='#fff'/><stop offset='.16' stop-color='#fff' stop-opacity='.85'/><stop offset='.36' stop-color='#fff' stop-opacity='${bridge}'/><stop offset='.64' stop-color='#fff' stop-opacity='${bridge}'/><stop offset='.84' stop-color='#fff' stop-opacity='.85'/><stop offset='1' stop-color='#fff'/></linearGradient>`
    + `<linearGradient id='y' x2='0' y2='1'><stop stop-color='#fff'/><stop offset='.1' stop-color='#fff' stop-opacity='.85'/><stop offset='.28' stop-color='#fff' stop-opacity='0'/><stop offset='.72' stop-color='#fff' stop-opacity='0'/><stop offset='.9' stop-color='#fff' stop-opacity='.85'/><stop offset='1' stop-color='#fff'/></linearGradient>`
    + `<mask id='ends'><rect width='100%' height='100%' fill='url(#y)'/></mask><mask id='corners'><rect width='100%' height='100%' fill='url(#x)' mask='url(#ends)'/></mask></defs>`
    + `<filter id='f' x='-30%' y='-30%' width='160%' height='160%'><feGaussianBlur stdDeviation='${round(band * .3)}'/></filter>`
    + `<filter id='g' x='-60%' y='-60%' width='220%' height='220%'><feGaussianBlur stdDeviation='${round(bloom * .42)}'/></filter>`
    + `<g mask='url(#corners)'><g fill='#fff' fill-opacity='.46' filter='url(#g)'>${corners}</g>`
    + `<rect width='${round(width)}' height='${round(height)}' rx='${round(radius)}' fill='none' stroke='#fff' stroke-width='${round(band * .9)}' filter='url(#f)'/>`
    + `<rect x='.75' y='.75' width='${round(width - 1.5)}' height='${round(height - 1.5)}' rx='${round(Math.max(0, radius - .75))}' fill='none' stroke='#fff' stroke-opacity='.9' stroke-width='1.5'/></g></svg>`;
  return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
}

// Three seamless, static wave phases crossfade independently of the colour fields. Dot sizes
// vary across each tile without per-frame SVG generation or gradient repainting.
function glowDots(step: number, phase: number) {
  const count = 16;
  const round = (value: number) => Math.round(value * 100) / 100;
  const size = round(count * step);
  const dots: string[] = [];
  for (let row = 0; row < count; row++) {
    for (let col = 0; col < count; col++) {
      const diagonal = (col + row) / count * Math.PI * 2;
      const bend = Math.sin((col - row) / count * Math.PI * 2) * .8;
      const wave = (1 + Math.sin(diagonal + bend + phase)) / 2;
      dots.push(`<circle cx='${round((col + .5) * step)}' cy='${round((row + .5) * step)}' r='${round(step * (.04 + .23 * wave))}' fill-opacity='${round(.25 + .65 * wave)}'/>`);
    }
  }
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${size}' height='${size}' viewBox='0 0 ${size} ${size}'><g fill='#fff'>${dots.join('')}</g></svg>`;
  return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
}

function fitFrame() {
  const size = dimensions ?? viewport ?? { width: 440, height: 956 };
  // The stage is what remains between the status pill and the toolbar.
  const width = stage.clientWidth;
  const height = stage.clientHeight;
  if (width <= 0 || height <= 0) return;
  const shortSide = Math.min(size.width, size.height);
  const bezel = shortSide * .024;
  const inset = deviceAppearance === 'plain' ? 0 : bezel;
  const outerWidth = size.width + 2 * inset;
  const outerHeight = size.height + 2 * inset;
  const scale = .96 * Math.min(width / outerWidth, height / outerHeight);
  device.style.width = `${outerWidth * scale}px`;
  device.style.height = `${outerHeight * scale}px`;
  device.style.setProperty('--bezel', `${inset * scale}px`);
  const radius = deviceAppearance === 'plain' ? 0 : shortSide * .12 * scale;
  device.style.setProperty('--screen-radius', `${radius}px`);
  const band = bezel * scale * 3.8;
  for (const [phase, bridge] of [.12, .32, .62].entries()) {
    device.style.setProperty(phase === 0 ? '--glow-mask' : `--glow-mask-${phase}`,
      glowMask(size.width * scale, size.height * scale, radius, band, bridge));
  }
  const dotStep = Math.max(5, bezel * scale * .95);
  for (let phase = 0; phase < 3; phase++) {
    device.style.setProperty(`--glow-dots-${phase}`, glowDots(dotStep, phase * Math.PI * 2 / 3));
  }
  device.dataset.orientation = size.width > size.height ? 'landscape' : 'portrait';
}

function pointStyle(point: Point, size: Size) {
  return {
    left: `${Math.max(0, Math.min(1, point.x / size.width)) * 100}%`,
    top: `${Math.max(0, Math.min(1, point.y / size.height)) * 100}%`,
  };
}

function showGesture(gesture: Gesture) {
  if (screen.hidden || (image.hidden && (!canvas || canvas.hidden))) return;
  const size = validSize(gesture.viewport) ? gesture.viewport : viewport;
  if (!size) return;
  if (dimensions && Math.abs((size.width / size.height) / (dimensions.width / dimensions.height) - 1) > .08) return;
  const point = gesture.kind === 'tap' ? gesture.point : gesture.from;
  if (!validPoint(point)) return;
  if (gesture.kind === 'drag' && !validPoint(gesture.to)) return;
  // Keep each indication readable even when several real actions arrive together.
  // Overlapping effects have independent lifetimes, so a new tap cannot erase one.
  const marker = cursor.hidden ? cursor : cursor.cloneNode(false) as HTMLElement;
  if (marker !== cursor) {
    marker.removeAttribute('id');
    screen.appendChild(marker);
  }
  Object.assign(marker.style, pointStyle(point, size));
  marker.hidden = false;
  const effect: CursorEffect = { node: marker };
  cursorEffects.add(effect);
  const movement = Math.max(600, Math.min(1000, gesture.duration_ms || 650));
  const duration = gesture.kind === 'drag' ? movement + 1000 : 1600;
  if (reducedMotion.matches) {
    if (gesture.kind === 'drag') Object.assign(marker.style, pointStyle(gesture.to!, size));
    effect.timer = setTimeout(() => finishCursor(effect), duration);
    return;
  }
  const delta = gesture.kind === 'drag'
    ? `translate(${(gesture.to!.x - point.x) / size.width * screen.clientWidth}px, ${(gesture.to!.y - point.y) / size.height * screen.clientHeight}px)`
    : '';
  const frames: Keyframe[] = gesture.kind === 'drag'
    ? [
      { transform: 'translate(0, 0) scale(.96)', opacity: 0 },
      { transform: 'translate(0, 0) scale(1)', opacity: 1, offset: 80 / duration },
      { transform: 'translate(0, 0) scale(.92)', opacity: 1, offset: 200 / duration, easing: 'cubic-bezier(.3,0,.2,1)' },
      { transform: `${delta} scale(.92)`, opacity: 1, offset: (movement + 200) / duration },
      { transform: `${delta} scale(1.06)`, opacity: 1, offset: (movement + 380) / duration },
      { transform: `${delta} scale(1)`, opacity: 1, offset: (duration - 350) / duration },
      { transform: `${delta} scale(1)`, opacity: 1, offset: (duration - 200) / duration },
      { transform: `${delta} scale(.98)`, opacity: 0 },
    ]
    : [
      { transform: 'scale(.96)', opacity: 0 },
      { transform: 'scale(1)', opacity: 1, offset: .06 },
      { transform: 'scale(.9)', opacity: 1, offset: .16 },
      { transform: 'scale(1.06)', opacity: 1, offset: .28 },
      { transform: 'scale(1)', opacity: 1, offset: .4 },
      { transform: 'scale(1)', opacity: 1, offset: .875 },
      { transform: 'scale(.98)', opacity: 0 },
    ];
  effect.animation = marker.animate(frames, { duration, easing: 'linear' });
  effect.animation.onfinish = () => finishCursor(effect);
}

function consume(value: unknown) {
  if (disposed || !value || typeof value !== 'object') return;
  const preview = value as Partial<Preview>;
  if (typeof preview.live_url === 'string' && preview.live_url.startsWith('ws://127.0.0.1:')) {
    if (preview.live_url !== liveUrl) {
      liveUrl = preview.live_url;
      liveBlocked = false;
    }
    if (visible() && !liveWs && !liveBlocked) connectLive(liveUrl);
  }
  let nextAppearance = deviceAppearance;
  if (typeof preview.service_ready === 'boolean') serviceUnavailable = !preview.service_ready;
  if (typeof preview.stream_id === 'string' && preview.stream_id !== streamId) {
    streamId = preview.stream_id;
    // A replacement stream may belong to another phone; wait for its model.
    nextAppearance = 'plain';
    model.textContent = 'iPhone';
    // Sequence numbers restart with the server, but keep the last pixels until
    // its replacement is ready.
    frameSeq = 0;
    eventId = 0;
    root.dataset.operating = 'false';
    retainFrame();
  }
  if (typeof preview.device?.model === 'string' && preview.device.model.trim()) {
    model.textContent = preview.device.model;
    nextAppearance = appearanceForModel(preview.device.model);
  }
  if (nextAppearance !== deviceAppearance) {
    deviceAppearance = nextAppearance;
    device.dataset.appearance = deviceAppearance;
    fitFrame();
  }
  if (validSize(preview.viewport) && (viewport?.width !== preview.viewport.width || viewport?.height !== preview.viewport.height)) {
    viewport = preview.viewport;
    if (!dimensions) fitFrame();
  }
  if (preview.paused === true) {
    // Freeze the already displayed page underneath the handoff overlay. Invalidate
    // older requests and input freshness; resume must fetch a frame again.
    frameGeneration++;
    pendingBinary = undefined;
    queuedWsGesture = undefined;
    cancelPointer();
    retainFrame();
    decodedAt = freshUntil = -Infinity;
    frameSeq = 0;
    root.dataset.frameSeq = '0';
    root.dataset.operating = 'false';
    emptyState.hidden = false;
    setLive('paused');
    liveText.textContent = preview.pause_reason === 'device_locked' ? '等待解锁' : LIVE_TEXT.paused;
    liveText.title = preview.pause_reason === 'device_locked'
      ? '解锁 iPhone 后继续任务，或点击刷新恢复预览'
      : '预览已暂停；完成手机认证后继续任务或点击刷新恢复画面';
    showEmpty(preview.pause_reason === 'device_locked' ? 'locked'
      : preview.pause_reason === 'authentication' ? 'authentication' : 'paused');
    return;
  }
  const resuming = preview.paused === false && root.dataset.live === 'paused';
  if (resuming) setLive('connecting');
  if (preview.frame_available === false) {
    retainFrame();
    // The stream has no frame while USB capture starts; that is still connecting.
    setLive(resuming && !serviceUnavailable ? 'connecting' : hasVisualFrame() || serviceUnavailable ? 'offline' : 'connecting');
  } else if (preview.frame_available === true || preview.frame) {
    setLive('live');
  }
  freshUntil = typeof preview.frame_age_ms === 'number' && preview.frame_age_ms >= 0
    ? performance.now() + Math.max(0, 2000 - preview.frame_age_ms) : -Infinity;
  const frame = preview.frame;
  if (frame && validSize(frame) && Number.isInteger(frame.seq) && frame.seq > frameSeq
      && typeof frame.data === 'string' && frame.data.length > 0
      && ['image/jpeg', 'image/png', 'image/webp'].includes(frame.mimeType)) {
    frameSeq = frame.seq;
    serviceUnavailable = false;
    root.dataset.frameSeq = String(frame.seq);
    if (!dimensions || dimensions.width !== frame.width || dimensions.height !== frame.height) {
      dimensions = { width: frame.width, height: frame.height };
      fitFrame();
    }
    decodedAt = -Infinity;
    failedFrame = false;
    const source = `data:${frame.mimeType};base64,${frame.data}`;
    const generation = frameGeneration;
    image.onload = () => {
      if (disposed || generation !== frameGeneration || frame.seq !== frameSeq || image.src !== source || failedFrame) return;
      decodedAt = performance.now();
      lastGoodFrame = { source, size: { width: frame.width, height: frame.height } };
    };
    image.src = source;
    image.hidden = false;
    if (canvas) canvas.hidden = true;
    emptyState.hidden = true;
    device.hidden = false;
    screen.hidden = false;
  }
  if (typeof preview.busy === 'boolean') root.dataset.busy = String(preview.busy);
  root.dataset.inputBusy = String(preview.input_busy ?? preview.busy);
  // Keep the edge light on between tools and while the model plans its next action.
  if (preview.busy === true) root.dataset.operating = 'true';
  if (Array.isArray(preview.events)) {
    for (const gesture of preview.events) {
      if (!Number.isInteger(gesture.id) || gesture.id <= eventId) continue;
      eventId = gesture.id;
      const age = (preview.server_time || Date.now()) - gesture.at;
      if (Number.isFinite(age) && age >= -1000 && age <= 2500
          && (gesture.kind === 'tap' || gesture.kind === 'drag')) {
        root.dataset.operating = 'true';
        showGesture(gesture);
      }
    }
  }
}

function rejectWsPending(message: string) {
  for (const [id, entry] of wsPending) {
    clearTimeout(entry.timer);
    entry.reject(new Error(message));
    wsPending.delete(id);
  }
}

function sendLiveCommand(payload: Record<string, unknown>, timeoutMs = ACTION_TIMEOUT): Promise<Record<string, unknown>> {
  if (!liveWs || !liveConnected) return Promise.reject(new Error('live disconnected'));
  const id = ++wsCmdId;
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => {
      wsPending.delete(id);
      reject(new Error('live command timeout'));
    }, timeoutMs);
    wsPending.set(id, { resolve, reject, timer: t });
    try {
      liveWs!.send(JSON.stringify({ ...payload, id }));
    } catch (err) {
      clearTimeout(t);
      wsPending.delete(id);
      reject(err instanceof Error ? err : new Error('live send failed'));
    }
  });
}

async function drainBinaryFrames() {
  if (decoding) return;
  decoding = true;
  try {
    while (pendingBinary && !disposed && root.dataset.live !== 'paused') {
      const current = pendingBinary;
      pendingBinary = undefined;
      if (current.generation !== frameGeneration) continue;
      const blob = new Blob([current.bytes], { type: 'image/jpeg' });
      if (canvas && ctx && typeof createImageBitmap === 'function') {
        const bitmap = await createImageBitmap(blob);
        try {
          if (disposed || current.generation !== frameGeneration || root.dataset.live === 'paused') continue;
          const w = bitmap.width || current.width;
          const h = bitmap.height || current.height;
          if (canvas.width !== w || canvas.height !== h) {
            canvas.width = w;
            canvas.height = h;
          }
          if (!dimensions || dimensions.width !== w || dimensions.height !== h) {
            dimensions = { width: w, height: h };
            fitFrame();
          }
          ctx.drawImage(bitmap, 0, 0);
          canvas.hidden = false;
          image.hidden = true;
          emptyState.hidden = true;
          device.hidden = false;
          screen.hidden = false;
          decodedAt = performance.now();
          failedFrame = false;
        } finally {
          bitmap.close();
        }
      } else if (typeof URL === 'function' && typeof URL.createObjectURL === 'function') {
        const nextUrl = URL.createObjectURL(blob);
        const prevUrl = activeObjectUrl;
        activeObjectUrl = nextUrl;
        if (!dimensions || dimensions.width !== current.width || dimensions.height !== current.height) {
          dimensions = { width: current.width, height: current.height };
          fitFrame();
        }
        const gen = current.generation;
        image.onload = () => {
          if (prevUrl) URL.revokeObjectURL(prevUrl);
          if (disposed || gen !== frameGeneration) return;
          decodedAt = performance.now();
          failedFrame = false;
        };
        image.src = nextUrl;
        image.hidden = false;
        if (canvas) canvas.hidden = true;
        emptyState.hidden = true;
        device.hidden = false;
        screen.hidden = false;
      }
    }
  } catch {
    failedFrame = true;
  } finally {
    decoding = false;
    if (pendingBinary && !disposed && root.dataset.live !== 'paused') {
      void drainBinaryFrames();
    }
  }
}

function handleBinaryPacket(buffer: ArrayBuffer) {
  if (disposed || buffer.byteLength < 8 || !textDecoder) return;
  const headerLen = new DataView(buffer, 0, 4).getUint32(0, false);
  if (headerLen <= 0 || 4 + headerLen >= buffer.byteLength) return;
  let meta: Partial<Preview> & { seq?: number; width?: number; height?: number };
  try {
    meta = JSON.parse(textDecoder.decode(new Uint8Array(buffer, 4, headerLen)));
  } catch {
    return;
  }
  const seq = typeof meta.seq === 'number' ? meta.seq : 0;
  const width = typeof meta.width === 'number' ? meta.width : 0;
  const height = typeof meta.height === 'number' ? meta.height : 0;
  consume({ ...meta, frame: null, frame_available: true });
  if (meta.paused === true || root.dataset.live === 'paused') return;
  if (seq > 0) {
    frameSeq = seq;
    serviceUnavailable = false;
    root.dataset.frameSeq = String(seq);
  }
  if (width > 0 && height > 0) {
    pendingBinary = { bytes: buffer.slice(4 + headerLen), width, height, seq, generation: frameGeneration };
    void drainBinaryFrames();
  }
  void recoverViewport();
}

function disconnectLive(clearUrl = false) {
  if (wsReconnectTimer) { clearTimeout(wsReconnectTimer); wsReconnectTimer = undefined; }
  const ws = liveWs;
  liveWs = undefined;
  liveConnected = false;
  wsActing = false;
  queuedWsGesture = undefined;
  rejectWsPending('live disconnected');
  if (ws) {
    ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null;
    try { ws.close(); } catch { /* ignore */ }
  }
  if (clearUrl) liveUrl = undefined;
}

function connectLive(url: string) {
  if (disposed || !visible() || typeof WebSocket !== 'function' || liveWs) return;
  let ws: WebSocket;
  try {
    ws = new WebSocket(url);
  } catch {
    liveBlocked = true;
    return;
  }
  ws.binaryType = 'arraybuffer';
  liveWs = ws;
  let opened = false;
  ws.onopen = () => {
    if (liveWs !== ws || disposed) { try { ws.close(); } catch {} return; }
    opened = true;
    liveConnected = true;
    liveEverOpened = true;
    failures = 0;
    if (timer) { clearTimeout(timer); timer = undefined; }
  };
  ws.onmessage = (event) => {
    if (liveWs !== ws || disposed) return;
    if (event.data instanceof ArrayBuffer) {
      handleBinaryPacket(event.data);
      return;
    }
    if (typeof event.data !== 'string') return;
    let msg: Record<string, unknown>;
    try { msg = JSON.parse(event.data); } catch { return; }
    if (msg.type === 'state') {
      consume(msg);
      void recoverViewport();
    } else if (msg.type === 'ack') {
      const id = typeof msg.id === 'number' ? msg.id : -1;
      const entry = wsPending.get(id);
      if (entry) {
        wsPending.delete(id);
        clearTimeout(entry.timer);
        entry.resolve(msg);
      }
    }
  };
  const onDrop = () => {
    if (liveWs !== ws) return;
    liveWs = undefined;
    liveConnected = false;
    wsActing = false;
    queuedWsGesture = undefined;
    rejectWsPending('live closed');
    if (!opened && !liveEverOpened) {
      // Host CSP or environment does not permit loopback WS; fall back silently to MCP polling.
      liveBlocked = true;
    }
    if (!disposed && visible()) {
      schedule(250);
      if (!liveBlocked && liveUrl && !wsReconnectTimer) {
        wsReconnectTimer = setTimeout(() => {
          wsReconnectTimer = undefined;
          if (!disposed && visible() && liveUrl && !liveWs) connectLive(liveUrl);
        }, 1200);
      }
    }
  };
  ws.onerror = () => { /* onclose handles cleanup */ };
  ws.onclose = onDrop;
}

function schedule(delay: number) {
  if (!visible() || timer || liveConnected) return;
  timer = setTimeout(() => {
    timer = undefined;
    void poll();
  }, delay);
}

async function poll() {
  if (!visible() || inFlight || liveConnected) return;
  inFlight = true;
  const started = performance.now();
  let nextDelay = FRAME_INTERVAL;
  try {
    if (!ready) await connect();
    if (!visible()) return;
    const generation = frameGeneration;
    const result = await app.callServerTool({
      name: 'pua_screen_frame',
      arguments: { after_seq: frameSeq, last_event_id: eventId },
    }, { timeout: REQUEST_TIMEOUT });
    if (!visible() || generation !== frameGeneration) return;
    if (result.isError) throw new Error('preview unavailable');
    consume(result.structuredContent);
    await recoverViewport();
    failures = 0;
    const preview = result.structuredContent as Partial<Preview> | undefined;
    const baseInterval = liveUrl ? FAST_POLL_INTERVAL : FRAME_INTERVAL;
    nextDelay = preview?.paused || preview?.frame_available === false
      ? 1000 : Math.max(0, baseInterval - (performance.now() - started));
  } catch {
    failures += 1;
    nextDelay = Math.min(2000, 500 * failures);
    retainFrame();
    if (failures > 1 && root.dataset.live !== 'paused' && image.src) setLive('offline');
  } finally {
    inFlight = false;
    schedule(nextDelay);
  }
}

async function act(name: ToolName) {
  if (acting || disposed || tools[name].disabled) return;
  const previousEmptyState = emptyState.dataset.state as EmptyState;
  if (name === 'refresh') {
    frameGeneration++; // Ignore a poll from before this reconnect click.
    if (!image.src && root.dataset.live !== 'paused') showEmpty('connecting');
  }
  acting = true;
  tools[name].dataset.busy = 'true';
  syncTools();
  try {
    if (liveConnected) {
      const ack = await sendLiveCommand({ type: 'action', action: name }, ACTION_TIMEOUT);
      const data = (ack.data ?? (ack.error ? { error: ack.error } : undefined)) as (Partial<Preview> & { service_ready?: boolean; error?: { code?: string } }) | undefined;
      if (ack.ok !== true || data?.error) {
        if (name === 'refresh' && !hasVisualFrame()) showEmpty(previousEmptyState);
        notify(FAILED[data?.error?.code ?? ''] ?? '操作未完成，请重试', true);
      } else {
        if (name === 'refresh') {
          liveBlocked = false;
          consume(data);
        }
        notify(name === 'refresh' && data?.service_ready === false ? '未连接到手机，请确认连接后重试' : DONE[name], name === 'refresh' && data?.service_ready === false);
      }
      return;
    }
    if (!ready) await connect();
    const result = await app.callServerTool({
      name: 'pua_screen_action',
      arguments: { action: name },
    }, { timeout: ACTION_TIMEOUT });
    const data = result.structuredContent as (Partial<Preview> & { service_ready?: boolean; error?: { code?: string } }) | undefined;
    if (result.isError || data?.error) {
      if (name === 'refresh' && !hasVisualFrame()) showEmpty(previousEmptyState);
      notify(FAILED[data?.error?.code ?? ''] ?? '操作未完成，请重试', true);
    } else {
      // A refresh answers with the new stream identity; take the next frame at once.
      if (name === 'refresh') {
        liveBlocked = false;
        consume(data);
      }
      notify(name === 'refresh' && data?.service_ready === false ? '未连接到手机，请确认连接后重试' : DONE[name], name === 'refresh' && data?.service_ready === false);
      if (timer) clearTimeout(timer);
      timer = undefined;
      schedule(0);
    }
  } catch {
    if (name === 'refresh' && !hasVisualFrame()) showEmpty(previousEmptyState);
    notify('操作未完成，请重试', true);
  } finally {
    acting = false;
    delete tools[name].dataset.busy;
    syncTools();
  }
}
// Pointer coordinates are relative to the contained image, never the bezel or panel.
let decodedAt = -Infinity;
let freshUntil = -Infinity;
let failedFrame = false;
type PointerStart = { id: number; point: Point; client: Point; at: number; generation: number; stream?: string; size: Size; moved: boolean; samples: [number, number, number][] };
let pointer: PointerStart | undefined;
let viewportRetryAt = -Infinity;
async function recoverViewport() {
  const needsViewport = validSize(dimensions) && (
    (liveConnected && !validSize(viewport))
    || (validSize(viewport) && Math.abs(dimensions.width / dimensions.height - viewport.width / viewport.height) >= .01)
  );
  if (!visible() || acting || root.dataset.live !== 'live' || root.dataset.inputBusy === 'true'
      || !needsViewport || performance.now() < viewportRetryAt) return;
  // A rotated MJPEG frame can arrive without any phone tool updating the cached viewport.
  // Refresh only on mismatch; failures are throttled and never replay a gesture.
  viewportRetryAt = performance.now() + 2000;
  const generation = frameGeneration, stream = streamId;
  try {
    let nextViewport: Size | undefined;
    if (liveConnected) {
      const ack = await sendLiveCommand({ type: 'action', action: 'viewport' }, ACTION_TIMEOUT);
      const data = ack.data as Partial<Preview> | undefined;
      if (ack.ok === true && validSize(data?.viewport)) nextViewport = data.viewport;
    } else {
      const result = await app.callServerTool({
        name: 'pua_screen_action', arguments: { action: 'viewport' },
      }, { timeout: ACTION_TIMEOUT });
      const data = result.structuredContent as Partial<Preview> | undefined;
      if (!result.isError && validSize(data?.viewport)) nextViewport = data.viewport;
    }
    if (visible() && generation === frameGeneration && stream === streamId && validSize(nextViewport)) viewport = nextViewport;
  } catch { /* Keep input disabled until geometry can be verified by a later poll. */ }
}
function canPoint() {
  const busy = liveConnected ? false : acting;
  return visible() && !busy && root.dataset.live === 'live' && root.dataset.inputBusy !== 'true'
    && !failedFrame && hasVisualFrame() && validSize(viewport) && validSize(dimensions)
    && Number.isFinite(decodedAt) && performance.now() < freshUntil
    && Math.abs(dimensions.width / dimensions.height - viewport.width / viewport.height) < .01;
}
function pointerPoint(event: MouseEvent): Point | undefined {
  if (!viewport || !dimensions) return;
  const rect = screen.getBoundingClientRect();
  const scale = Math.min(rect.width / dimensions.width, rect.height / dimensions.height);
  const width = dimensions.width * scale, height = dimensions.height * scale;
  const x = event.clientX - rect.left - (rect.width - width) / 2;
  const y = event.clientY - rect.top - (rect.height - height) / 2;
  if (width <= 0 || height <= 0 || x < 0 || y < 0 || x >= width || y >= height) return;
  return { x: x / width * viewport.width, y: y / height * viewport.height };
}
function cancelPointer() {
  const current = pointer;
  pointer = undefined;
  if (current && screen.hasPointerCapture(current.id)) screen.releasePointerCapture(current.id);
}
function pointerDown(event: PointerEvent) {
  if (!event.isPrimary) { cancelPointer(); return; }
  if (event.button !== 0 || !canPoint()) return;
  const point = pointerPoint(event);
  if (!point || !viewport) return;
  event.preventDefault();
  pointer = { id: event.pointerId, point, client: { x: event.clientX, y: event.clientY },
    at: performance.now(), generation: frameGeneration, stream: streamId, size: { ...viewport }, moved: false,
    samples: [[point.x, point.y, 0]] };
  screen.setPointerCapture(event.pointerId);
}
function pointerMove(event: PointerEvent) {
  if (pointer?.id !== event.pointerId) return;
  if (Math.hypot(event.clientX - pointer.client.x, event.clientY - pointer.client.y) > 6) pointer.moved = true;
  if (liveConnected && pointer.samples.length < 31) {
    const pt = pointerPoint(event);
    if (pt) {
      const elapsed = (performance.now() - pointer.at) / 1000;
      const last = pointer.samples[pointer.samples.length - 1];
      if (elapsed - last[2] >= 0.012 && Math.hypot(pt.x - last[0], pt.y - last[1]) >= 3) {
        pointer.samples.push([pt.x, pt.y, elapsed]);
      }
    }
  }
}
function pointerUp(event: PointerEvent) {
  const start = pointer;
  if (!start || start.id !== event.pointerId) return;
  pointerMove(event);
  const end = pointerPoint(event);
  cancelPointer();
  if (!end || !canPoint() || start.generation !== frameGeneration || start.stream !== streamId
      || start.size.width !== viewport?.width || start.size.height !== viewport?.height) return;
  // Long presses and looped drags are deliberately not converted into surprise taps.
  if (!start.moved && performance.now() - start.at > 700) return;
  if (start.moved && Math.hypot(end.x - start.point.x, end.y - start.point.y) < 3) return;
  if (liveConnected) {
    if (!start.moved) {
      void sendLiveGesture({ type: 'tap', x: start.point.x, y: start.point.y,
        width: start.size.width, height: start.size.height, duration: 0.02 });
    } else {
      const rawElapsed = Math.max(0.05, (performance.now() - start.at) / 1000);
      const targetDur = Math.max(0.05, Math.min(0.32, rawElapsed));
      const samples = start.samples.slice();
      const last = samples[samples.length - 1];
      if (Math.hypot(end.x - last[0], end.y - last[1]) >= 1) samples.push([end.x, end.y, rawElapsed]);
      const maxT = samples[samples.length - 1][2] || rawElapsed;
      const scale = targetDur / Math.max(0.001, maxT);
      const points = samples.map(([px, py, t], idx) => [px, py, idx === 0 ? 0 : Math.max(0.005, t * scale)]);
      void sendLiveGesture({ type: 'drag', points, width: start.size.width, height: start.size.height });
    }
    return;
  }
  void sendPointer({ action: start.moved ? 'drag' : 'tap', x: start.point.x, y: start.point.y,
    width: start.size.width, height: start.size.height,
    ...(start.moved ? { to_x: end.x, to_y: end.y, duration: Math.max(.05, Math.min(1, (performance.now() - start.at) / 1000)) } : {}) });
}
async function sendLiveGesture(payload: Record<string, unknown>) {
  if (wsActing) {
    // Keep at most one latest pending gesture so rapid clicks/scrolls chain seamlessly.
    queuedWsGesture = payload;
    return;
  }
  wsActing = true;
  let current: Record<string, unknown> | undefined = payload;
  try {
    while (current && liveConnected && !disposed && root.dataset.live === 'live') {
      const nextPayload = current;
      current = undefined;
      try {
        const ack = await sendLiveCommand(nextPayload, ACTION_TIMEOUT);
        const err = ack.error as { code?: string; uncertain?: boolean } | undefined;
        if (ack.ok !== true || err) {
          notify(err?.uncertain ? '操作结果不确定，请查看手机后再操作' : FAILED[err?.code ?? ''] ?? '操作未完成，请查看手机状态', true);
          queuedWsGesture = undefined;
          break;
        }
      } catch {
        notify('操作结果不确定，请查看手机后再操作', true);
        queuedWsGesture = undefined;
        break;
      }
      if (queuedWsGesture) {
        current = queuedWsGesture;
        queuedWsGesture = undefined;
      }
    }
  } finally {
    wsActing = false;
    queuedWsGesture = undefined;
  }
}
async function sendPointer(args: Record<string, string | number>) {
  acting = true;
  syncTools();
  try {
    const result = await app.callServerTool({ name: 'pua_screen_action', arguments: args }, { timeout: ACTION_TIMEOUT });
    const data = result.structuredContent as { error?: { code?: string; uncertain?: boolean } } | undefined;
    if (result.isError || data?.error) notify(data?.error?.uncertain ? '操作结果不确定，请查看手机后再操作' : FAILED[data?.error?.code ?? ''] ?? '操作未完成，请查看手机状态', true);
  } catch {
    notify('操作结果不确定，请查看手机后再操作', true);
  } finally {
    acting = false;
    freshUntil = -Infinity; // Require another fresh stream heartbeat before the next gesture.
    if (timer) clearTimeout(timer);
    timer = undefined;
    syncTools();
    schedule(0);
  }
}
// A trackpad emits many wheel events, including momentum after fingers lift.
// Send one bounded phone swipe per burst; never queue the remaining events.
let wheelAt = -Infinity;
let wheelX = 0, wheelY = 0;
let wheelConsumed = false;
let wheelGeneration = 0;
function wheel(event: WheelEvent) {
  const now = performance.now();
  const burstGap = liveConnected ? 70 : 180;
  if (now - wheelAt > burstGap) {
    wheelX = wheelY = 0;
    wheelConsumed = false;
    wheelGeneration = frameGeneration;
  }
  wheelAt = now;
  if (event.ctrlKey || event.metaKey) { wheelConsumed = true; return; } // pinch/zoom belongs to the host
  event.preventDefault();
  if (wheelConsumed) return;
  if (pointer || !canPoint() || wheelGeneration !== frameGeneration || !pointerPoint(event) || !viewport) {
    wheelConsumed = true;
    return;
  }
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? screen.getBoundingClientRect().height : 1;
  if (!Number.isFinite(event.deltaX) || !Number.isFinite(event.deltaY)) { wheelConsumed = true; return; }
  wheelX += event.deltaX * unit;
  wheelY += event.deltaY * unit;
  const threshold = liveConnected ? 20 : 24;
  if (Math.max(Math.abs(wheelX), Math.abs(wheelY)) < threshold) return;
  wheelConsumed = true;
  const horizontal = Math.abs(wheelX) > Math.abs(wheelY);
  const size = viewport;
  if (liveConnected) {
    const dx = horizontal ? -Math.sign(wheelX) * Math.min(size.width * .72, Math.max(140, Math.abs(wheelX) * 1.8)) : 0;
    const dy = horizontal ? 0 : -Math.sign(wheelY) * Math.min(size.height * .65, Math.max(180, Math.abs(wheelY) * 1.6));
    wheelX = wheelY = 0;
    void sendLiveGesture({
      type: 'drag',
      fromX: size.width / 2 - dx / 2, fromY: size.height / 2 - dy / 2,
      toX: size.width / 2 + dx / 2, toY: size.height / 2 + dy / 2,
      width: size.width, height: size.height, duration: 0.07,
    }).then(() => { wheelConsumed = false; });
    return;
  }
  // Positive wheel delta scrolls content forward: the finger travels up/left.
  // Use the center so hovering near an edge cannot clip the phone gesture.
  const dx = horizontal ? -Math.sign(wheelX) * size.width * .65 : 0;
  const dy = horizontal ? 0 : -Math.sign(wheelY) * size.height * .45;
  void sendPointer({ action: 'drag', x: size.width / 2 - dx / 2, y: size.height / 2 - dy / 2,
    to_x: size.width / 2 + dx / 2, to_y: size.height / 2 + dy / 2,
    width: size.width, height: size.height, duration: .08 });
}
screen.addEventListener('wheel', wheel, { passive: false });
const pointerHandlers = { pointerdown: pointerDown, pointermove: pointerMove, pointerup: pointerUp,
  pointercancel: cancelPointer, lostpointercapture: cancelPointer };
for (const [name, handler] of Object.entries(pointerHandlers)) screen.addEventListener(name, handler as EventListener);
screen.title = '点击操作手机；拖动或触控板双指滑动来滚动、翻页';

const toolHandlers = (Object.keys(tools) as ToolName[]).map(name => {
  const handler = () => { void act(name); };
  tools[name].addEventListener('click', handler);
  return [name, handler] as const;
});

function visibilityChanged() {
  wheelConsumed = true;
  cancelPointer();
  root.dataset.pageVisible = String(visible());
  if (!visible()) {
    disconnectLive(false);
    if (timer) clearTimeout(timer);
    timer = undefined;
    retainFrame();
  } else {
    if (liveUrl && !liveBlocked) connectLive(liveUrl);
    if (timer) clearTimeout(timer);
    timer = undefined;
    schedule(0);
  }
}

const resizeObserver = new ResizeObserver(fitFrame);
resizeObserver.observe(stage);
image.onerror = () => {
  failedFrame = true;
  decodedAt = -Infinity;
  if (disposed || root.dataset.live === 'paused' || !image.src) return;
  if (lastGoodFrame && image.src !== lastGoodFrame.source) {
    image.src = lastGoodFrame.source;
    dimensions = lastGoodFrame.size;
    fitFrame();
  } else if (!lastGoodFrame) {
    clearFrame();
    setLive('offline');
    showEmpty('unavailable');
  }
  frameSeq = 0; // Request a replacement without blanking the last decoded frame.
  retainFrame();
};
function documentVisibilityChanged() {
  if (!document.hidden) suspended = false;
  visibilityChanged();
}
document.addEventListener('visibilitychange', documentVisibilityChanged);

function pageHide() {
  // WebViews may suspend a document without putting it in the browser cache.
  // A real navigation destroys this JS context; only host teardown is terminal.
  suspended = true;
  visibilityChanged();
}
function pageShow() { suspended = false; visibilityChanged(); }
function focusChanged() { if (!document.hidden) pageShow(); }

function dispose() {
  if (disposed) return;
  disposed = true;
  ready = false;
  disconnectLive(true);
  root.dataset.pageVisible = 'false';
  if (timer) clearTimeout(timer);
  timer = undefined;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = undefined;
  toast.hidden = true;
  cancelPointer();
  screen.removeEventListener('wheel', wheel);
  for (const [name, handler] of Object.entries(pointerHandlers)) screen.removeEventListener(name, handler as EventListener);
  for (const [name, handler] of toolHandlers) tools[name].removeEventListener('click', handler);
  clearFrame();
  resizeObserver.disconnect();
  document.removeEventListener('visibilitychange', documentVisibilityChanged);
  window.removeEventListener('pagehide', pageHide);
  window.removeEventListener('pageshow', pageShow);
  window.removeEventListener('focus', focusChanged);
}

app.ontoolresult = (result) => {
  if (!result.isError) consume(result.structuredContent);
  schedule(0);
};
app.onhostcontextchanged = (context) => {
  applyTheme(context?.theme);
  syncInlineSize({ ...app.getHostContext(), ...context });
};
app.onteardown = async () => { dispose(); return {}; };
app.onclose = () => {
  ready = false;
  lastInlineHeight = 0;
  retainFrame();
  schedule(1000);
};
window.addEventListener('pagehide', pageHide);
window.addEventListener('pageshow', pageShow);
window.addEventListener('focus', focusChanged);

function connect() {
  if (!connecting) connecting = initialize().finally(() => { connecting = undefined; });
  return connecting;
}

async function initialize() {
  await app.connect(undefined, { timeout: REQUEST_TIMEOUT });
  if (disposed) { await app.close(); return; }
  ready = true;
  const context = app.getHostContext();
  applyTheme(context?.theme);
  syncInlineSize(context);
  if (!requestedFullscreen && context?.displayMode !== 'fullscreen'
      && context?.availableDisplayModes?.includes('fullscreen')) {
    requestedFullscreen = true;
    try { await app.requestDisplayMode({ mode: 'fullscreen' }, { timeout: REQUEST_TIMEOUT }); } catch { /* Keep the preview in the host's supported view. */ }
  }
}

root.dataset.pageVisible = String(visible());
device.dataset.appearance = deviceAppearance;
device.hidden = screen.hidden = false;
image.hidden = true;
emptyState.hidden = false;
setLive('connecting');
fitFrame();
syncTools();
try { await connect(); } catch { retainFrame(); }
schedule(ready ? 0 : 1000);
