import os
import sys
from pathlib import Path

dependencies = Path(__file__).resolve().parent / '.deps'
if dependencies.is_dir():
    sys.path.insert(0, str(dependencies))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

if __name__ == '__main__':
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
