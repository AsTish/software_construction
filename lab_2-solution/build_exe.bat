@echo off
python -m PyInstaller --noconfirm --clean --onefile --name Program --add-data "..\lab_2-solution\main.py;." --hidden-import configparser --hidden-import xml.etree.ElementTree --hidden-import dataclasses --hidden-import tempfile --hidden-import shutil main.py
