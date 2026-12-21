#!/usr/bin/env python
"""
VyaparSetu Desktop Software Wrapper
Launches embedded Django server and native Desktop App window.
"""
import os
import sys
import time
import socket
import threading
import webbrowser
from wsgiref.simple_server import make_server, WSGIRequestHandler

# In --windowed PyInstaller builds, stdout/stderr are None; redirect cleanly to a log file.
if sys.stdout is None or sys.stderr is None:
    _log_base = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
    _log_file = open(os.path.join(_log_base, 'vyaparsetu_desktop.log'), 'a', encoding='utf-8', buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file

# Allow loading bundled offline dependencies & project modules on embeddable/frozen Python
_BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)
_LOCAL_SITE = os.path.join(_BASE_DIR, '.venv', 'Lib', 'site-packages')
if os.path.isdir(_LOCAL_SITE) and _LOCAL_SITE not in sys.path:
    sys.path.insert(0, _LOCAL_SITE)

# Force pure offline local SQLite mode in desktop software unless user explicitly sets DESKTOP_USE_CLOUD=1
if not os.environ.get('DESKTOP_USE_CLOUD'):
    os.environ.pop('SUPABASE_DB_URL', None)
    os.environ.pop('DATABASE_URL', None)

# Setup Django Environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'isbms.settings')


class _QuietHandler(WSGIRequestHandler):
    """Avoid sys.stderr log errors in windowed desktop builds."""
    def log_message(self, format, *args):
        try:
            super().log_message(format, *args)
        except Exception:
            pass

def get_free_port():
    """Find a free port on localhost."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port

def run_django_server(host, port):
    """Run Django WSGI server in local background thread."""
    try:
        import django
        django.setup()

        from django.core.management import call_command
        print("[VyaparSetu Engine] Running database migrations...")
        call_command('migrate', interactive=False)

        from django.core.wsgi import get_wsgi_application
        application = get_wsgi_application()

        httpd = make_server(host, port, application, handler_class=_QuietHandler)
        print(f"[VyaparSetu Engine] Desktop server running on http://{host}:{port}")
        httpd.serve_forever()
    except Exception as e:
        print(f"[VyaparSetu Engine Error] Server failure: {e}")

def wait_for_server(url, max_retries=40):
    """Poll local HTTP endpoint until Django WSGI server responds cleanly."""
    import urllib.request
    print(f"[VyaparSetu Desktop] Waiting for local server at {url}...")
    for _ in range(max_retries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'VyaparSetu-Desktop'})
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status in (200, 302):
                    print("[VyaparSetu Desktop] Server ready & accepting connections!")
                    return True
        except Exception:
            time.sleep(0.25)
    return False

def main():
    host = '127.0.0.1'
    port = 8000

    # Try port 8000 first, fallback to free port if busy
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind((host, port))
        s.close()
    except OSError:
        port = get_free_port()

    url = f"http://127.0.0.1:{port}"
    print("==================================================")
    print("  VyaparSetu Offline Desktop Software")
    print(f"  Running locally at: {url}")
    print("==================================================")

    # Start Django server in background daemon thread
    server_thread = threading.Thread(target=run_django_server, args=(host, port), daemon=True)
    server_thread.start()

    # Wait until Django server is fully booted up and serving HTTP requests
    server_ready = wait_for_server(url)
    if not server_ready:
        print("[VyaparSetu Desktop Warning] Server startup timed out. Continuing...")

    # Launch PyWebView Native Desktop GUI window; open system browser only if PyWebView unavailable
    try:
        import webview
        print("[VyaparSetu Desktop] Launching native window via PyWebView...")
        webview.create_window(
            title='VyaparSetu POS & Business Management',
            url=url,
            width=1340,
            height=860,
            min_size=(900, 600),
            resizable=True,
        )
        webview.start(private_mode=False)
        return
    except Exception as err:
        print(f"[VyaparSetu Desktop] Falling back to browser window ({err}).")
        webbrowser.open(url)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[VyaparSetu Desktop] Shutting down application...")

if __name__ == '__main__':
    main()
