"""Test-only bootstrap copied by Rotation142.swift into a disposable /private/tmp host.

Each process runs the unchanged bundled production.serve and exits after one job.
The local HTTP simulator retains only token digests and counters between jobs.
No code in this file reads or writes the portal's stdin / stdout protocol.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import socket
import threading
import urllib.request
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ['ORYN_WORKSPACE'])
HOME = Path(os.environ['HOME'])
if (os.getenv('ORYN_ISOLATED_PATH') != '1' or ROOT != ROOT.resolve()
        or not ROOT.is_relative_to('/private/tmp') or ROOT.name != 'root'
        or HOME != ROOT.parent / 'home' or HOME.resolve() != HOME
        or HERE != ROOT.parent / 'Oryn.app/Contents/Resources'
        or sys.argv[1:] != [str(ROOT), '--job']):
    raise SystemExit(64)

sys.path.insert(0, str(HERE))
import rotation_worker as production
sys.modules['production'] = production
import eleven_oauth
import providers
import pipeline
import media

CDN = 'https://cdn.elevenlabs.io/'

STATE = HOME / 'issuer.json'


def digest(text):
    return hashlib.sha256(text.encode('ascii')).hexdigest()


class Issuer(BaseHTTPRequestHandler):
    """Enforce a one-use grant across all production workers in this test."""

    def log_message(self, *args):
        pass

    def reply(self):
        self.state = json.loads(STATE.read_bytes())
        raw = self.rfile.read(int(self.headers.get('Content-Length',0)))
        status, body = self.dispatch(self.command,self.path,raw,self.headers)
        data = body if isinstance(body,bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET = do_PUT = reply

    def put(self):
        temp = STATE.with_suffix('.tmp')
        temp.write_text(json.dumps(self.state))
        temp.replace(STATE)

    def dispatch(self, method, path, raw, headers):
        state = self.state
        if path == '/v1/oauth/token':
            form = parse_qs(raw.decode())
            assert method == 'POST' and form['grant_type'] == ['refresh_token']
            assert form['client_id'] == [eleven_oauth.CLIENT_ID] and form['resource'] == [eleven_oauth.RESOURCE]
            if digest(form['refresh_token'][0]) != state['refreshHash']:
                state['denied'] += 1
                self.put()
                return 400, {'error': 'invalid_grant'}
            access, refresh = secrets.token_hex(24), secrets.token_hex(24)
            state['pids'].append(os.getpid())
            state.update(accessHash=digest(access), refreshHash=digest(refresh))
            self.put()
            return 200, dict(access_token=access, refresh_token=refresh, token_type='Bearer', expires_in=3600)
        if path == '/v1/mcp-creative' or path == '/v1/voices':
            assert digest(headers['Authorization'].removeprefix('Bearer ')) == state['accessHash']
        if path == '/v1/mcp-creative':
            tool = json.loads(raw).get('params', {}).get('name')
            step = len(state['pids'])
            if tool == 'creative_generate_speech':
                state['tts'] += 1
                self.put()
            # Step 3 fails only after the real canvas saved the WAV. Step 6 fails
            # outside canvas's node-level error handling, exercising ok:false.
            if ((step == 3 and tool == 'creative_generate_video') or
                    (step == 6 and tool == 'creative_generate_speech')):
                state['failures'].append(step)
                self.put()
                return 402, {'error': 'insufficient_credit'}
            request = json.loads(raw)
            if request['method'] == 'initialize':
                result = {'protocolVersion': '2025-06-18'}
            elif request['method'] == 'notifications/initialized':
                return 202, b''
            else:
                args = request['params']['arguments']
                if tool == 'creative_create_flow':
                    output = {'flow_id': 'flow'}
                elif tool == 'creative_create_asset_upload':
                    output = dict(asset_id=args['name'], upload_url=CDN+'upload/'+args['name'])
                elif tool == 'creative_finalize_asset_upload':
                    output = dict(status='ready',node_id=args['asset_id'])
                elif tool in ('creative_generate_speech','creative_generate_video'):
                    video = tool == 'creative_generate_video'
                    filename = 'synthetic.mp4' if video else ('long.mp3' if '修改' in args['prompt'] else 'short.mp3')
                    output = dict(session_ids=['session'],status='completed',generations=[
                        dict(id='generation',status='completed',content_url=CDN+filename)])
                else:
                    raise AssertionError('unexpected operation')
                result = dict(structuredContent=output)
            return 200, dict(jsonrpc='2.0', id=request['id'], result=result)
        if path == '/v1/voices':
            return 200, {'voices':[{'voice_id':'TestVoice_019','name':'模拟声线','category':'generated'}]}
        if path.startswith('/upload/'):
            assert method=='PUT' and raw
            return 200, b''
        assert method=='GET' and path in ('/synthetic.mp4','/short.mp3','/long.mp3')
        return 200, (HOME/path[1:]).read_bytes()


def assets():
    if (HOME/'synthetic.jpg').exists():
        return
    pipeline.init(ROOT)
    media.ff('-f','lavfi','-i','testsrc2=size=320x180:rate=30:duration=2',
             '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',HOME/'synthetic.mp4')
    media.ff('-i',HOME/'synthetic.mp4','-frames:v','1',HOME/'synthetic.jpg')
    for name,duration in [('short',.67),('long',1.34)]:
        media.ff('-f','lavfi','-i',f'sine=frequency=310:duration={duration}',
                 '-ar','44100','-ac','2','-c:a','libmp3lame',HOME/(name+'.mp3'))


if __name__ == '__main__':
    os.umask(0o077)
    if os.getpgrp() != os.getpid():
        os.setpgid(0, 0)
    signal.signal(signal.SIGTERM, production.terminate)
    assets()
    with HTTPServer(('127.0.0.1',0),Issuer) as api:
        old_connect, original = socket.socket.connect, providers._http

        def local_only(sock,target):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                assert target == api.server_address
            return old_connect(sock,target)

        def wire(url,*args,**kwargs):
            assert url.startswith(('https://api.elevenlabs.io/',CDN)) or url == eleven_oauth.TOKEN_URL
            return original('http://127.0.0.1:%d'%api.server_port+urlsplit(url).path,*args,**kwargs)

        socket.socket.connect = local_only
        providers._http = wire
        urllib.request.getproxies = lambda: {}
        threading.Thread(target=api.serve_forever,args=(.01,),daemon=True).start()
        try:
            production.serve(production.storage(ROOT), '--job')
        finally:
            api.shutdown()
