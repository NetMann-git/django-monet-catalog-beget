"""Ephemeral upload-only LAN listener. Never dispatch requests to Django."""
import base64
import hashlib
import io
import ipaddress
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError
from django.http import JsonResponse
from .euro_real import clean

PORT = 8765
PRIVATE = tuple(map(ipaddress.ip_network, ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')))
_guard = threading.Lock()
_current = None


def interfaces():
    import psutil
    result = {}
    for name, entries in psutil.net_if_addrs().items():
        for item in entries:
            if item.family != socket.AF_INET or not item.netmask:
                continue
            host = ipaddress.ip_interface(item.address+'/'+item.netmask)
            if any(host.network.subnet_of(net) for net in PRIVATE):
                result[item.address] = (name,host.network)
    return result


class Receiver(ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 6

    def __init__(self, address, network, owner, units, port=PORT):
        self.network, self.owner, self.units = network, owner, units
        self.page = Path(__file__).with_name('coin_camera.html').read_bytes()
        self.mutex = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)
        self.ticket = secrets.token_urlsafe(32)
        self.session = secrets.token_hex(16)
        self.token = None
        self.photos = []
        self.seen = {}
        self.active = True
        self.expires = time.monotonic()+1800
        self.last = time.monotonic()
        super().__init__((address,port), Handler, bind_and_activate=False)
        try:
            if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
                self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            self.server_bind()
            self.server_activate()
        except Exception:
            self.server_close()
            raise
        self.host = f'{address}:{self.server_port}'
        self.origin = 'http://'+self.host
        self.timeout = .35

    def live(self):
        return self.active and time.monotonic()<min(self.expires,self.last+180)

    def verify_request(self,request,address):
        request.settimeout(12)
        return self.live() and ipaddress.ip_address(address[0]) in self.network

    def process_request(self,request,address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request,address)

    def process_request_thread(self,*args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()

    def listen(self):
        try:
            while self.live():
                self.handle_request()
        finally:
            self.server_close()
            with self.mutex:
                self.active = False
                self.token = self.ticket = None
            # Allow the PC to collect any last acknowledged frame.
            for _ in range(120):
                if not self.photos:
                    break
                time.sleep(1)
            with self.mutex:
                self.photos.clear()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,data,page=False):
        body = data if page else json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',('text/html' if page else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'; frame-ancestors 'none'")
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path=='/' and self.headers.get('Host')==self.server.host and self.server.live():
            return self.reply(200,self.server.page,True)
        self.reply(404,{})

    def do_POST(self):
        s = self.server
        if (self.headers.get('Host')!=s.host or self.headers.get('Origin')!=s.origin
                or self.headers.get('Transfer-Encoding') or self.path not in ('/pair','/photo')):
            return self.reply(403,{})
        key = self.headers.get('X-Camera','').encode('latin1')
        with s.mutex:
            expected = s.ticket if self.path=='/pair' else s.token
            if not s.live() or not expected or not secrets.compare_digest(key,expected.encode()):
                return self.reply(403,{})
            if self.path=='/pair':
                s.token = secrets.token_urlsafe(32)
                s.ticket = None
                paired = dict(token=s.token,units=s.units)
        if self.path=='/pair':
            return self.reply(200,paired)
        try:
            size = int(self.headers.get('Content-Length',''))
            unit = int(self.headers.get('X-Unit',''))
            if not 0<size<=8*1024**2 or unit not in s.units:
                raise ValueError()
            raw = self.rfile.read(size)
            if len(raw)!=size:
                raise ValueError()
            jpeg = clean(SimpleUploadedFile('coin.jpg',raw),1)
        except (CommandError,ValueError,OSError):
            return self.reply(400,dict(error='Не удалось прочитать фото. Переснимите монету.'))
        digest = hashlib.sha256(jpeg).digest()
        with s.mutex:
            if not s.live():
                result = (403,{})
            elif digest in s.seen:
                result = (200,dict(num=s.seen[digest],duplicate=True))
            elif len(s.photos)>=50 or sum(len(b) for _,b in s.photos)+len(jpeg)>120*1024**2:
                result = (409,dict(error='Набор заполнен. Завершите приём на ПК.'))
            else:
                s.photos.append((unit,jpeg))
                s.seen[digest] = len(s.photos)
                result = (200,dict(num=len(s.photos)))
        self.reply(*result)


def control(request):
    global _current
    action = request.POST.get('wifi')
    owner = (request.user.pk,request.session.session_key)
    with _guard:
        s = _current
        if action in ('list','start'):
            try:
                options = interfaces()
                if action=='list':
                    return JsonResponse(dict(addresses=[(ip,v[0]) for ip,v in options.items()]))
                import qrcode
                from .euro_scale import UNITS
                ip = request.POST.get('ip','')
                if ip not in options:
                    return JsonResponse(dict(error='Выберите адрес домашней сети.'),status=400)
                if s and s.live():
                    return JsonResponse(dict(error='Приём уже запущен. Завершите его в открытой вкладке.'),status=409)
                s = Receiver(ip,options[ip][1],owner,UNITS)
                try:
                    buf = io.BytesIO()
                    qrcode.make(s.origin+'/#'+s.ticket).save(buf,format='PNG')
                    threading.Thread(target=s.listen,daemon=True).start()
                except Exception:
                    s.server_close()
                    raise
                _current = s
                return JsonResponse(dict(id=s.session,qr=base64.b64encode(buf.getvalue()).decode()))
            except ImportError:
                return JsonResponse(dict(error='Установите qrcode и psutil в виртуальном окружении ПК.'),status=400)
            except OSError:
                return JsonResponse(dict(error='Проверьте сетевой адаптер и доступность порта 8765.'),status=400)
        if not s or owner!=s.owner or request.POST.get('id')!=s.session:
            return JsonResponse(dict(error='Сеанс завершён.'),status=403)
        with s.mutex:
            if action=='stop' or not s.live():
                s.active = False
            s.last = time.monotonic()
            if action=='clear' and not s.active:
                s.photos.clear()
            state = dict(active=s.live(),paired=bool(s.token),count=len(s.photos),
                         seconds=max(0,int(s.expires-time.monotonic())))
            pos = request.POST.get('pos','')
            if pos.isdecimal() and len(pos)<=2 and int(pos)<len(s.photos):
                unit,blob = s.photos[int(pos)]
                state.update(unit=unit,jpeg=base64.b64encode(blob).decode())
            return JsonResponse(state)
