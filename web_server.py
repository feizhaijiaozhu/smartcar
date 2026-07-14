import copy
import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse


INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>循迹控制台</title>
  <style>
    :root {
      --ink: #17211d;
      --muted: #607068;
      --panel: #eef1e9;
      --paper: #fbfaf3;
      --line: #d1d8cd;
      --green: #176b4d;
      --red: #a2362f;
      --amber: #ad741d;
      --blue: #1f5d7a;
      --black: #101612;
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; height: 100%; font-family: "Microsoft YaHei", "Segoe UI", sans-serif; background: #1e2722; color: var(--ink); }
    main { display: grid; grid-template-columns: minmax(0, 1fr) 360px; height: 100%; }
    .map-wrap { position: relative; min-width: 0; background: var(--paper); }
    canvas { width: 100%; height: 100%; display: block; background: var(--paper); }
    .stamp { position: absolute; left: 18px; top: 16px; color: rgba(23, 33, 29, .58); font-size: 12px; }
    aside { display: flex; flex-direction: column; gap: 14px; padding: 18px; border-left: 1px solid #111814; background: var(--panel); overflow: auto; }
    h1 { font-size: 20px; margin: 0; }
    .subtitle { color: var(--muted); margin: 2px 0 10px; font-size: 13px; }
    .controls { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    button { min-height: 48px; border: 1px solid #1a221f; color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; border-radius: 6px; }
    button:disabled { opacity: .48; cursor: not-allowed; }
    #start { background: var(--green); }
    #stop { background: var(--red); }
    #save-settings { width: 100%; min-height: 40px; background: var(--blue); }
    .page-link { display: inline-flex; align-items: center; min-height: 36px; margin-top: 8px; padding: 0 12px; border: 1px solid var(--green); border-radius: 6px; color: var(--green); font-size: 13px; font-weight: 700; text-decoration: none; }
    .page-link:hover { background: var(--green); color: #fff; }
    section { border-top: 1px solid var(--line); padding-top: 12px; }
    section h2 { margin: 0 0 10px; font-size: 12px; color: var(--muted); letter-spacing: 0; }
    dl { display: grid; grid-template-columns: 118px 1fr; gap: 8px; margin: 0; font-size: 14px; }
    dt { color: var(--muted); }
    dd { margin: 0; font-weight: 700; overflow-wrap: anywhere; }
    .status { display: inline-flex; align-items: center; gap: 8px; }
    .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--amber); display: inline-block; }
    .running .dot, .manual .dot { background: var(--green); }
    .stopped .dot, .recovery_failed .dot, .error .dot { background: var(--red); }
    .track-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
    .track-card { min-height: 72px; display: grid; align-content: center; gap: 5px; padding: 10px 6px; border: 1px solid var(--line); border-radius: 6px; background: rgba(255,255,255,.52); text-align: center; }
    .track-card span { color: var(--muted); font-size: 12px; }
    .track-card b { font-size: 16px; }
    .track-card.black { background: var(--black); color: #fff; border-color: var(--black); }
    .track-card.black span { color: #cbd4cf; }
    .settings { display: grid; gap: 10px; }
    .setting-group { display: grid; gap: 9px; padding: 10px; border: 1px solid var(--line); border-radius: 7px; background: rgba(255,255,255,.42); }
    .setting-group h3 { margin: 0; font-size: 12px; color: var(--ink); }
    .setting-pair { display: grid; grid-template-columns: 112px minmax(110px, 1fr) 76px; align-items: center; gap: 8px; font-size: 11px; color: var(--muted); }
    .setting-pair input[type="range"] { width: 100%; accent-color: var(--green); cursor: pointer; }
    .setting-pair input[type="number"] { width: 76px; min-height: 32px; border: 1px solid var(--line); border-radius: 5px; padding: 4px 6px; background: #fffdf7; color: var(--ink); font-weight: 700; }
    .setting-pair select { grid-column: 2 / 4; min-height: 32px; border: 1px solid var(--line); border-radius: 5px; background: #fffdf7; color: var(--ink); font-weight: 700; }
    .setting-pair:focus-within { color: var(--blue); }
    .logs { display: grid; gap: 6px; max-height: 280px; overflow: auto; }
    .log { display: grid; grid-template-columns: 44px 64px 1fr; gap: 6px; padding: 7px; border: 1px solid var(--line); border-radius: 5px; background: rgba(255,255,255,.55); font-size: 12px; }
    .log b { color: var(--muted); }
    .log .warn { color: var(--amber); }
    .log .error { color: var(--red); }
    .log pre { grid-column: 1 / -1; margin: 0; white-space: pre-wrap; color: var(--muted); font-family: Consolas, monospace; font-size: 11px; }
    #message { min-height: 20px; color: var(--blue); font-size: 13px; }
    @media (max-width: 820px) {
      main { grid-template-columns: 1fr; grid-template-rows: 52vh auto; }
      aside { border-left: 0; border-top: 1px solid #111814; }
      .setting-pair { grid-template-columns: 96px minmax(90px, 1fr) 72px; }
    }
  </style>
</head>
<body>
<main>
  <div class="map-wrap">
    <canvas id="map"></canvas>
    <div class="stamp">循迹估算路径</div>
  </div>
  <aside>
    <header>
      <h1>循迹控制台</h1>
      <p class="subtitle">四路循迹传感器实时刷新，空闲时也会读取</p>
      <a class="page-link" href="/manual">进入手动驾驶台 →</a>
    </header>
    <div class="controls">
      <button id="start" type="button">开始循迹</button>
      <button id="stop" type="button">立即停止</button>
    </div>
    <div id="message"></div>
    <section>
      <h2>运行状态</h2>
      <dl>
        <dt>状态</dt><dd class="status" id="status-wrap"><span class="dot"></span><span id="status">加载中</span></dd>
        <dt>动作</dt><dd id="action">空闲</dd>
        <dt>已运行</dt><dd id="elapsed">0.0 秒</dd>
        <dt>位姿</dt><dd id="pose">0, 0</dd>
        <dt>PD 修正</dt><dd id="pd-correction">0</dd>
        <dt>左右 PWM</dt><dd id="motor-output">0 / 0</dd>
        <dt>找线阶段</dt><dd id="recovery-phase">正常</dd>
        <dt>运行编号</dt><dd id="run-id">--</dd>
        <dt>最近错误</dt><dd id="error">无</dd>
      </dl>
    </section>
    <section>
      <h2>四路循迹</h2>
      <div class="track-grid">
        <div class="track-card" id="track-card-left_outer"><span>左外</span><b id="track-left_outer">--</b></div>
        <div class="track-card" id="track-card-left_inner"><span>左内</span><b id="track-left_inner">--</b></div>
        <div class="track-card" id="track-card-right_inner"><span>右内</span><b id="track-right_inner">--</b></div>
        <div class="track-card" id="track-card-right_outer"><span>右外</span><b id="track-right_outer">--</b></div>
      </div>
    </section>
    <section>
      <h2>循迹参数</h2>
      <div class="settings">
        <div class="setting-group">
          <h3>行驶与 PD</h3>
          <label class="setting-pair" data-setting="line_base_speed"><span>基础速度</span><input data-role="slider" type="range" min="0" max="100" step="1"><input data-role="number" type="number" min="0" max="100" step="1"></label>
          <label class="setting-pair" data-setting="line_min_speed"><span>最小速度</span><input data-role="slider" type="range" min="0" max="100" step="1"><input data-role="number" type="number" min="0" max="100" step="1"></label>
          <label class="setting-pair" data-setting="line_max_speed"><span>最大速度</span><input data-role="slider" type="range" min="0" max="100" step="1"><input data-role="number" type="number" min="0" max="100" step="1"></label>
          <label class="setting-pair" data-setting="line_kp"><span>比例 Kp</span><input data-role="slider" type="range" min="0" max="40" step="0.1"><input data-role="number" type="number" min="0" max="40" step="0.1"></label>
          <label class="setting-pair" data-setting="line_kd"><span>微分 Kd</span><input data-role="slider" type="range" min="0" max="20" step="0.05"><input data-role="number" type="number" min="0" max="20" step="0.05"></label>
          <label class="setting-pair" data-setting="curve_slowdown"><span>弯道降速</span><input data-role="slider" type="range" min="0" max="60" step="1"><input data-role="number" type="number" min="0" max="60" step="1"></label>
          <label class="setting-pair" data-setting="left_motor_trim"><span>左轮补偿</span><input data-role="slider" type="range" min="0.5" max="1.5" step="0.01"><input data-role="number" type="number" min="0.5" max="1.5" step="0.01"></label>
          <label class="setting-pair" data-setting="right_motor_trim"><span>右轮补偿</span><input data-role="slider" type="range" min="0.5" max="1.5" step="0.01"><input data-role="number" type="number" min="0.5" max="1.5" step="0.01"></label>
          <label class="setting-pair" data-setting="line_loop_delay_sec"><span>控制周期 s</span><input data-role="slider" type="range" min="0.005" max="0.25" step="0.005"><input data-role="number" type="number" min="0.005" max="0.25" step="0.005"></label>
        </div>
        <div class="setting-group">
          <h3>信号滤波</h3>
          <label class="setting-pair" data-setting="filter_window"><span>滤波窗口</span><input data-role="slider" type="range" min="1" max="15" step="2"><input data-role="number" type="number" min="1" max="15" step="2"></label>
        </div>
        <div class="setting-group">
          <h3>丢线恢复与日志</h3>
          <label class="setting-pair" data-setting="lost_hold_seconds"><span>短暂保持 s</span><input data-role="slider" type="range" min="0" max="2" step="0.01"><input data-role="number" type="number" min="0" max="2" step="0.01"></label>
          <label class="setting-pair" data-setting="recovery_sweep_seconds"><span>搜索周期 s</span><input data-role="slider" type="range" min="0.05" max="5" step="0.05"><input data-role="number" type="number" min="0.05" max="5" step="0.05"></label>
          <label class="setting-pair" data-setting="recovery_max_sweeps"><span>最大搜索轮</span><input data-role="slider" type="range" min="1" max="30" step="1"><input data-role="number" type="number" min="1" max="30" step="1"></label>
          <label class="setting-pair" data-setting="line_recovery_speed"><span>找线速度</span><input data-role="slider" type="range" min="0" max="100" step="1"><input data-role="number" type="number" min="0" max="100" step="1"></label>
          <label class="setting-pair" data-setting="log_level"><span>日志级别</span><select data-role="select"><option>DEBUG</option><option>INFO</option><option>WARN</option><option>ERROR</option></select></label>
          <label class="setting-pair" data-setting="log_sample_interval"><span>日志采样间隔</span><input data-role="slider" type="range" min="1" max="1000" step="1"><input data-role="number" type="number" min="1" max="1000" step="1"></label>
          <label class="setting-pair" data-setting="log_max_bytes"><span>单日志字节</span><input data-role="slider" type="range" min="1024" max="10485760" step="1024"><input data-role="number" type="number" min="1024" max="10485760" step="1024"></label>
          <label class="setting-pair" data-setting="log_backup_count"><span>日志保留份数</span><input data-role="slider" type="range" min="1" max="20" step="1"><input data-role="number" type="number" min="1" max="20" step="1"></label>
        </div>
      </div>
      <button id="save-settings" type="button">保存循迹参数</button>
    </section>
    <section>
      <h2>最近日志</h2>
      <div id="logs" class="logs"></div>
    </section>
  </aside>
</main>
<script>
const canvas = document.getElementById('map');
const ctx = canvas.getContext('2d');
const startButton = document.getElementById('start');
const stopButton = document.getElementById('stop');
const saveSettingsButton = document.getElementById('save-settings');
const message = document.getElementById('message');
const settingNames = [
  'line_base_speed',
  'line_min_speed',
  'line_max_speed',
  'line_kp',
  'line_kd',
  'curve_slowdown',
  'left_motor_trim',
  'right_motor_trim',
  'line_loop_delay_sec',
  'filter_window',
  'lost_hold_seconds',
  'recovery_sweep_seconds',
  'recovery_max_sweeps',
  'line_recovery_speed',
  'log_level',
  'log_sample_interval',
  'log_max_bytes',
  'log_backup_count'
];
const statusLabels = {
  idle: '空闲',
  starting: '启动中',
  running: '运行中',
  manual: '手动控制',
  recovery_failed: '找线失败',
  stopping: '停止中',
  stopped: '已停止',
  mapped: '已完成',
  error: '错误'
};
const actionLabels = {
  idle: '空闲',
  stop: '刹车',
  'line:pd': 'PD 循迹',
  'recovery:hold': '保持最近方向',
  'recovery:search_left': '向左搜索黑线',
  'recovery:search_right': '向右搜索黑线',
  'recovery:failed': '找线失败停车'
};
const levelLabels = { DEBUG: '调试', INFO: '信息', WARN: '警告', ERROR: '错误' };
const componentLabels = { controller: '控制器', hardware: '硬件', line_tracking: '循迹', system: '系统' };
const logMessageLabels = {
  'settings updated': '参数已更新',
  'start requested': '收到开始请求',
  'stop requested': '收到停止请求',
  'stop/brake requested': '请求刹车',
  'track sensors refreshed': '循迹传感器已刷新',
  'track sensor refresh failed': '循迹传感器刷新失败',
  'line tracking started': '循迹已启动',
  'line cycle': '循迹周期采样',
  'line recovery failed': '找线恢复失败',
  'cleanup started': '清理开始',
  'cleanup finished': '清理完成',
  'worker crashed': '工作线程异常'
};

function resize() {
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.floor(canvas.clientWidth * ratio);
  canvas.height = Math.floor(canvas.clientHeight * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
}
window.addEventListener('resize', resize);
resize();

function bounds(trajectory) {
  const pts = [];
  for (const p of trajectory || []) pts.push([p.x, p.y]);
  if (!pts.length) pts.push([0, 0]);
  let minX = pts[0][0], maxX = pts[0][0], minY = pts[0][1], maxY = pts[0][1];
  for (const [x, y] of pts) {
    minX = Math.min(minX, x); maxX = Math.max(maxX, x);
    minY = Math.min(minY, y); maxY = Math.max(maxY, y);
  }
  return {minX, maxX, minY, maxY};
}

function project(point, b) {
  const w = canvas.clientWidth, h = canvas.clientHeight, pad = 36;
  const spanX = Math.max(120, b.maxX - b.minX);
  const spanY = Math.max(120, b.maxY - b.minY);
  const scale = Math.min((w - pad * 2) / spanX, (h - pad * 2) / spanY);
  return { x: pad + (point.x - b.minX) * scale, y: h - pad - (point.y - b.minY) * scale };
}

function draw(state) {
  resize();
  const trajectory = state.trajectory || [];
  const b = bounds(trajectory);
  ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight);

  ctx.lineWidth = 3;
  ctx.strokeStyle = '#176b4d';
  if (trajectory.length > 1) {
    ctx.beginPath();
    const first = project(trajectory[0], b);
    ctx.moveTo(first.x, first.y);
    for (const p of trajectory.slice(1)) {
      const pp = project(p, b);
      ctx.lineTo(pp.x, pp.y);
    }
    ctx.stroke();
  }

  const pose = state.pose || {x: 0, y: 0, heading_deg: 0};
  const car = project(pose, b);
  ctx.fillStyle = '#101612';
  ctx.beginPath(); ctx.arc(car.x, car.y, 7, 0, Math.PI * 2); ctx.fill();
  const heading = -pose.heading_deg * Math.PI / 180;
  ctx.strokeStyle = '#101612';
  ctx.beginPath(); ctx.moveTo(car.x, car.y);
  ctx.lineTo(car.x + Math.cos(heading) * 18, car.y - Math.sin(heading) * 18);
  ctx.stroke();

  const status = state.status || 'unknown';
  const robot = state.robot || {};
  const runtime = state.runtime || {};
  const settings = state.settings || {};
  const lineControl = state.line_control || {};
  const motor = lineControl.motor || {};
  const recovery = state.recovery || {};
  const statusWrap = document.getElementById('status-wrap');
  statusWrap.className = 'status ' + status;
  document.getElementById('status').textContent = label(statusLabels, status);
  document.getElementById('action').textContent = label(actionLabels, robot.last_action || 'idle');
  document.getElementById('elapsed').textContent = `${runtime.elapsed_sec || 0} 秒`;
  document.getElementById('pose').textContent = `${pose.x}, ${pose.y}, ${pose.heading_deg}deg`;
  document.getElementById('pd-correction').textContent = motor.correction ?? 0;
  document.getElementById('motor-output').textContent = `${motor.left_speed ?? 0} / ${motor.right_speed ?? 0}`;
  document.getElementById('recovery-phase').textContent = recovery.phase || 'tracking';
  document.getElementById('run-id').textContent = runtime.run_id || '--';
  document.getElementById('error').textContent = runtime.last_error || runtime.log_write_error || '无';
  renderTrack(robot.track || {});
  updateSettingsFields(settings);
  renderLogs(state.logs || []);
  startButton.disabled = ['starting', 'running'].includes(status);
  stopButton.disabled = ['idle', 'stopped', 'mapped', 'recovery_failed', 'error'].includes(status);
}

function renderTrack(track) {
  for (const key of ['left_outer', 'left_inner', 'right_inner', 'right_outer']) {
    const card = document.getElementById(`track-card-${key}`);
    const box = document.getElementById(`track-${key}`);
    if (!track || !track.raw || !(key in track.raw)) {
      card.className = 'track-card';
      box.textContent = '--';
      continue;
    }
    const filtered = track.filtered || {};
    const black = filtered.black && key in filtered.black ? filtered.black[key] : (track.black && track.black[key]);
    card.className = black ? 'track-card black' : 'track-card';
    box.textContent = black ? `${track.raw[key]} 黑线` : `${track.raw[key]} 白底`;
  }
}

async function control(command) {
  message.textContent = command === 'start' ? '启动循迹中...' : '停止中...';
  try {
    const response = await fetch(`/control/${command}`, {method: 'POST'});
    const payload = await response.json();
    message.textContent = payload.message || '命令已发送';
    await tickOnce();
  } catch (error) {
    message.textContent = `控制失败：${error.message}`;
  }
}

async function saveSettings() {
  const payload = {mode: 'line'};
  for (const name of settingNames) {
    const pair = document.querySelector(`[data-setting="${name}"]`);
    if (!pair) continue;
    const number = pair.querySelector('[data-role="number"]');
    const select = pair.querySelector('[data-role="select"]');
    if (number && number.value !== '') payload[name] = Number(number.value);
    if (select) payload[name] = select.value;
  }
  const validationError = validateSettingsPayload(payload);
  if (validationError) {
    message.textContent = validationError;
    return;
  }
  message.textContent = '正在保存循迹参数...';
  try {
    const response = await fetch('/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!result.ok) {
      message.textContent = result.message || '保存失败，请检查标红参数';
      return;
    }
    for (const pair of document.querySelectorAll('[data-setting]')) delete pair.dataset.dirty;
    message.textContent = '循迹参数已保存';
    await tickOnce();
  } catch (error) {
    message.textContent = `保存失败：${error.message}`;
  }
}

function validateSettingsPayload(payload) {
  if (payload.line_min_speed > payload.line_base_speed) return '最小速度不能高于基础速度';
  if (payload.line_base_speed > payload.line_max_speed) return '基础速度不能高于最大速度';
  if (payload.filter_window % 2 === 0) return '滤波窗口必须是奇数';
  return '';
}

function updateSettingsFields(settings) {
  for (const name of settingNames) {
    const pair = document.querySelector(`[data-setting="${name}"]`);
    if (!pair) continue;
    if (pair.dataset.dirty === 'true') continue;
    const slider = pair.querySelector('[data-role="slider"]');
    const number = pair.querySelector('[data-role="number"]');
    const select = pair.querySelector('[data-role="select"]');
    const value = settings[name];
    if (typeof value !== 'number' && typeof value !== 'string') continue;
    if (slider && document.activeElement !== slider) slider.value = value;
    if (number && document.activeElement !== number) number.value = value;
    if (select && document.activeElement !== select) select.value = value;
  }
}

function bindSettingPairs() {
  for (const pair of document.querySelectorAll('[data-setting]')) {
    const slider = pair.querySelector('[data-role="slider"]');
    const number = pair.querySelector('[data-role="number"]');
    const select = pair.querySelector('[data-role="select"]');
    const markDirty = () => { pair.dataset.dirty = 'true'; };
    if (slider && number) {
      slider.addEventListener('input', () => { number.value = slider.value; markDirty(); });
      number.addEventListener('input', () => {
        const value = Number(number.value);
        if (Number.isFinite(value)) slider.value = String(value);
        markDirty();
      });
      number.addEventListener('change', () => {
        if (number.value !== '') slider.value = number.value;
        markDirty();
      });
    }
    if (select) select.addEventListener('change', markDirty);
  }
}

function renderLogs(logs) {
  const box = document.getElementById('logs');
  const recent = logs.slice(-32).reverse();
  box.innerHTML = '';
  for (const entry of recent) {
    const div = document.createElement('div');
    div.className = 'log';
    const data = entry.data && Object.keys(entry.data).length ? JSON.stringify(entry.data) : '';
    const levelClass = String(entry.level || '').toLowerCase();
    const level = label(levelLabels, entry.level || '');
    const component = label(componentLabels, entry.component || 'system');
    const text = label(logMessageLabels, entry.message || '');
    div.innerHTML = `<b>#${entry.seq || ''}</b><span class="${levelClass}">${level}</span><span>${component}：${text}</span>${data ? `<pre>${escapeHtml(data)}</pre>` : ''}`;
    box.appendChild(div);
  }
}

function label(table, value) {
  return table[value] || value || '';
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
}

async function tickOnce() {
  await fetch('/sensors.json?refresh=1', {cache: 'no-store'});
  const response = await fetch('/state.json', {cache: 'no-store'});
  draw(await response.json());
}

async function tick() {
  try {
    await tickOnce();
  } catch (error) {
    document.getElementById('status').textContent = '连接断开';
  }
  setTimeout(tick, 650);
}

startButton.addEventListener('click', () => control('start'));
stopButton.addEventListener('click', () => control('stop'));
saveSettingsButton.addEventListener('click', saveSettings);
bindSettingPairs();
tick();
</script>
</body>
</html>
"""


MANUAL_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>手动驾驶台</title>
  <style>
    :root {
      --ink: #17211d;
      --muted: #607068;
      --panel: #eef1e9;
      --paper: #fbfaf3;
      --line: #d1d8cd;
      --green: #176b4d;
      --red: #a2362f;
      --blue: #1f5d7a;
      --black: #101612;
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; height: 100%; font-family: "Microsoft YaHei", "Segoe UI", sans-serif; background: #1e2722; color: var(--ink); }
    .manual-shell { display: grid; grid-template-columns: minmax(0, 1fr) 360px; height: 100%; }
    .camera-wrap { position: relative; min-width: 0; padding: 18px; background: var(--paper); }
    .camera-frame { position: relative; width: 100%; height: 100%; min-height: 360px; overflow: hidden; border: 1px solid #111814; border-radius: 6px; background: var(--black); box-shadow: 0 10px 28px rgba(16,22,18,.16); }
    .camera-frame::after { content: "实时画面 · 192.168.50.1:8080"; position: absolute; left: 14px; top: 14px; padding: 6px 9px; border-radius: 4px; color: #e8eee9; background: rgba(16,22,18,.72); font-size: 11px; font-weight: 700; }
    #camera { width: 100%; height: 100%; display: block; object-fit: contain; background: var(--black); }
    .camera-error { position: absolute; inset: 0; display: none; place-content: center; gap: 12px; text-align: center; background: rgba(16,22,18,.92); }
    .camera-error.visible { display: grid; }
    .camera-error p { margin: 0; color: #edf1ee; }
    button { min-height: 48px; border: 1px solid #1a221f; border-radius: 6px; color: #fff; font: inherit; font-weight: 700; cursor: pointer; touch-action: none; user-select: none; -webkit-user-select: none; }
    .reload { min-height: 36px; padding: 0 14px; background: var(--blue); font-size: 13px; }
    aside { display: flex; flex-direction: column; gap: 14px; padding: 18px; border-left: 1px solid #111814; background: var(--panel); overflow: auto; }
    h1 { margin: 0; font-size: 20px; }
    .subtitle { margin: 2px 0 10px; color: var(--muted); font-size: 13px; }
    .page-link { display: inline-flex; align-items: center; min-height: 36px; padding: 0 12px; border: 1px solid var(--green); border-radius: 6px; color: var(--green); font-size: 13px; font-weight: 700; text-decoration: none; }
    .page-link:hover { color: #fff; background: var(--green); }
    #emergency-stop { width: 100%; background: var(--red); }
    section { border-top: 1px solid var(--line); padding-top: 12px; }
    section h2 { margin: 0 0 10px; color: var(--muted); font-size: 12px; }
    .status { display: flex; align-items: center; gap: 8px; min-height: 48px; padding: 10px; border: 1px solid var(--line); border-radius: 6px; background: rgba(255,255,255,.52); font-size: 13px; }
    .status-dot { width: 10px; height: 10px; flex: 0 0 auto; border-radius: 50%; background: var(--green); }
    .status.error .status-dot { background: var(--red); }
    .hint { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.8; }
    code { display: block; padding: 9px; border: 1px solid var(--line); border-radius: 5px; background: #fffdf7; color: var(--ink); font: 11px/1.5 Consolas, monospace; overflow-wrap: anywhere; }
    @media (max-width: 820px) {
      .manual-shell { grid-template-columns: 1fr; grid-template-rows: 62vh auto; height: auto; min-height: 100%; }
      .camera-wrap { padding: 10px; }
      .camera-frame { min-height: 0; }
      aside { border-left: 0; border-top: 1px solid #111814; }
    }
  </style>
</head>
<body>
  <main class="manual-shell">
    <div class="camera-wrap">
      <div class="camera-frame">
        <img id="camera" src="http://192.168.50.1:8080/?action=stream" alt="小车实时摄像头画面">
        <div id="camera-error" class="camera-error"><p>摄像头画面暂时无法连接</p><button id="reload-camera" class="reload" type="button">重新加载画面</button></div>
      </div>
    </div>
    <aside>
      <header>
        <h1>手动驾驶台</h1>
        <p class="subtitle">使用 WASD 键盘操纵小车</p>
        <a class="page-link" href="/">← 返回循迹控制台</a>
      </header>
      <button id="emergency-stop" class="stop" type="button">■ 急停</button>
      <section>
        <h2>控制状态</h2>
        <div id="drive-status" class="status"><span class="status-dot"></span><strong id="status-text">待命 · 按住方向键行驶</strong></div>
      </section>
      <section>
        <h2>操作说明</h2>
        <p class="hint">按住 W、A、S、D 行驶，松开立即刹车。切换页面或窗口失焦也会自动停止。</p>
      </section>
      <section>
        <h2>视频源</h2>
        <code>http://192.168.50.1:8080/?action=stream</code>
      </section>
    </aside>
  </main>

  <script>
    const keyDirections = {w: 'forward', a: 'left', s: 'backward', d: 'right'};
    const directionLabels = {forward: '前进', backward: '后退', left: '左转', right: '右转'};
    const statusBox = document.getElementById('drive-status');
    const statusText = document.getElementById('status-text');
    const camera = document.getElementById('camera');
    const cameraError = document.getElementById('camera-error');
    let activeDirection = null;
    let heartbeatTimer = null;

    function setStatus(text, isError = false) {
      statusText.textContent = text;
      statusBox.classList.toggle('error', isError);
    }

    async function sendManual(action, keepalive = false) {
      try {
        const response = await fetch('/control/manual', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action}),
          keepalive
        });
        const result = await response.json();
        if (!result.ok) throw new Error(result.message || '控制请求被拒绝');
        return true;
      } catch (error) {
        setStatus(`控制失败：${error.message}`, true);
        return false;
      }
    }

    function beginMotion(direction) {
      if (!direction || activeDirection === direction) return;
      activeDirection = direction;
      setStatus(`${directionLabels[direction]} · 按住中`);
      sendManual(direction);
      clearInterval(heartbeatTimer);
      heartbeatTimer = setInterval(() => {
        if (activeDirection) sendManual(activeDirection);
      }, 180);
    }

    function stopMotion() {
      const wasActive = activeDirection !== null;
      activeDirection = null;
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;
      if (wasActive) setStatus('已停止 · 松开即刹车');
      sendManual('stop', true);
    }

    document.addEventListener('keydown', event => {
      const direction = keyDirections[event.key.toLowerCase()];
      if (!direction) return;
      event.preventDefault();
      if (!event.repeat) beginMotion(direction);
    });
    document.addEventListener('keyup', event => {
      const direction = keyDirections[event.key.toLowerCase()];
      if (direction && direction === activeDirection) stopMotion();
    });
    document.getElementById('emergency-stop').addEventListener('click', stopMotion);
    window.addEventListener('blur', stopMotion);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stopMotion();
    });
    window.addEventListener('pagehide', stopMotion);

    camera.addEventListener('load', () => cameraError.classList.remove('visible'));
    camera.addEventListener('error', () => cameraError.classList.add('visible'));
    document.getElementById('reload-camera').addEventListener('click', () => {
      cameraError.classList.remove('visible');
      camera.src = `http://192.168.50.1:8080/?action=stream&_=${Date.now()}`;
    });
  </script>
</body>
</html>
"""


def build_state_response(state: Dict[str, object]) -> Tuple[bytes, str]:
    return build_json_response(state)


def sensor_state_from_state(state: Dict[str, object]) -> Dict[str, object]:
    robot = state.get("robot", {})
    if not isinstance(robot, dict):
        robot = {}
    settings = state.get("settings", {})
    if not isinstance(settings, dict):
        settings = {}
    return {
        "track": robot.get("track", {}),
        "last_action": robot.get("last_action", ""),
        "line_tracking": state.get("line_tracking", {}),
        "settings": settings,
        "updated_at": state.get("runtime", {}).get("updated_at") if isinstance(state.get("runtime", {}), dict) else None,
    }


def build_sensors_response(sensor_state: Dict[str, object]) -> Tuple[bytes, str]:
    return build_json_response(sensor_state)


def build_json_response(payload: Dict[str, object]) -> Tuple[bytes, str]:
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def build_control_response(payload: Dict[str, object]) -> Tuple[bytes, str]:
    return build_state_response(payload)


def build_logs_response(logs, since=0, limit=100) -> Tuple[bytes, str]:
    since_seq = int(since or 0)
    max_items = int(limit or 100)
    filtered = [entry for entry in logs if int(entry.get("seq", 0)) > since_seq]
    filtered = filtered[:max_items]
    last_seq = filtered[-1]["seq"] if filtered else since_seq
    return build_json_response({"logs": filtered, "last_seq": last_seq})


def parse_json_body(body: bytes) -> Dict[str, object]:
    if not body:
        return {}
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("JSON payload must be an object")
    return payload


def make_handler(
    state_provider: Callable[[], Dict[str, object]],
    control_handler: Optional[Callable[..., Dict[str, object]]] = None,
    settings_handler: Optional[Callable[[Dict[str, object]], Dict[str, object]]] = None,
    logs_provider: Optional[Callable[[int, int], object]] = None,
    sensor_refresh_handler: Optional[Callable[[], Dict[str, object]]] = None,
):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            parsed_path = urlparse(self.path)
            if parsed_path.path == "/state.json":
                body, content_type = build_state_response(state_provider())
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed_path.path == "/sensors.json":
                query = parse_qs(parsed_path.query)
                if query.get("refresh", ["0"])[0] == "1" and sensor_refresh_handler is not None:
                    sensor_refresh_handler()
                body, content_type = build_sensors_response(sensor_state_from_state(state_provider()))
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed_path.path == "/logs.json" and logs_provider is not None:
                query = parse_qs(parsed_path.query)
                since = int(query.get("since", ["0"])[0] or 0)
                limit = int(query.get("limit", ["100"])[0] or 100)
                body, content_type = build_logs_response(logs_provider(since, limit), since=since, limit=limit)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            page = MANUAL_HTML if parsed_path.path == "/manual" else INDEX_HTML
            body = page.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            parsed_path = urlparse(self.path)
            if parsed_path.path == "/settings" and settings_handler is not None:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = parse_json_body(self.rfile.read(length))
                    response = settings_handler(payload)
                    status = HTTPStatus.OK
                except Exception as exc:
                    response = {"ok": False, "message": str(exc)}
                    status = HTTPStatus.BAD_REQUEST
                body, content_type = build_json_response(response)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed_path.path.startswith("/control/") and control_handler is not None:
                command = parsed_path.path.rsplit("/", 1)[-1]
                length = int(self.headers.get("Content-Length", "0"))
                payload = parse_json_body(self.rfile.read(length)) if length else {}
                body, content_type = build_control_response(control_handler(command, payload))
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(HTTPStatus.NOT_FOUND, "unknown control endpoint")

    return Handler


def start_web_server(
    host: str,
    port: int,
    state_provider: Callable[[], Dict[str, object]],
    control_handler: Optional[Callable[[str], Dict[str, object]]] = None,
    settings_handler: Optional[Callable[[Dict[str, object]], Dict[str, object]]] = None,
    logs_provider: Optional[Callable[[int, int], object]] = None,
    sensor_refresh_handler: Optional[Callable[[], Dict[str, object]]] = None,
):
    server = ThreadingHTTPServer(
        (host, port),
        make_handler(
            lambda: copy.deepcopy(state_provider()),
            control_handler=control_handler,
            settings_handler=settings_handler,
            logs_provider=logs_provider,
            sensor_refresh_handler=sensor_refresh_handler,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread
