from abc import ABC, abstractmethod
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sys
import hashlib

from .formats import FORMATS, Format
from .model import PackageError


class ConversionPlugin(ABC):
    source_format: str
    target_format: str
    name: str

    @abstractmethod
    def convert(self, problem, archive):
        """Write a ZIP package in target_format using the given problem."""


@dataclass
class FormatConversion(ConversionPlugin):
    source_format: str
    target_format: str
    name: str = 'Стандартный'

    def convert(self, problem, archive):
        FORMATS[self.target_format].write(problem, archive)


@dataclass(frozen=True)
class RegisteredPlugin:
    identifier: str
    plugin: ConversionPlugin
    filename: str

    @property
    def source(self):
        return self.plugin.source_format

    @property
    def target(self):
        return self.plugin.target_format

    @property
    def direction(self):
        return f'{self.source} → {self.target}'


def validate_plugin(plugin):
    if not isinstance(plugin, ConversionPlugin):
        raise PackageError('Модуль должен содержать экземпляры ConversionPlugin.')
    for value in (plugin.source_format, plugin.target_format):
        if not isinstance(value, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,29}', value):
            raise PackageError('Имя формата должно состоять из заглавных латинских букв, цифр и _.')
    if plugin.source_format == plugin.target_format or not isinstance(plugin.name, str) or not plugin.name.strip() or len(plugin.name) > 80:
        raise PackageError('Укажите различные форматы и имя плагина (до 80 символов).')


def load_module(path):
    # A plugin is trusted Python code installed by the local administrator.
    key = '_conversion_plugin_' + hashlib.sha256(str(path).encode()).hexdigest()[:20]
    spec = spec_from_file_location(key, path)
    if spec is None or spec.loader is None:
        raise PackageError('Не удалось загрузить Python-модуль.')
    module = module_from_spec(spec)
    sys.modules[key] = module
    try:
        # Read current source on every scan, including changes to same-size files.
        exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
        plugins = getattr(module, 'PLUGINS', None)
        if not isinstance(plugins, (tuple, list)) or not plugins:
            raise PackageError('Модуль должен объявлять непустой список PLUGINS.')
        adapters = getattr(module, 'FORMAT_ADAPTERS', [])
        if not isinstance(adapters, (tuple, list)) or any(not isinstance(adapter, Format) for adapter in adapters):
            raise PackageError('FORMAT_ADAPTERS должен содержать экземпляры Format.')
        for plugin in plugins:
            validate_plugin(plugin)
        return plugins, adapters
    finally:
        sys.modules.pop(key, None)


class PluginRegistry:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.adapters = dict(FORMATS)
        self.items = []
        self.errors = []
        candidates = sorted(self.directory.glob('*.py')) + sorted((self.directory / 'uploaded').glob('*.py'))
        modules = []
        for path in candidates:
            if path.name.startswith('_'):
                continue
            try:
                plugins, adapters = load_module(path)
                names = [adapter.name for adapter in adapters]
                if len(set(names)) != len(names) or any(name in self.adapters for name in names):
                    raise PackageError('Повторяющиеся имена адаптеров форматов.')
                self.adapters.update({adapter.name: adapter for adapter in adapters})
                modules.append((path, plugins))
            except Exception as error:
                self.errors.append(f'{path.name}: {error}')
        for path, plugins in modules:
            for index, plugin in enumerate(plugins):
                if plugin.source_format not in self.adapters:
                    self.errors.append(f'{path.name}: неизвестный исходный формат {plugin.source_format}')
                    continue
                identifier = f'{path.relative_to(self.directory).as_posix()}:{index}'
                self.items.append(RegisteredPlugin(identifier, plugin, path.name))

    def directions(self):
        return sorted({(item.source, item.target) for item in self.items})

    def for_source(self, source):
        return [item for item in self.items if item.source == source]

    def get(self, identifier):
        return next((item for item in self.items if item.identifier == identifier), None)

    def install(self, filename, content):
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,70}\.py', filename):
            raise PackageError('Имя файла плагина должно иметь вид module.py (латиница, цифры, _ или -).')
        if len(content) > 128 * 1024:
            raise PackageError('Максимальный размер модуля — 128 КБ.')
        try:
            compile(content, filename, 'exec')
        except SyntaxError as error:
            raise PackageError(f'Ошибка Python: {error}') from error
        folder = self.directory / 'uploaded'
        folder.mkdir(exist_ok=True)
        path = folder / filename
        try:
            with path.open('xb') as handle:
                handle.write(content)
        except FileExistsError as error:
            raise PackageError('Модуль с таким именем уже установлен.') from error
        try:
            plugins, adapters = load_module(path)
            names = [adapter.name for adapter in adapters]
            if len(set(names)) != len(names) or any(name in self.adapters for name in names):
                raise PackageError('Повторяющиеся имена адаптеров форматов.')
            if any(plugin.source_format not in {*self.adapters, *names} for plugin in plugins):
                raise PackageError('Неизвестный исходный формат плагина.')
        except Exception as error:
            path.unlink(missing_ok=True)
            raise PackageError(f'Не удалось подключить модуль: {error}') from error
