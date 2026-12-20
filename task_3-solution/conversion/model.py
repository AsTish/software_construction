from dataclasses import dataclass, field


class PackageError(ValueError):
    pass


@dataclass
class Asset:
    path: str
    data: bytes | None = None


@dataclass
class Test:
    number: int
    input: bytes | None = None
    answer: bytes | None = None
    group: str | None = None
    points: int = 0


@dataclass
class Group:
    identifier: str
    points: int = 0
    prerequisites: tuple[str, ...] = ()


@dataclass
class Problem:
    title: str
    time_ms: int
    memory_bytes: int
    input_file: str = ''
    output_file: str = ''
    tests: list[Test] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    checker: Asset | None = None
    checker_source: Asset | None = None
    interactor: Asset | None = None
    interactor_source: Asset | None = None
    solution: Asset | None = None
    statement: Asset | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def inputs_present(self):
        return sum(test.input is not None for test in self.tests)

    @property
    def answers_present(self):
        return sum(test.answer is not None for test in self.tests)

    def validate(self):
        if self.time_ms <= 0 or self.memory_bytes <= 0:
            raise PackageError('Лимиты времени и памяти должны быть положительными.')
        if len(self.tests) > 10000:
            raise PackageError('В описании слишком много тестов (максимум 10 000).')
        if len({test.number for test in self.tests}) != len(self.tests):
            raise PackageError('Повторяющиеся номера тестов.')
        if self.inputs_present < len(self.tests):
            self.warnings.append(f'Входных файлов в архиве: {self.inputs_present} из {len(self.tests)}.')
        if self.answers_present < len(self.tests):
            self.warnings.append(f'Готовых ответов в архиве: {self.answers_present} из {len(self.tests)}.')
        if not self.tests:
            self.warnings.append('В описании не найдено тестов.')
        for asset in (self.checker_source, self.checker, self.interactor, self.interactor_source, self.solution, self.statement):
            if asset and asset.data is None and not asset.path.startswith('$'):
                self.warnings.append(f'Файл отсутствует: {asset.path}')
        self.warnings[:] = list(dict.fromkeys(self.warnings))
