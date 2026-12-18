"""HTTPS collector with separate monitoring and administrative permissions."""
import argparse, datetime, hmac, json, secrets, socket, ssl, threading, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from administration import Collector, RequestError
from core import DATA, HOME, read, write, ADMIN_ACTIONS
from credentials import reveal, protect_config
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
    cfg.update(bind=bind,port=port,home=root,proxy_port=proxy,check_proxy=bool(proxy),
               token=cfg.get("token") or secrets.token_urlsafe(32))
    cfg.pop("previous_settings",None)
    cfg.pop("revision",None)
    write(CONFIG,protect_config(cfg))
    info()
def info():
    cfg=read(CONFIG)
    if not cfg: raise SystemExit("Run --setup first")
    cert=x509.load_pem_x509_certificate(CERT.read_bytes())
    print("URL: https://"+cfg["bind"]+":"+str(cfg["port"]))
    print("Token: "+reveal(cfg["token"]))
    print("TLS SHA256: "+cert.fingerprint(hashes.SHA256()).hex())
    print("Keep token private; copy fingerprint over a trusted channel.")
def enable_remote_update():
    cfg=read(CONFIG)
    if not cfg or not cfg.get("token"):raise SystemExit("Run --setup first")
    cfg["update_token"]=secrets.token_urlsafe(32)
    write(CONFIG,protect_config(cfg))
    print("Administration and update token (separate from monitoring token): "+cfg["update_token"])
    print("Keep this token private; rerunning the setup rotates it.")
def make_handler(collector):
    cfg = collector.stored
    reader = reveal(cfg["token"])
    admin = reveal(cfg.get("update_token"))
    if not reader or reader == admin:
        raise ValueError("Distinct monitoring and administration credentials required")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def handle(self):
            try:
                super().handle()
            except (ConnectionError, ssl.SSLError):
                # The client may close immediately after checking our certificate.
                return

        def log_message(self, *args):
            pass

        def authenticate(self, token):
            if not token:
                raise RequestError(403)
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), ("Bearer " + token).encode()):
                raise RequestError(401)

        def payload(self, expected):
            sizes = self.headers.get_all("Content-Length", [])
            if "Transfer-Encoding" in self.headers or len(sizes) > 1:
                raise RequestError(400)
            if not expected:
                if sizes and sizes != ["0"]:
                    raise RequestError(400)
                return None
            if (self.headers.get_content_type() != "application/json" or not sizes
                    or not sizes[0].isdecimal() or len(sizes[0]) > 5 or not 1 <= int(sizes[0]) <= 8192):
                raise RequestError(400)
            try:
                raw = self.rfile.read(int(sizes[0]))
                if len(raw) != int(sizes[0]):
                    raise RequestError(400)
                return json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):
                raise RequestError(400) from None

        def dispatch(self):
            if self.path == "/v1/status" and self.command == "GET":
                self.authenticate(reader)
                return 200, collector.status(bool(admin))
            if self.path == "/v1/update" and self.command == "POST":
                action = "update"
            elif self.path.startswith("/v1/admin/"):
                action = self.path.removeprefix("/v1/admin/")
                if ADMIN_ACTIONS.get(action) != self.command:
                    raise RequestError(404)
            else:
                raise RequestError(404)
            self.authenticate(admin)
            body = self.payload(action in ("config", "restore"))
            return collector.execute(action, body, self.client_address[0])

        def handle_request(self):
            try:
                status, result = self.dispatch()
                raw = json.dumps(result).encode()
            except RequestError as exc:
                self.send_error(exc.status)
                return
            except Exception:
                self.send_error(503)
                return
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(raw)
            finally:
                if status == 202 and getattr(self.server, "supervised", False):
                    # Only an authenticated restart/update can reach this branch.
                    self.server.shutdown()

        do_GET = do_POST = do_PUT = handle_request

    return Handler


def serve():
    cfg = read(CONFIG)
    if not cfg or not cfg.get("token"):
        raise SystemExit("Run --setup first")
    sealed = protect_config(cfg)
    collector = Collector(CONFIG, sealed)
    server = ThreadingHTTPServer((cfg["bind"], int(cfg["port"])), make_handler(collector))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT, KEY)
    server.socket = ctx.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.supervised = os.environ.get("HERMES_MONITOR_WORKER") == "VM"
    if sealed != cfg:
        write(CONFIG, sealed)
    threading.Thread(target=collector.poll, daemon=True).start()
    with server:
        if server.supervised:
            from version import VERSION
            write(DATA / "vm-status.json", {"version": VERSION, "pid": os.getpid()})
        server.serve_forever()
    if server.supervised:
        from remote_update import run
        return run(supervised=True)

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
