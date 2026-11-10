#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
import socket
import platform


def get_local_ip():
    """Detect the current Mac's local LAN/Wi-Fi IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        # Connect to a public DNS IP to identify the active network interface
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return '127.0.0.1'


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

    # If runserver is invoked without an explicit IP:PORT, auto-bind to 0.0.0.0:8000
    if len(sys.argv) > 1 and sys.argv[1] == 'runserver':
        has_port_arg = any(':' in arg or (arg.isdigit() and len(arg) >= 4) for arg in sys.argv[2:])
        if not has_port_arg:
            sys.argv.insert(2, '0.0.0.0:8000')

        # Print banner only once (prevent duplicate print from Django auto-reloader)
        if os.environ.get('RUN_MAIN') != 'true':
            local_ip = get_local_ip()
            hostname = platform.node()
            print("=" * 66)
            print(" Easy English Backend Ready for Local & Mobile Development")
            print(f"   Local (Mac):      http://127.0.0.1:8000/")
            print(f"   Mobile / Wi-Fi:   http://{local_ip}:8000/")
            print(f"   mDNS Hostname:    http://{hostname}:8000/")
            print("=" * 66)

    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()

