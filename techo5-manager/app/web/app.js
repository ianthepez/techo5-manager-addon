(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const els = {
    summary: $('summary'), banner: $('banner'),
    applyAll: $('apply-all'), applyNote: $('apply-note'),
    filter: $('filter'), diffOnly: $('diff-only'), count: $('count'),
    content: $('content'), toast: $('toast'),
    btnRefresh: $('btn-refresh'), btnCheck: $('btn-check'), btnUpdate: $('btn-update'),
  };
  const state = {
    data: null, busy: false, error: null,
    applyAll: false, diffOnly: false, filter: '',
  };
  let toastTimer = null;

  // ---------- small helpers
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }

  function toast(msg, isError) {
    els.toast.textContent = msg;
    els.toast.className = 'toast' + (isError ? ' error' : '');
    els.toast.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, isError ? 10000 : 7000);
  }

  async function api(path, body) {
    const opt = body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    };
    const res = await fetch(path, opt);
    let json = null;
    try { json = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok || (json && json.error)) {
      throw new Error((json && json.error) || ('Home Assistant request failed (HTTP ' + res.status + ')'));
    }
    return json;
  }

  // ---------- loading
  async function load(fresh) {
    try {
      state.data = await api('api/data' + (fresh ? '?fresh=1' : ''));
      state.error = null;
    } catch (e) {
      state.error = e.message;
    }
    render();
  }

  async function act(path, body) {
    if (state.busy) return { ok: false, error: 'Please wait, another change is still running.' };
    state.busy = true;
    document.body.classList.add('busy');
    renderButtons();
    try {
      const res = await api(path, body);
      if (res.data) state.data = res.data;
      state.error = null;
      return { ok: true, result: res.result };
    } catch (e) {
      return { ok: false, error: e.message };
    } finally {
      state.busy = false;
      document.body.classList.remove('busy');
    }
  }

  // ---------- header and banner
  function renderButtons() {
    const d = state.data;
    const pending = d && d.updates ? d.updates.pending.length : 0;
    els.btnUpdate.hidden = pending === 0;
    els.btnUpdate.textContent = 'Update all (' + pending + ')';
    els.btnUpdate.disabled = state.busy;
    els.btnCheck.disabled = state.busy;
    els.btnRefresh.disabled = state.busy;
  }

  function renderBanner() {
    if (state.error) {
      els.banner.hidden = false;
      els.banner.className = 'banner error';
      els.banner.replaceChildren(el('span', null, state.data
        ? ('Cannot refresh from Home Assistant: ' + state.error)
        : ('Cannot reach Home Assistant: ' + state.error)));
      const b = el('button', 'btn small', 'Retry');
      b.type = 'button';
      b.addEventListener('click', () => load(true));
      els.banner.append(b);
    } else {
      els.banner.hidden = true;
    }
  }

  function renderSummary() {
    const d = state.data;
    renderButtons();
    renderBanner();
    if (!d) { els.summary.textContent = ''; return; }
    const total = d.devices.length;
    const online = d.devices.filter(x => x.online).length;
    els.summary.textContent = total + (total === 1 ? ' device' : ' devices') + ' · ' + online + ' online';
  }

  // ---------- difference detection
  const EDITABLE = new Set(['switch', 'light', 'number', 'select', 'text']);

  function rowInfo(row, devices) {
    const info = { differs: false, mode: null };
    if (!EDITABLE.has(row.domain)) return info;
    const counts = new Map();
    for (const dev of devices) {
      const c = row.cells[dev.name];
      if (!c || !c.available) continue;
      let s = String(c.state);
      if (s === 'unknown' || s === '') continue;
      counts.set(s, (counts.get(s) || 0) + 1);
    }
    if (counts.size > 1) {
      info.differs = true;
      let best = -1;
      for (const [v, n] of counts) { if (n > best) { best = n; info.mode = v; } }
    }
    return info;
  }

  // ---------- controls
  function makeSwitch(checked, label, onChange) {
    const lab = el('label', 'switch');
    const inp = document.createElement('input');
    inp.type = 'checkbox';
    inp.checked = checked;
    inp.setAttribute('aria-label', label);
    inp.addEventListener('change', () => onChange(inp.checked ? 'on' : 'off'));
    lab.append(inp, el('span', 'slider'));
    return lab;
  }

  function buildControl(dev, row, cell, info) {
    const td = el('td', 'cell');
    if (!cell) {
      const s = el('span', 'dash', '–');
      s.title = 'This device does not have this setting';
      td.append(s);
      return td;
    }
    if (!cell.available || cell.state === 'unavailable' || cell.state === undefined || cell.state === null) {
      td.append(el('span', 'offcell', 'offline'));
      return td;
    }
    const eid = cell.entity_id;
    const set = (value) => onSet(eid, value, row, dev);
    const aria = dev.name + ': ' + row.label;

    switch (row.domain) {
      case 'switch':
      case 'light': {
        if (cell.state !== 'on' && cell.state !== 'off') {
          td.append(el('span', 'offcell', String(cell.state)));
          break;
        }
        td.append(makeSwitch(cell.state === 'on', aria, set));
        break;
      }
      case 'number': {
        const inp = document.createElement('input');
        inp.type = 'number';
        inp.className = 'num';
        inp.setAttribute('aria-label', aria);
        if (cell.min !== undefined) inp.min = cell.min;
        if (cell.max !== undefined) inp.max = cell.max;
        inp.step = cell.step !== undefined ? cell.step : 'any';
        inp.value = cell.state;
        inp.addEventListener('change', () => {
          if (inp.value === '' || inp.value === null) { inp.value = cell.state; return; }
          set(inp.value);
        });
        td.append(inp);
        if (cell.unit_of_measurement) td.append(el('span', 'unit', ' ' + cell.unit_of_measurement));
        break;
      }
      case 'select': {
        const sel = document.createElement('select');
        sel.setAttribute('aria-label', aria);
        const opts = Array.isArray(cell.options) ? cell.options.map(String) : [];
        if (!opts.includes(String(cell.state))) {
          sel.add(new Option(String(cell.state), String(cell.state), true, true));
        }
        for (const o of opts) {
          sel.add(new Option(o, o, false, o === String(cell.state)));
        }
        sel.value = String(cell.state);
        sel.addEventListener('change', () => set(sel.value));
        td.append(sel);
        break;
      }
      case 'text': {
        const inp = document.createElement('input');
        inp.type = 'text';
        inp.className = 'txt';
        inp.setAttribute('aria-label', aria);
        inp.value = cell.state;
        inp.addEventListener('change', () => set(inp.value));
        td.append(inp);
        break;
      }
      case 'button': {
        const b = el('button', 'btn small', 'Press');
        b.type = 'button';
        b.setAttribute('aria-label', aria);
        b.addEventListener('click', () => set('press'));
        td.append(b);
        break;
      }
      case 'update': {
        const wrap = el('span', 'upd');
        const cur = cell.installed_version || (cell.state === 'on' ? 'update available' : String(cell.state));
        const v = el('span', 'val', cur);
        wrap.append(v);
        if (cell.state === 'on') {
          const b = el('button', 'btn small primary', 'Install');
          b.type = 'button';
          b.title = cell.latest_version ? ('Install version ' + cell.latest_version) : 'Install the update';
          b.addEventListener('click', () => {
            if (confirm('Install the update on ' + dev.name + '? It restarts, so voice and audio stop for about a minute.')) {
              set('install');
            }
          });
          wrap.append(b);
        } else if (cell.latest_version) {
          wrap.title = 'Latest version: ' + cell.latest_version;
        }
        td.append(wrap);
        break;
      }
      default: {
        let text = String(cell.state);
        if (text === 'unknown' || text === '') text = '—';
        if (cell.unit_of_measurement && text !== '—') text += ' ' + cell.unit_of_measurement;
        const s = el('span', 'val', text);
        s.title = text;
        td.append(s);
      }
    }

    if (info.differs && cell.available && String(cell.state) !== info.mode) {
      td.classList.add('differs');
      td.title = 'Differs from most devices (' + info.mode + ')';
    }
    return td;
  }

  // ---------- actions
  async function onSet(entityId, value, row, dev) {
    const r = await act('api/set', { entity_id: entityId, value: value, apply_all: state.applyAll });
    if (!r.ok) {
      toast(r.error, true);
      await load();
      return;
    }
    render();
    const res = r.result;
    let msg;
    if (res.updated.length > 1) {
      msg = 'Set ' + row.label + ' on ' + res.updated.length + ' devices: ' + res.updated.join(', ');
    } else if (state.applyAll && row.copy) {
      msg = 'Set ' + row.label + ' on ' + dev.name + '. The other devices already had this value or do not have it.';
    } else {
      msg = 'Set ' + row.label + ' on ' + dev.name + ' to ' + res.value + '.';
    }
    if (res.skipped.length) msg += ' Skipped: ' + res.skipped.join(', ') + '.';
    toast(msg);
  }

  async function copyAll(devName) {
    if (!confirm('Copy every copyable setting from ' + devName + ' to all the other devices?\n\n' +
      'Settings marked "device only" (mute, screen, LED ring, Bluetooth, SSH, setup page and others) are never copied.')) {
      return;
    }
    const r = await act('api/copy_all', { device: devName });
    if (!r.ok) {
      toast(r.error, true);
      await load();
      return;
    }
    render();
    const x = r.result;
    let msg = 'Copied ' + x.settings + ' settings from ' + devName + ' (' + x.copied + ' values changed';
    if (x.skipped) msg += ', ' + x.skipped + ' skipped';
    msg += ').';
    if (x.errors && x.errors.length) msg += ' Errors: ' + x.errors.slice(0, 3).join('; ') + '.';
    toast(msg, Boolean(x.errors && x.errors.length));
  }

  async function checkAll() {
    const r = await act('api/check_updates', {});
    if (!r.ok) {
      toast(r.error, true);
      await load();
      return;
    }
    render();
    toast('Asked ' + r.result.checked + ' device' + (r.result.checked === 1 ? '' : 's') + ' to check for updates. Updates show up here in a moment.');
  }

  async function updateAll() {
    const pending = state.data && state.data.updates ? state.data.updates.pending : [];
    if (!pending.length) return;
    const names = pending.map(p => p.device + (p.latest ? ' → ' + p.latest : '')).join(', ');
    if (!confirm('Install firmware updates on ' + pending.length + ' device' + (pending.length === 1 ? '' : 's') + '?\n' +
      names + '\n\nThey start 3 seconds apart. Each device restarts, so voice and audio stop on it for about a minute.')) {
      return;
    }
    const r = await act('api/update_all', {});
    if (!r.ok) {
      toast(r.error, true);
      await load();
      return;
    }
    render();
    const x = r.result;
    if (x.errors && x.errors.length) {
      toast('Updates started on ' + (x.started.join(', ') || 'no device') + '. Errors: ' + x.errors.join('; ') + '.', true);
    } else {
      toast('Updates started on ' + x.started.length + ' device' + (x.started.length === 1 ? '' : 's') + ': ' + x.started.join(', ') + '.');
    }
  }

  // ---------- rendering
  function render() {
    renderSummary();
    const d = state.data;
    if (!d) {
      els.count.textContent = '';
      els.content.replaceChildren(el('div', 'loading', state.error ? 'No data from Home Assistant yet.' : 'Loading…'));
      return;
    }
    els.applyNote.hidden = !state.applyAll;

    const devices = d.devices;
    const nodes = [];
    if (!devices.length) {
      nodes.push(el('div', 'empty',
        'No TECHO5 devices found in Home Assistant. Add at least one TECHO5 device with the ESPHome integration, then press Refresh.'));
      els.count.textContent = '';
      els.content.replaceChildren(...nodes);
      return;
    }

    // Device cards with "copy to others"
    const cards = el('div', 'devcards');
    for (const dev of devices) {
      const card = el('div', 'devcard');
      const dot = el('span', 'dot ' + (dev.online ? 'on' : 'off'));
      dot.title = dev.online ? 'Online' : 'Offline';
      card.append(dot, el('span', 'nm', dev.name));
      card.append(el('span', 'st', dev.online ? 'online' : 'offline'));
      if (dev.online) {
        const b = el('button', 'btn small', 'Copy to others');
        b.type = 'button';
        b.title = 'Copy every copyable setting from ' + dev.name + ' to the other devices';
        b.addEventListener('click', () => copyAll(dev.name));
        card.append(b);
      }
      cards.append(card);
    }
    if (state.diffOnly) cards.append(el('span', 'difflegend', 'Highlighted cells differ from most devices.'));
    nodes.push(cards);

    const filter = state.filter.toLowerCase();
    let total = 0, shown = 0;
    for (const section of d.sections) {
      const visible = [];
      for (const row of section.rows) {
        total += 1;
        if (filter && !(row.label.toLowerCase().includes(filter) || section.title.toLowerCase().includes(filter) || row.key.toLowerCase().includes(filter))) continue;
        const info = rowInfo(row, devices);
        if (state.diffOnly && !info.differs) continue;
        visible.push({ row, info });
        shown += 1;
      }
      if (!visible.length) continue;
      nodes.push(buildSection(section, visible, devices));
    }

    if (!shown) {
      nodes.push(el('div', 'empty', state.diffOnly && !filter
        ? 'No differences between devices: every editable setting matches (or no device is online).'
        : 'No settings match the filter.'));
    }
    els.count.textContent = shown + ' of ' + total + ' settings';

    const scrollY = window.scrollY;
    els.content.replaceChildren(...nodes);
    window.scrollTo(0, scrollY);
  }

  function buildSection(section, visible, devices) {
    const sec = el('section', 'sec');
    sec.append(el('h2', null, section.title));
    if (section.note) sec.append(el('p', 'secnote', section.note));

    const wrap = el('div', 'tablewrap');
    const table = el('table');
    const thead = document.createElement('thead');
    const hr = document.createElement('tr');
    const th0 = el('th', 'setting', 'Setting');
    th0.scope = 'col';
    hr.append(th0);
    for (const dev of devices) {
      const th = el('th', null, dev.name);
      th.scope = 'col';
      th.title = dev.name + (dev.online ? ' (online)' : ' (offline)');
      hr.append(th);
    }
    thead.append(hr);
    table.append(thead);

    const tbody = document.createElement('tbody');
    for (const { row, info } of visible) {
      const tr = document.createElement('tr');
      const th = el('th', 'setting');
      th.scope = 'row';
      const lab = el('span', 'label', row.label);
      th.append(lab);
      if (!row.copy && !/this device only/i.test(row.label)) {
        const tag = el('span', 'tag', 'device only');
        tag.title = 'This setting stays on one device and is never copied to other devices';
        th.append(tag);
      }
      if (info.differs) {
        const m = el('span', 'diffmark', '≠');
        m.title = 'Devices do not all match';
        th.append(m);
      }
      tr.append(th);
      for (const dev of devices) {
        tr.append(buildControl(dev, row, row.cells[dev.name], info));
      }
      tbody.append(tr);
    }
    table.append(tbody);
    wrap.append(table);
    sec.append(wrap);
    return sec;
  }

  // ---------- wiring
  els.applyAll.addEventListener('change', () => {
    state.applyAll = els.applyAll.checked;
    els.applyNote.hidden = !state.applyAll;
  });
  els.filter.addEventListener('input', () => {
    state.filter = els.filter.value.trim();
    render();
  });
  els.diffOnly.addEventListener('change', () => {
    state.diffOnly = els.diffOnly.checked;
    render();
  });
  els.btnRefresh.addEventListener('click', () => load(true));
  els.btnCheck.addEventListener('click', checkAll);
  els.btnUpdate.addEventListener('click', updateAll);

  // Auto refresh, but never while the user is typing in the table or the filter.
  setInterval(() => {
    if (document.hidden || state.busy) return;
    const ae = document.activeElement;
    if (ae && els.content.contains(ae) && /^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName)) return;
    load(false);
  }, 20000);

  load(false);
})();
