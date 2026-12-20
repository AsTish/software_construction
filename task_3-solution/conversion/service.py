from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from .archive import Package
from .model import PackageError, Problem


@dataclass
class PackageInfo:
    format: str
    descriptor: str
    problem: Problem


class ConversionService:
    def __init__(self, registry):
        self.registry = registry

    def inspect(self, source, selected_format=None):
        candidates, errors = [], []
        with Package(source) as package:
            package.check_integrity()
            for descriptor in package.descriptors():
                for name, adapter in self.registry.adapters.items():
                    if selected_format and name != selected_format:
                        continue
                    try:
                        if not adapter.recognizes(package, descriptor):
                            continue
                        problem = adapter.read(package, descriptor)
                        problem.validate()
                        candidates.append(PackageInfo(name, descriptor, problem))
                    except (PackageError, ValueError, KeyError, TypeError, OverflowError, IndexError, AttributeError) as error:
                        errors.append(f'{descriptor}: {error}')
            if not candidates:
                details = errors[0] if errors else 'XML/CFG известного формата не найден.'
                raise PackageError(f'Пакет не прошел проверку. {details}')
        return sorted(candidates, key=lambda item: (-item.problem.inputs_present, item.format, item.descriptor))

    def convert(self, info, plugin):
        if plugin.source != info.format:
            raise PackageError('Плагин не поддерживает формат выбранного пакета.')
        result = BytesIO()
        with ZipFile(result, 'w', ZIP_DEFLATED) as archive:
            plugin.plugin.convert(info.problem, archive)
        result.seek(0)
        with Package(result) as package:
            package.check_integrity()
            adapter = self.registry.adapters.get(plugin.target)
            if adapter and not any(adapter.recognizes(package, descriptor) for descriptor in package.descriptors()):
                raise PackageError('Результат не содержит описания целевого формата.')
        result.seek(0)
        return result
