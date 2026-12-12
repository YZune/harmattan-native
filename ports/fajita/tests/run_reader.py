#!/usr/bin/env python3
"""Local-only HTTPS fixtures. Uses the host compiler, libxml2, curl and OpenSSL."""
import argparse
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shlex
import ssl
import subprocess
import sys
import tempfile
import threading
import time


class Fixture(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self.requests.append(self.path)
        self.send_response(302 if self.path == '/redirect' else 200)
        content = 'text/html; charset=utf-8'
        data = '<h1>Test</h1><script>x()</script><p>你好</p><img src="/hidden">'.encode()
        if self.path == '/plain':
            content, data = 'text/plain', b'literal <b>text</b>\nnext'
        elif self.path == '/binary':
            content = 'image/png'
        elif self.path == '/large':
            data = b'x' * (512 * 1024 + 1)
        elif self.path == '/redirect':
            self.send_header('Location', '/hidden')
        elif self.path == '/timeout':
            time.sleep(18)
            return
        data = gzip.compress(data)
        self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Type', content)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def certificate(name, address):
    subprocess.run(['openssl', 'req', '-newkey', 'rsa:2048', '-nodes', '-x509', '-days', '1',
                    '-keyout', name+'.key', '-out', name+'.crt', '-subj', '/CN='+address,
                    '-addext', 'subjectAltName=IP:'+address], check=True, stderr=subprocess.PIPE)


def tests(binary):
    certificate('host', '127.0.0.1')
    certificate('other', '127.0.0.2')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain('host.crt', 'host.key')
    with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'https://127.0.0.1:' + str(server.server_port)
        try:
            for path, trust, code, output in (
                ('/untrusted', 'other', 5, ''), ('/html', 'host', 0, 'Test\n你好\n'),
                ('/plain', 'host', 0, 'literal <b>text</b>\nnext\n'),
                ('/binary', 'host', 8, ''), ('/large', 'host', 9, ''),
                ('/redirect', 'host', 10, ''), ('/timeout', 'host', 6, ''),
            ):
                result = subprocess.run([binary, base+path, trust+'.crt'], timeout=21,
                                        stdout=subprocess.PIPE)
                if result.returncode != code or result.stdout != output.encode():
                    raise RuntimeError(f'{path} returned {result.returncode}, expected {code}')
            if Fixture.requests != ['/html', '/plain', '/binary', '/large', '/redirect', '/timeout']:
                raise RuntimeError('unexpected subrequest or unverified TLS')
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    import os
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sanitizers', action='store_true')
    parser.add_argument('--loopback', action='store_true', help='also serve local TLS fixtures for 15s')
    options = parser.parse_args()
    src = Path(__file__).resolve().with_name('reader.c')
    flags = ['-Wall', '-Wextra', '-Werror', '-O1', '-g']
    if options.sanitizers:
        flags.append('-fsanitize=address,undefined')
    if sys.platform == 'darwin':
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()
        libs = ['-isystem', sdk+'/usr/include/libxml2', '-lxml2', '-lcurl']
    else:
        libs = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs',
                                                    'libxml-2.0', 'libcurl'], text=True))
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp)/'reader'
        subprocess.run([os.getenv('CC', 'cc'), *flags, src, *libs, '-o', binary], check=True)
        subprocess.run([binary], check=True)
        if options.loopback:
            from contextlib import chdir
            with chdir(tmp):
                tests(binary)
    print('Reader checks passed' + (' including TLS loopback' if options.loopback else ''))
