"""HTTPS collector; optional fixed-purpose, separately authenticated update trigger."""
import argparse, datetime, hashlib, hmac, json, secrets, socket, ssl, threading, time, subprocess, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from core import DATA, HOME, read, write, snapshot
from remote_update import STATUS, TASK, request_update, update_status
CONFIG=DATA/"collector.json"
CERT=DATA/"collector.pem"
KEY=DATA/"collector.key"
def setup():
    DATA.mkdir(parents=True,exist_ok=True)
    cfg=read(CONFIG,{})
    bind=input("Listen IP (private VM IP, default 127.0.0.1): ").strip() or cfg.get("bind","127.0.0.1")
    socket.inet_aton(bind)
    port=int(input("Port [8765]: ").strip() or cfg.get("port",8765))
    root=input("Hermes home ["+str(HOME)+"]: ").strip() or cfg.get("home",str(HOME))
    proxy=int(input("Optional local HTTP /health port (0 disables) [0]: ").strip() or cfg.get("proxy_port",0))
    if not CERT.exists() or not KEY.exists():
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Hermes Monitor "+socket.gethostname())])
        now=datetime.datetime.now(datetime.timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=5))
              .not_valid_after(now+datetime.timedelta(days=3650)).sign(key,hashes.SHA256()))
        KEY.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        CERT.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cfg=dict(bind=bind,port=port,home=root,proxy_port=proxy,token=cfg.get("token") or secrets.token_urlsafe(32))
    # Preserve the separately configured remote update credential.
    old=read(CONFIG,{}) or {}
    if old.get("update_token"):cfg["update_token"]=old["update_token"]
    write(CONFIG,cfg)
    info()
def info():
    cfg=read(CONFIG)
    if not cfg: raise SystemExit("Run --setup first")
    cert=x509.load_pem_x509_certificate(CERT.read_bytes())
    print("URL: https://"+cfg["bind"]+":"+str(cfg["port"]))
    print("Token: "+cfg["token"])
    print("TLS SHA256: "+cert.fingerprint(hashes.SHA256()).hex())
    print("Keep token private; copy fingerprint over a trusted channel.")
def enable_remote_update():
    cfg=read(CONFIG)
    if not cfg or not cfg.get("token"):raise SystemExit("Run --setup first")
    cfg["update_token"]=secrets.token_urlsafe(32)
    write(CONFIG,cfg)
    print("Remote update token (separate from monitoring token): "+cfg["update_token"])
    print("Keep this token private; rerunning the setup rotates it.")
def serve():
    cfg=read(CONFIG)
    if not cfg or not cfg.get("token"): raise SystemExit("Run --setup first")
    cache={}
    lock=threading.Lock()
    update_lock=threading.Lock()
    def refresh():
        while True:
            try: value=snapshot(Path(cfg["home"]),cfg.get("proxy_port",0))
            except Exception: value={}
            with lock: cache.clear(); cache.update(value)
            time.sleep(20)
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)
        def log_message(self,*args): pass
        def do_GET(self):
            if self.path!="/v1/status": self.send_error(404); return
            auth=self.headers.get("Authorization","")
            if not hmac.compare_digest(auth.encode(),("Bearer "+cfg["token"]).encode()):
                self.send_error(401); return
            with lock: value=dict(cache)
            if value:
                value["remote_update_enabled"]=bool(cfg.get("update_token"))
                value["remote_update"]=update_status()
            body=json.dumps(value).encode() if value else None
            if body is None: self.send_error(503); return
            self.send_response(200); self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body))); self.send_header("Cache-Control","no-store")
            self.end_headers(); self.wfile.write(body)
        def do_POST(self):
            if self.path!="/v1/update":self.send_error(404);return
            # This endpoint accepts no commands, arguments, URLs or payloads.
            token=cfg.get("update_token")
            if not token:self.send_error(403);return
            auth=self.headers.get("Authorization","")
            if not hmac.compare_digest(auth.encode(),("Bearer "+token).encode()):
                self.send_error(401);return
            if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length","0")!="0":
                self.send_error(400);return
            with update_lock:
                try:accepted=request_update()
                except Exception:self.send_error(503);return
            if not accepted:self.send_error(409);return
            body=b'{"accepted":true}'
            self.send_response(202);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer((cfg["bind"],int(cfg["port"])),Handler)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT,KEY)
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    threading.Thread(target=refresh,daemon=True).start()
    server.serve_forever()
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--setup",action="store_true")
    p.add_argument("--info",action="store_true")
    p.add_argument("--serve",action="store_true")
    p.add_argument("--enable-remote-update",action="store_true")
    args=p.parse_args()
    if args.setup: setup()
    elif args.info: info()
    elif args.enable_remote_update: enable_remote_update()
    else: serve()
