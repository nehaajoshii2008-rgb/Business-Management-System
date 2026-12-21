web: python manage.py migrate --noinput && gunicorn isbms.wsgi:application --bind 0.0.0.0:$PORT --timeout 120 --log-file -
