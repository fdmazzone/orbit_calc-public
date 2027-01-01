"""Keep the Linux frozen application's OpenSSL ABI and CA store consistent."""
from pathlib import Path
import os
import shutil
import ssl
import subprocess
import sys
import tempfile


def preparar(internal):
    """Copy OpenSSL from the CPython build environment, never the host by accident."""
    internal = Path(internal).resolve()
    if not sys.platform.startswith("linux"):
        return
    prefix = Path(sys.prefix)
    for name in ("libssl.so.3", "libcrypto.so.3"):
        origen = prefix / "lib" / name
        destino = internal / name
        if not origen.is_file():
            # Non-Conda Python: the collected libraries are checked below.
            if not destino.is_file():
                raise RuntimeError(f"Missing {name}")
            continue
        if destino.exists() and destino.samefile(origen):
            raise RuntimeError(f"Refusing to modify source library {origen}")
        # Replace rather than follow any hard link or symbolic link.
        temporal = destino.with_name(destino.name + ".new")
        shutil.copy2(origen, temporal)
        temporal.replace(destino)

    import certifi
    origen = Path(certifi.where())
    if not origen.is_file():
        origen = Path(ssl.get_default_verify_paths().cafile or "")
    if not origen.is_file():
        raise RuntimeError("No trusted CA bundle found in the build environment")
    carpeta = internal / "ssl"
    carpeta.mkdir(exist_ok=True)
    shutil.copy2(origen, carpeta / "cacert.pem")
    # Match both the conda-forge and regular pip layout of certifi.
    (internal / "certifi").mkdir(exist_ok=True)
    shutil.copy2(origen, internal / "certifi" / "cacert.pem")


def comprobar(internal):
    """Exercise the exact frozen extensions and libraries in a fresh process."""
    internal = Path(internal).resolve()
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "LD_PRELOAD", "SSL_CERT_DIR"):
        env.pop(key, None)
    env["LD_LIBRARY_PATH"] = str(internal)
    env["SSL_CERT_FILE"] = str(internal / "ssl" / "cacert.pem")
    # Create a short-lived test certificate. Never weaken TLS verification.
    with tempfile.TemporaryDirectory(prefix="orbit-tls-") as tmp:
        cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost",
                        "-keyout", str(key), "-out", str(cert)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        subprocess.run([sys.executable, "-I", "-S", "-c", _PRUEBA,
                        str(internal), str(cert), str(key), ssl.OPENSSL_VERSION],
                       env=env, check=True)


_PRUEBA = r"""
import sys
import importlib.util
from pathlib import Path
internal, cert, key, expected = sys.argv[1:]
internal = Path(internal)
# Do not accidentally test the extensions from the installed Python.
for name in ("_ssl", "_hashlib"):
    path, = internal.glob(f"python*/lib-dynload/{name}.*.so")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
import ssl
import urllib.request
import hashlib
assert ssl.OPENSSL_VERSION == expected, (ssl.OPENSSL_VERSION, expected)
assert hasattr(urllib.request, "HTTPSHandler")
assert ssl.create_default_context().cert_store_stats()["x509_ca"] > 0
assert hashlib.sha256(b"orbit").hexdigest()
# Confirm an authenticated TLS handshake with a locally trusted test cert.
# MemoryBIO does not require an Internet connection or listening socket.
server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
server_ctx.load_cert_chain(cert, key)
client_ctx = ssl.create_default_context(cafile=cert)
ci, co, si, so = (ssl.MemoryBIO() for _ in range(4))
client = client_ctx.wrap_bio(ci, co, server_hostname="localhost")
server = server_ctx.wrap_bio(si, so, server_side=True)
done = [False, False]
for _ in range(30):
    for i, sock in enumerate((client, server)):
        if not done[i]:
            try:
                sock.do_handshake()
                done[i] = True
            except ssl.SSLWantReadError:
                pass
    data = co.read()
    if data:
        si.write(data)
    data = so.read()
    if data:
        ci.write(data)
    if all(done):
        break
assert all(done), "TLS handshake did not complete"
assert client.getpeercert()["subjectAltName"] == (("DNS", "localhost"),)
print("TLS OK:", ssl.OPENSSL_VERSION, client.version(), "- verified certificate and HTTPS handler")
"""


if __name__ == "__main__":
    internal = Path(sys.argv[1])
    if len(sys.argv) > 2 and sys.argv[2] == "--repair":
        preparar(internal)
    comprobar(internal)
