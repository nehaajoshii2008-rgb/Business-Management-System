import os
import django
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'isbms.settings')
django.setup()

# Ensure pending migrations & staticfiles exist on cloud platforms whose build command skips them.
try:
    from django.conf import settings as _dj_settings
    from django.core.management import call_command

    _static_root = getattr(_dj_settings, 'STATIC_ROOT', None)
    if _static_root and not os.path.isdir(str(_static_root)):
        call_command('collectstatic', interactive=False, verbosity=0)
    call_command('migrate', interactive=False, verbosity=0)
except Exception as exc:
    print(f"[VyaparSetu WSGI] Auto-startup note: {exc}")

application = get_wsgi_application()
app = application
