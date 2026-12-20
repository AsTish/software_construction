from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile
import re
import stat
from xml.etree import ElementTree as ET

from .model import Asset, PackageError

MAX_UPLOAD = 32 * 1024**2
MAX_EXPANDED = 128 * 1024**2
MAX_DESCRIPTOR = 2 * 1024**2


def clean_path(name):
    name = name.replace('\\', '/')
    if not name or name.startswith('/') or ':' in name or '\x00' in name:
        raise PackageError('Недопустимый путь внутри ZIP.')
    path = PurePosixPath(name)
    if '..' in path.parts:
        raise PackageError('Недопустимый путь внутри ZIP.')
    return str(path)


class Package:
    """Read entries from a ZIP without unpacking files onto disk."""

    def __init__(self, source):
        self.source = source

    def __enter__(self):
        try:
            self.zip = ZipFile(self.source)
        except (BadZipFile, OSError) as error:
            raise PackageError('Не удалось открыть ZIP-архив.') from error
        try:
            entries = self.zip.infolist()
            if len(entries) > 5000 or sum(entry.file_size for entry in entries) > MAX_EXPANDED:
                raise PackageError('Архив превышает допустимый размер или число файлов.')
            self.names = {}
            for entry in entries:
                name = clean_path(entry.filename)
                if entry.flag_bits & 1 or stat.S_ISLNK(entry.external_attr >> 16):
                    raise PackageError('Зашифрованные файлы и символические ссылки не поддерживаются.')
                if entry.is_dir():
                    continue
                if name.casefold() in self.names:
                    raise PackageError('В архиве есть повторяющиеся пути.')
                self.names[name.casefold()] = entry
            if not self.names:
                raise PackageError('Архив пуст.')
            return self
        except Exception:
            self.zip.close()
            raise

    def __exit__(self, *_):
        self.zip.close()

    def check_integrity(self):
        try:
            bad = self.zip.testzip()
        except (BadZipFile, OSError, RuntimeError, NotImplementedError, ValueError) as error:
            raise PackageError('Архив поврежден или использует неподдерживаемое сжатие.') from error
        if bad:
            raise PackageError(f'Поврежденный файл: {bad}')

    def descriptors(self):
        for key, entry in self.names.items():
            if key.endswith(('.xml', '.cfg')) and entry.file_size <= MAX_DESCRIPTOR:
                yield clean_path(entry.filename)

    def read(self, name):
        entry = self.names.get(clean_path(name).casefold())
        return self.zip.read(entry) if entry else None

    def text(self, name):
        raw = self.read(name)
        if raw is None:
            raise PackageError(f'Отсутствует файл {name}.')
        if len(raw) > MAX_DESCRIPTOR:
            raise PackageError('Описание задачи слишком большое.')
        for encoding in ('utf-8-sig', 'cp1251'):
            try:
                return raw.decode(encoding)
            except UnicodeError:
                continue
        raise PackageError(f'Неизвестная кодировка: {name}')

    def xml(self, name):
        value = self.text(name)
        if re.search(r'<!DOCTYPE|<!ENTITY', value, re.I):
            raise PackageError('DTD и XML-сущности запрещены.')
        try:
            return ET.fromstring(value)
        except ET.ParseError as error:
            raise PackageError(f'Неверный XML: {name}') from error

    def relative(self, descriptor, path):
        if not path:
            return None
        return self.read(str(PurePosixPath(descriptor).parent / clean_path(path)))

    def asset(self, descriptor, path):
        return Asset(path, self.relative(descriptor, path)) if path else None

    def local_names(self, descriptor):
        parent = str(PurePosixPath(descriptor).parent)
        prefix = '' if parent == '.' else parent + '/'
        for entry in self.names.values():
            name = clean_path(entry.filename)
            if name.startswith(prefix):
                yield name[len(prefix):]
