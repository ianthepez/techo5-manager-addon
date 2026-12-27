#!/usr/bin/env python3
"""TECHO5 Manager: Home Assistant add-on backend.

Reads every TECHO5 device from Home Assistant (ESPHome integration) and shows its settings in
one table. Writes go to Home Assistant services, the same ones the ESPHome device pages use.

Inside the add-on it talks to Home Assistant through the Supervisor proxy with SUPERVISOR_TOKEN.
For local testing outside Home Assistant, set HA_URL and HA_TOKEN.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import SECTIONS  # noqa: E402

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
PORT = int(os.environ.get('PORT', '8099'))


def read_container_env(name):
    """Read a variable from the S6 overlay container environment.

    S6 starts the CMD with a minimal environment. The container variables, such as
    SUPERVISOR_TOKEN, are stored in files and are loaded by with-contenv.
    """
    for folder in ('/run/s6/container_environment', '/var/run/s6/container_environment'):
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                return f.read().strip()
        except OSError:
            pass
    return ''


SUPERVISOR_TOKEN = (os.environ.get('SUPERVISOR_TOKEN', '').strip()
                    or os.environ.get('HASSIO_TOKEN', '').strip()
                    or read_container_env('SUPERVISOR_TOKEN')
                    or read_container_env('HASSIO_TOKEN'))
HA_URL = os.environ.get('HA_URL', '').strip()
HA_TOKEN = os.environ.get('HA_TOKEN', '').strip()

MAC = re.compile(r'^([0-9a-f]{2}:){5}[0-9a-f]{2}[-/]', re.I)
ATTR_KEYS = ('options', 'min', 'max', 'step', 'unit_of_measurement',
             'installed_version', 'latest_version', 'friendly_name')

# Which settings may be copied to the other devices.
COPY = {}
for _title, _icon, _note, _rows in SECTIONS:
    for _key, _label, _copy in _rows:
        COPY[_key] = bool(_copy)


class HAError(Exception):
    """Something Home Assistant refused or could not answer. The text is shown to the user."""


# ---------------------------------------------------------------------------------------------------
# Home Assistant connection
def endpoints(which):
    """('rest', url) or ('ws', url, token) for Home Assistant."""
    if SUPERVISOR_TOKEN:
        if which == 'rest':
            return 'http://supervisor/core/api', SUPERVISOR_TOKEN
        return 'ws://supervisor/core/websocket', SUPERVISOR_TOKEN
    if not HA_URL or not HA_TOKEN:
        raise HAError('No Home Assistant access. Run this as an add-on with the Home Assistant API, '
                      'or set HA_URL and HA_TOKEN.')
    raw = HA_URL if '://' in HA_URL else 'http://' + HA_URL
    p = urllib.parse.urlparse(raw)
    base = '%s://%s%s' % (p.scheme, p.netloc, p.path.rstrip('/'))
    if which == 'rest':
        return base + '/api', HA_TOKEN
    return ('wss' if p.scheme == 'https' else 'ws') + '://%s%s/api/websocket' % (p.netloc, p.path.rstrip('/')), HA_TOKEN


def rest(method, path, body=None, timeout=30):
    api, token = endpoints('rest')
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(api + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw.decode('utf-8')) if raw else None
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode('utf-8', 'replace')[:300]
        except Exception:
            detail = ''
        raise HAError('Home Assistant answered HTTP %d for %s %s. %s' % (e.code, method, path, detail))
    except OSError as e:
        raise HAError('Cannot reach Home Assistant (%s). Run as an add-on with the Home Assistant API on.' % e)


class HAWebSocket:
    """A small WebSocket client (RFC 6455), enough for Home Assistant's WebSocket API."""

    def __init__(self, url, token, timeout=30):
        u = urllib.parse.urlparse(url)
        port = u.port or (443 if u.scheme == 'wss' else 80)
        try:
            sock = socket.create_connection((u.hostname, port), timeout=timeout)
            if u.scheme == 'wss':
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        except (OSError, ssl.SSLError) as e:
            raise HAError("Can't reach Home Assistant at %s:%d (%s)" % (u.hostname, port, e))
        self.sock = sock
        self.rfile = sock.makefile('rb')
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        sock.sendall(('GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      'Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n'
                      % (u.path or '/', u.netloc, key)).encode())
        status = self.rfile.readline().decode('latin-1').strip()
        headers = {}
        while True:
            line = self.rfile.readline().decode('latin-1').strip()
            if not line:
                break
            k, _, v = line.partition(':')
            headers[k.strip().lower()] = v.strip()
        if ' 101 ' not in status:
            raise HAError('Home Assistant did not accept the WebSocket connection (%s)' % status)
        want = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        if headers.get('sec-websocket-accept') != want:
            raise HAError('The server is not a WebSocket server')
        self.n = 0
        first = json.loads(self.recv())
        if first.get('type') != 'auth_required':
            raise HAError('Unexpected answer from Home Assistant: ' + str(first.get('type', '?')))
        self.send(json.dumps({'type': 'auth', 'access_token': token}))
        answer = json.loads(self.recv())
        if answer.get('type') != 'auth_ok':
            raise HAError('Home Assistant refused the token.')

    def _send(self, opcode, payload):
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack('>H', n)
        else:
            head += bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = secrets.token_bytes(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send(self, text):
        self._send(1, text.encode('utf-8'))

    def _read(self, n):
        data = self.rfile.read(n)
        if len(data) != n:
            raise HAError('Home Assistant closed the connection')
        return data

    def recv(self):
        text = b''
        while True:
            b0, b1 = self._read(2)
            opcode, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            payload = self._read(n)  # the server does not mask
            if opcode == 8:
                raise HAError('Home Assistant closed the connection')
            if opcode == 9:
                self._send(10, payload)
            elif opcode in (0, 1):
                text += payload
                if b0 & 0x80:
                    return text.decode('utf-8')

    def call(self, msg_type, **fields):
        self.n += 1
        self.send(json.dumps(dict(fields, id=self.n, type=msg_type)))
        while True:
            r = json.loads(self.recv())
            if r.get('id') == self.n:
                if not r.get('success'):
                    raise HAError('%s failed: %s' % (msg_type, (r.get('error') or {}).get('message', r)))
                return r.get('result')

    def close(self):
        try:
            self._send(8, b'')
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------------------------------
# Devices and entities
def is_techo5(dev):
    return dev.get('manufacturer') == 'TECHO5' or 'TECHO5' in (dev.get('model') or '')


def short_name(name):
    word = re.split(r"[\s']+", name.strip())[0] or name
    return word[:8]


def make_shorts(names):
    shorts = [short_name(n) for n in names]
    return {n: (n.split()[-1][:8] if shorts.count(s) > 1 else s) for n, s in zip(names, shorts)}


def find_devices(devices, entities):
    """The TECHO5 devices, and a table of key -> {device name: entity id}.

    ESPHome's own devices only. Sub-devices, such as the microphone and assistant, are folded
    into the main device they belong to. Same rules as TECHO5's tools/ha/echo_settings.py.
    """
    t5 = {d['id']: d for d in devices
          if is_techo5(d) and all(i[0] == 'esphome' for i in d.get('identifiers') or [])}

    def root(dev_id):
        seen = set()
        while t5[dev_id].get('via_device_id') in t5 and dev_id not in seen:
            seen.add(dev_id)
            dev_id = t5[dev_id]['via_device_id']
        return dev_id

    names, used = {}, set()
    tops = sorted((d for d in t5.values() if root(d['id']) == d['id'] and not d.get('disabled_by')),
                  key=lambda d: (d.get('name_by_user') or d.get('name') or '').lower())
    for d in tops:
        name = d.get('name_by_user') or d.get('name') or d['id'][:8]
        base, i = name, 2
        while name in used:
            name, i = '%s (%d)' % (base, i), i + 1
        used.add(name)
        names[d['id']] = name
    panels = {names[d['id']] for d in tops if 'Panel' in (d.get('model') or '')}
    table = {}
    for e in entities:
        if e.get('disabled_by') or e.get('device_id') not in t5 or not e.get('unique_id'):
            continue
        r = root(e['device_id'])
        if r in names:
            table.setdefault(MAC.sub('', e['unique_id']), {})[names[r]] = e['entity_id']
    return sorted(names.values(), key=str.lower), panels, table


REG_LOCK = threading.Lock()
REG = {'t': 0.0, 'data': None}


def registry(force=False):
    """Device names and the key -> entity table. Cached for 60 seconds."""
    with REG_LOCK:
        if not force and REG['data'] and time.time() - REG['t'] < 60:
            return REG['data']
        ws_url, token = endpoints('ws')
        ws = HAWebSocket(ws_url, token)
        try:
            devices = ws.call('config/device_registry/list')
            entities = ws.call('config/entity_registry/list')
        finally:
            ws.close()
        names, panels, table = find_devices(devices, entities)
        data = {'names': names, 'shorts': make_shorts(names), 'panels': panels, 'table': table}
        REG.update(t=time.time(), data=data)
        return data


def fetch_states():
    states = rest('GET', '/states') or []
    return {s['entity_id']: s for s in states if isinstance(s, dict) and 'entity_id' in s}


def device_online(reg, states):
    """{device name: True if the device is online}.

    A device is online when at least half of its entities are available. A few entities, such as
    the Assistant and Finished speaking detection selects, stay available in Home Assistant while
    the device is off, so one available entity does not mean the device is online.
    """
    online = {}
    for d in reg['names']:
        total = avail = 0
        for m in reg['table'].values():
            e = m.get(d)
            if not e:
                continue
            total += 1
            st = states.get(e)
            if st and st.get('state') != 'unavailable':
                avail += 1
        online[d] = avail > 0 and avail * 2 >= total
    return online


def make_cell(eid, states):
    st = states.get(eid)
    if not st:
        return {'entity_id': eid, 'state': 'unavailable', 'available': False}
    attrs = st.get('attributes') or {}
    cell = {'entity_id': eid, 'state': st.get('state'), 'available': st.get('state') != 'unavailable'}
    for k in ATTR_KEYS:
        if attrs.get(k) is not None:
            cell[k] = attrs[k]
    return cell


def snapshot(force=False):
    reg = registry(force)
    states = fetch_states()
    names, table = reg['names'], reg['table']

    online = device_online(reg, states)

    sections = []
    for title, icon, note, rows in SECTIONS:
        out_rows = []
        for key, label, copy in rows:
            m = table.get(key)
            if not m:
                continue
            cells = {}
            for d in names:
                if d in m:
                    cell = make_cell(m[d], states)
                    if not online[d]:
                        cell['available'] = False  # the whole device is offline
                    cells[d] = cell
            if not cells:
                continue
            domain = next(iter(cells.values()))['entity_id'].split('.', 1)[0]
            out_rows.append({'key': key, 'label': label, 'copy': bool(copy), 'domain': domain,
                             'cells': cells})
        if out_rows:
            sections.append({'title': title, 'icon': icon, 'note': note or '', 'rows': out_rows})

    pending = []
    um = table.get('0/update/Firmware', {})
    for d in names:
        e = um.get(d)
        st = states.get(e) if e else None
        if st and st.get('state') == 'on':
            a = st.get('attributes') or {}
            pending.append({'device': d, 'entity_id': e, 'installed': a.get('installed_version'),
                            'latest': a.get('latest_version')})

    return {
        'time': time.time(),
        'devices': [{'name': d, 'short': reg['shorts'][d], 'panel': d in reg['panels'],
                     'online': online[d]} for d in names],
        'sections': sections,
        'updates': {'pending': pending},
    }


# ---------------------------------------------------------------------------------------------------
# Changing settings
def call_service(domain, service, data):
    try:
        return rest('POST', '/services/%s/%s' % (domain, service), data)
    except HAError as e:
        raise HAError('Home Assistant could not run %s.%s (%s)' % (domain, service, e))


def service_for(domain, value):
    """(service domain, service, extra data) for a value on an entity domain."""
    if domain in ('switch', 'light'):
        if value not in ('on', 'off'):
            raise HAError('A switch value must be on or off.')
        return domain, 'turn_' + value, {}
    if domain == 'number':
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise HAError('Enter a number.')
        return 'number', 'set_value', {'value': v}
    if domain == 'select':
        if value is None or str(value) == '':
            raise HAError('Pick an option.')
        return 'select', 'select_option', {'option': str(value)}
    if domain == 'text':
        return 'text', 'set_value', {'value': '' if value is None else str(value)}
    if domain == 'button':
        return 'button', 'press', {}
    if domain == 'update':
        return 'update', 'install', {}
    raise HAError('This setting is read-only here.')


def state_text(domain, value, extra):
    if domain == 'number':
        v = extra.get('value')
        return ('%g' % v) if isinstance(v, (int, float)) else str(value)
    return str(value)


def find_key(table, entity_id):
    for key, m in table.items():
        for dev, e in m.items():
            if e == entity_id:
                return key, dev
    return None


def apply_value(entity_id, value, apply_all, states=None, reg=None):
    """Set one entity. With apply_all, copy the value to the same setting on the other devices."""
    reg = reg or registry()
    if states is None:
        states = fetch_states()
    names, table = reg['names'], reg['table']
    found = find_key(table, entity_id)
    if not found:
        raise HAError('That entity is not a TECHO5 setting known to this add-on.')
    key, src_dev = found
    domain = entity_id.split('.', 1)[0]
    svc_dom, svc, extra = service_for(domain, value)

    go = {entity_id: src_dev}
    skipped = []
    if apply_all and COPY.get(key, False):
        online = device_online(reg, states)
        for d in names:
            if d == src_dev:
                continue
            e = table[key].get(d)
            if not e:
                continue
            if not online.get(d, False):
                skipped.append('%s (offline)' % d)
                continue
            st = states.get(e)
            s = st.get('state') if st else None
            if s in (None, 'unavailable'):
                skipped.append('%s (offline)' % d)
                continue
            if s == 'unknown' and domain != 'text':
                skipped.append('%s (unknown)' % d)
                continue
            a = (st or {}).get('attributes') or {}
            if domain in ('switch', 'light'):
                if s == str(value):
                    continue
            elif domain == 'number':
                v = extra['value']
                lo, hi = a.get('min'), a.get('max')
                if (lo is not None and v < float(lo)) or (hi is not None and v > float(hi)):
                    skipped.append('%s (out of range)' % d)
                    continue
                try:
                    if abs(float(s) - v) < 1e-9:
                        continue
                except (TypeError, ValueError):
                    pass
            elif domain == 'select':
                opts = [str(o) for o in (a.get('options') or [])]
                if str(value) not in opts:
                    skipped.append('%s (has no option "%s")' % (d, value))
                    continue
                if s == str(value):
                    continue
            elif domain == 'text':
                if s == str(value):
                    continue
            else:
                continue
            go[e] = d

    data = {'entity_id': list(go.keys())}
    data.update(extra)
    call_service(svc_dom, svc, data)

    new_state = state_text(domain, value, extra)
    for e in go:
        if e in states:
            states[e] = dict(states[e], state=new_state)
    return {'updated': [go[e] for e in go], 'skipped': skipped, 'value': new_state}


def copy_all_from(source):
    """Copy every copyable setting from one device to the other devices."""
    reg = registry()
    if source not in reg['names']:
        raise HAError('Unknown device: ' + str(source))
    states = fetch_states()
    settings = copies = skipped = 0
    errors = []
    for _title, _icon, _note, rows in SECTIONS:
        for key, label, copy in rows:
            if not copy:
                continue
            e = reg['table'].get(key, {}).get(source)
            if not e:
                continue
            st = states.get(e)
            if not st or st.get('state') in (None, 'unavailable', 'unknown'):
                continue
            if e.split('.', 1)[0] not in ('switch', 'light', 'number', 'select', 'text'):
                continue
            try:
                r = apply_value(e, st.get('state'), True, states=states, reg=reg)
            except HAError as err:
                errors.append('%s: %s' % (label, err))
                continue
            settings += 1
            copies += len(r['updated']) - 1
            skipped += len(r['skipped'])
    return {'source': source, 'settings': settings, 'copied': copies, 'skipped': skipped,
            'errors': errors}


def check_updates():
    reg = registry()
    states = fetch_states()
    targets = []
    for d in reg['names']:
        e = reg['table'].get('0/button/Check for updates', {}).get(d)
        st = states.get(e) if e else None
        if st and st.get('state') != 'unavailable':
            targets.append(e)
    if targets:
        call_service('button', 'press', {'entity_id': targets})
    return {'checked': len(targets)}


def update_all():
    reg = registry()
    states = fetch_states()
    pending = []
    for d in reg['names']:
        e = reg['table'].get('0/update/Firmware', {}).get(d)
        st = states.get(e) if e else None
        if st and st.get('state') == 'on':
            pending.append((d, e))
    started, errors = [], []
    for i, (d, e) in enumerate(pending):
        if i:
            time.sleep(3)  # start them a few seconds apart, as TECHO5's own tool does
        try:
            call_service('update', 'install', {'entity_id': [e]})
            started.append(d)
        except HAError as err:
            errors.append('%s: %s' % (d, err))
    return {'started': started, 'errors': errors}


# ---------------------------------------------------------------------------------------------------
# Web server
class Handler(BaseHTTPRequestHandler):
    server_version = 'Techo5Manager/1.0'

    def log_message(self, fmt, *args):
        pass

    def send_json(self, status, obj):
        raw = json.dumps(obj).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def send_file(self, name, ctype):
        path = os.path.join(WEB_DIR, name)
        if not os.path.isfile(path):
            self.send_json(404, {'error': 'Not found'})
            return
        with open(path, 'rb') as f:
            raw = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path in ('/', '/index.html'):
                return self.send_file('index.html', 'text/html; charset=utf-8')
            if u.path == '/style.css':
                return self.send_file('style.css', 'text/css; charset=utf-8')
            if u.path == '/app.js':
                return self.send_file('app.js', 'text/javascript; charset=utf-8')
            if u.path == '/api/health':
                return self.send_json(200, {'ok': True})
            if u.path == '/api/data':
                fresh = urllib.parse.parse_qs(u.query).get('fresh', ['0'])[0] in ('1', 'true', 'yes')
                return self.send_json(200, snapshot(fresh))
            self.send_json(404, {'error': 'Not found'})
        except HAError as e:
            self.send_json(502, {'error': str(e)})
        except Exception as e:  # noqa: BLE001 - keep the UI informed
            self.log_error('GET %s failed: %r', u.path, e)
            self.send_json(500, {'error': 'Unexpected error: %s' % e})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            n = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(n) if n > 0 else b''
            body = json.loads(raw.decode('utf-8')) if raw else {}
            if not isinstance(body, dict):
                body = {}
            if u.path == '/api/set':
                eid = str(body.get('entity_id') or '')
                if not eid:
                    raise HAError('Missing entity_id.')
                res = apply_value(eid, body.get('value'), bool(body.get('apply_all')))
                return self.send_json(200, {'result': res, 'data': snapshot()})
            if u.path == '/api/copy_all':
                res = copy_all_from(str(body.get('device') or ''))
                return self.send_json(200, {'result': res, 'data': snapshot()})
            if u.path == '/api/check_updates':
                res = check_updates()
                return self.send_json(200, {'result': res, 'data': snapshot()})
            if u.path == '/api/update_all':
                res = update_all()
                return self.send_json(200, {'result': res, 'data': snapshot()})
            self.send_json(404, {'error': 'Not found'})
        except HAError as e:
            self.send_json(502, {'error': str(e)})
        except json.JSONDecodeError:
            self.send_json(400, {'error': 'Bad JSON.'})
        except Exception as e:  # noqa: BLE001
            self.log_error('POST %s failed: %r', u.path, e)
            self.send_json(500, {'error': 'Unexpected error: %s' % e})


def main():
    endpoints('rest')  # fail early on missing configuration
    print('TECHO5 Manager %s starting on port %d. Supervisor token: %s' % (
        os.environ.get('ADDON_VERSION', '1.0.2'), PORT, 'yes' if SUPERVISOR_TOKEN else 'no'), flush=True)
    try:
        reg = registry(force=True)
        print('TECHO5 Manager ready. TECHO5 device(s): %s' % (', '.join(reg['names']) or 'none'), flush=True)
    except Exception as e:  # noqa: BLE001 - Home Assistant may still be starting
        print('TECHO5 Manager starting on port %d. Home Assistant is not ready yet: %s' % (PORT, e), flush=True)
    server = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == '__main__':
    main()
