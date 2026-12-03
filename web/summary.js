'use strict';
// Coordinator summary of help requests and flood reports. The key stays in memory only.
const $ = id => document.getElementById(id);
const SVG = 'http://www.w3.org/2000/svg';
const STATUS = {received: 'รอรับเรื่อง', accepted: 'กำลังดำเนินการ', closed: 'ปิดเคสแล้ว'};
const NEEDS = {evacuation: 'ออกจากพื้นที่', supplies: 'อาหาร น้ำ หรือของจำเป็น',
  medical: 'ความช่วยเหลือทางการแพทย์', other: 'อื่น ๆ'};
const SEVERITY = {low: 'ทั่วไป', medium: 'ควรตรวจสอบ', high: 'เร่งด่วน'};
let token = '';
let data = null;

const when = value => value ? new Date(value).toLocaleString('th-TH', {timeZone: 'Asia/Bangkok',
  dateStyle: 'medium', timeStyle: 'short'}) : '—';

function duration(minutes) {
  if (minutes === null || minutes === undefined) return '—';
  if (minutes < 60) return Math.round(minutes) + ' นาที';
  if (minutes < 48 * 60) return (minutes / 60).toFixed(1) + ' ชม.';
  return (minutes / 1440).toFixed(1) + ' วัน';
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function stat(parent, value, label, alert) {
  const box = el('div', null, 'stat' + (alert ? ' alert' : ''));
  box.append(el('b', value), el('span', label));
  parent.append(box);
}

function bars(parent, counts, names, classFor) {
  parent.replaceChildren();
  const max = Math.max(1, ...Object.values(counts));
  for (const [key, count] of Object.entries(counts)) {
    const row = el('div', null, 'bar ' + (classFor ? classFor(key) : ''));
    const track = el('div');
    const fill = el('i');
    fill.style.width = (count / max * 100) + '%';
    track.append(fill);
    row.append(el('span', names[key] || key), track, el('output', count));
    parent.append(row);
  }
}

function svg(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function dailyChart(days) {
  const width = 720, height = 220, pad = {left: 30, right: 8, top: 10, bottom: 34};
  const max = Math.max(1, ...days.flatMap(d => [d.help, d.floods]));
  const chart = svg('svg', {viewBox: `0 0 ${width} ${height}`, role: 'img',
    'aria-label': 'จำนวนคำขอความช่วยเหลือและรายงานจุดน้ำท่วมต่อวัน'});
  const inner = height - pad.top - pad.bottom;
  const slot = (width - pad.left - pad.right) / days.length;
  const barWidth = Math.min(22, slot / 2 - 3);
  for (const tick of [0, Math.ceil(max / 2), max]) {
    const y = pad.top + inner - tick / max * inner;
    chart.append(svg('line', {x1: pad.left, x2: width - pad.right, y1: y, y2: y, stroke: 'var(--line)'}));
    const label = svg('text', {x: pad.left - 6, y: y + 4, 'text-anchor': 'end'});
    label.textContent = tick;
    chart.append(label);
  }
  days.forEach((day, i) => {
    const center = pad.left + slot * i + slot / 2;
    [['help', 'var(--accent)', -1], ['floods', 'var(--warn)', 1]].forEach(([key, colour, side]) => {
      const h = day[key] / max * inner;
      const rect = svg('rect', {x: side < 0 ? center - barWidth - 1 : center + 1, y: pad.top + inner - h,
        width: barWidth, height: Math.max(h, day[key] ? 1 : 0), rx: 3, fill: colour});
      const title = svg('title', {});
      title.textContent = `${day.date}: ${key === 'help' ? 'คำขอ' : 'รายงาน'} ${day[key]}`;
      rect.append(title);
      chart.append(rect);
    });
    const label = svg('text', {x: center, y: height - 12, 'text-anchor': 'middle'});
    label.textContent = new Date(day.date + 'T00:00:00+07:00').toLocaleDateString('th-TH',
      {timeZone: 'Asia/Bangkok', day: 'numeric', month: 'short'});
    chart.append(label);
  });
  $('dailyChart').replaceChildren(chart);
}

function cells(row, values) {
  for (const value of values) {
    const td = row.insertCell();
    if (value instanceof Node) td.append(value);
    else td.textContent = value === '' || value === null || value === undefined ? '—' : value;
  }
}

function helpTable() {
  const filter = $('helpFilter').value;
  const body = $('helpRows');
  body.replaceChildren();
  const rows = data.help.requests.filter(r => !filter || r.status === filter);
  for (const r of rows) {
    const tr = body.insertRow();
    if (r.status === 'closed') tr.className = 'muted';
    cells(tr, [when(r.created_at), el('span', STATUS[r.status], 'tag ' + r.status), NEEDS[r.need] || r.need,
      r.people, r.landmark, r.details, r.contact, r.assignee, r.outcome]);
  }
  if (!rows.length) cells(body.insertRow(), ['ไม่มีคำขอในช่วงนี้']);
  return rows;
}

function floodRows() {
  const filter = $('floodFilter').value;
  return data.floods.reports.filter(r => filter === 'all' || (filter === 'hidden') === Boolean(r.hidden_at));
}

function floodTable() {
  const body = $('floodRows');
  body.replaceChildren();
  const rows = floodRows();
  for (const r of rows) {
    const tr = body.insertRow();
    if (r.hidden_at) tr.className = 'muted';
    let photo = 'ซ่อนอยู่';
    if (!r.hidden_at) {
      photo = el('a', 'เปิดรูป');
      photo.href = '/api/reports/' + r.id + '/photo';
      photo.target = '_blank';
      photo.rel = 'noopener';
    }
    cells(tr, [when(r.created_at), el('span', SEVERITY[r.severity] || r.severity, 'tag ' + r.severity),
      r.location, r.description, r.reporter, r.confirmed_at ? when(r.confirmed_at) : 'ยังไม่ยืนยัน',
      r.hidden_at ? 'ซ่อนเมื่อ ' + when(r.hidden_at) : 'แสดงต่อสาธารณะ', photo]);
  }
  if (!rows.length) cells(body.insertRow(), ['ไม่มีรายงานในช่วงนี้']);
}

function render() {
  const help = data.help;
  const helpStats = $('helpStats');
  helpStats.replaceChildren();
  stat(helpStats, help.total, 'คำขอทั้งหมด');
  stat(helpStats, help.by_status.received, 'รอรับเรื่อง' +
    (help.longest_waiting_minutes !== null ? ` · รอนานสุด ${duration(help.longest_waiting_minutes)}` : ''),
    help.by_status.received > 0);
  stat(helpStats, help.by_status.accepted, 'กำลังดำเนินการ');
  stat(helpStats, help.by_status.closed, 'ปิดเคสแล้ว');
  stat(helpStats, help.people_open, `คนที่ยังรอความช่วยเหลือ (จากทั้งหมด ${help.people_total})`);
  stat(helpStats, duration(help.median_minutes_to_accept), 'เวลารับเรื่อง (ค่ากลาง)');
  stat(helpStats, duration(help.median_minutes_to_close), 'เวลาจนปิดเคส (ค่ากลาง)');
  bars($('needBars'), help.by_need, NEEDS);

  const floods = data.floods;
  const floodStats = $('floodStats');
  floodStats.replaceChildren();
  stat(floodStats, floods.total, 'รายงานทั้งหมด');
  stat(floodStats, floods.public, 'แสดงต่อสาธารณะ');
  stat(floodStats, floods.hidden, 'ถูกซ่อน');
  stat(floodStats, floods.confirmed, 'ทีมยืนยันแล้ว');
  stat(floodStats, floods.with_location, 'มีพิกัด');
  stat(floodStats, floods.by_severity.high, 'ระดับเร่งด่วน', floods.by_severity.high > 0);
  bars($('severityBars'), floods.by_severity, SEVERITY, key => key);

  dailyChart(data.daily);
  helpTable();
  floodTable();
}

async function load() {
  $('reload').disabled = true;
  $('status').textContent = 'กำลังโหลด…';
  try {
    const response = await fetch('/api/summary?days=' + $('period').value,
      {headers: {Authorization: 'Bearer ' + token}, cache: 'no-store'});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || response.status);
    data = result;
    $('login').hidden = true;
    $('content').hidden = false;
    render();
    $('status').textContent = 'ข้อมูล ณ ' + when(data.generated_at);
  } catch (error) {
    const message = 'โหลดสรุปไม่ได้ · ' + error.message;
    if (data) $('status').textContent = message;
    else $('login').append(el('p', message, 'notice'));
  } finally {
    $('reload').disabled = false;
  }
}

function csv(name, fields, rows) {
  const quote = value => {
    const text = value === null || value === undefined ? '' : String(value);
    const safe = typeof value === 'string' && /^[=+\-@\t\r]/.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const lines = [fields.join(','), ...rows.map(row => fields.map(f => quote(row[f])).join(','))];
  const url = URL.createObjectURL(new Blob(['﻿' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8'}));
  const link = el('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

if (typeof document !== 'undefined' && $('login')) {
  $('login').onsubmit = event => {
    event.preventDefault();
    token = $('key').value;
    for (const old of $('login').querySelectorAll('.notice')) old.remove();
    load();
  };
  $('reload').onclick = load;
  $('period').onchange = load;
  $('print').onclick = () => window.print();
  $('helpFilter').onchange = helpTable;
  $('floodFilter').onchange = floodTable;
  $('helpCsv').onclick = () => csv('floodlens-help-requests.csv',
    ['created_at', 'status', 'need', 'people', 'landmark', 'details', 'contact', 'latitude', 'longitude',
      'accepted_at', 'assignee', 'closed_at', 'outcome'], helpTable());
  $('floodCsv').onclick = () => csv('floodlens-flood-reports.csv',
    ['created_at', 'severity', 'location', 'description', 'reporter', 'latitude', 'longitude',
      'confirmed_at', 'hidden_at', 'id'], floodRows());
}

if (typeof module !== 'undefined') module.exports = {duration};
