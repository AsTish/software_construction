"""Format adapters built on the shared problem model from lab 2."""
from abc import ABC, abstractmethod
from pathlib import PurePosixPath
import re
from xml.etree import ElementTree as ET

from .model import Asset, Group, PackageError, Problem, Test


def expand(pattern, number):
    pattern = pattern.replace('##', f'{number:02d}').replace('%0n', f'{number:02d}')
    def substitute(match):
        width = int(match[1] or 0)
        if width > 12:
            raise PackageError('Недопустимая ширина номера теста.')
        return f'{number:0{width}d}'
    return re.sub(r'%0?(\d*)[dn]', substitute, pattern)


def numbers(spec):
    result = set()
    for part in re.split(r'[,\s]+', spec.strip()):
        if not part:
            continue
        match = re.fullmatch(r'(\d+)(?:-(\d+))?', part)
        if not match:
            raise PackageError(f'Недопустимый диапазон тестов: {part}')
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= 10000:
            raise PackageError('Номера тестов должны быть в диапазоне 1–10000.')
        result.update(range(first, last + 1))
    return sorted(result)


def parse_size(value, default_unit='B'):
    m = re.fullmatch(r'\s*(\d+)\s*([BKMG]?)B?\s*', value, re.I)
    if not m:
        raise PackageError(f'Некорректный лимит памяти: {value}')
    return int(m[1]) * 1024 ** 'BKMG'.index((m[2] or default_unit).upper())


def milliseconds(value, default_seconds=False):
    value = str(value).strip().lower()
    if value.endswith('ms'):
        return int(float(value[:-2]))
    if value.endswith('s'):
        return round(float(value[:-1]) * 1000)
    return round(float(value) * (1000 if default_seconds else 1))


def group_ids(value):
    return tuple(filter(None, re.split(r'[,\s]+', value or '')))


def ranges(members):
    if not members:
        return ''
    parts = []
    first = last = members[0]
    for member in members[1:]:
        if member == last + 1:
            last = member
        else:
            parts.append(str(first) if first == last else f'{first}-{last}')
            first = last = member
    parts.append(str(first) if first == last else f'{first}-{last}')
    return ','.join(parts)


def xml_write(archive, name, root):
    ET.indent(root, space='    ')
    archive.writestr(name, ET.tostring(root, encoding='utf-8', xml_declaration=True))


def write_asset(archive, asset, folder):
    if not asset:
        return None
    if asset.path.startswith('$'):
        return asset.path
    name = f'{folder}/{PurePosixPath(asset.path.replace(chr(92), "/")).name}'
    if asset.data is not None:
        archive.writestr(name, asset.data)
    return name


def available(*assets):
    return next((asset for asset in assets if asset and asset.data is not None), next((asset for asset in assets if asset), None))


def write_test(archive, test, input_path, answer_path):
    if test.input is not None:
        archive.writestr(input_path, test.input)
    if test.answer is not None:
        archive.writestr(answer_path, test.answer)


class Format(ABC):
    name: str

    @abstractmethod
    def recognizes(self, package, descriptor): ...

    @abstractmethod
    def read(self, package, descriptor): ...

    @abstractmethod
    def write(self, problem, archive): ...


class XMLFormat(Format):
    root_tag: str

    def recognizes(self, package, descriptor):
        return descriptor.lower().endswith('.xml') and package.xml(descriptor).tag == self.root_tag


class KrsuFormat(XMLFormat):
    name, root_tag = 'KRSU', 'testinfo'

    def read(self, package, descriptor):
        root = package.xml(descriptor)
        def value(tag, default=''):
            return (root.findtext(tag) or default).strip()

        p = Problem(value('title', PurePosixPath(descriptor).parent.name or 'KRSU'),
                    int(value('timelimit')), int(value('memorylimit')))
        checker = value('checker')
        p.checker = Asset(checker) if checker.startswith('$') else package.asset(descriptor, checker)
        p.interactor = package.asset(descriptor, value('interactor'))
        p.statement = package.asset(descriptor, value('problem'))
        solutions = [name for name in package.local_names(descriptor) if name.startswith('solutions/') and name.count('/') == 1]
        if len(solutions) == 1:
            p.solution = package.asset(descriptor, solutions[0])
        for group in root.findall('group'):
            p.groups.append(Group(group.attrib['id'], int(group.get('points', '0')), group_ids(group.get('prereq'))))
        for n, test in enumerate(root.findall('test'), 1):
            p.tests.append(Test(n, package.relative(descriptor, test.attrib['input']),
                                package.relative(descriptor, test.attrib['output']),
                                test.get('groupid'), int(test.get('points', '0'))))
        return p

    def write(self, p, archive):
        root = ET.Element('testinfo')
        checker = write_asset(archive, available(p.checker, p.checker_source), 'checker')
        for tag, value in [('checker', checker or '$fc'), ('memorylimit', p.memory_bytes),
                           ('timelimit', p.time_ms), ('testversion', 1), ('runtype', 2 if p.groups else 0)]:
            ET.SubElement(root, tag).text = str(value)
        for tag, asset in [('interactor', available(p.interactor, p.interactor_source)), ('problem', p.statement)]:
            if name := write_asset(archive, asset, tag):
                ET.SubElement(root, tag).text = name
        if p.solution and p.solution.data is not None:
            write_asset(archive, p.solution, 'solutions')
        for group in p.groups:
            ET.SubElement(root, 'group', id=group.identifier, points=str(group.points), prereq=','.join(group.prerequisites))
        for n, test in enumerate(p.tests, 1):
            inp, out = f'input{n:02d}.txt', f'output{n:02d}.txt'
            attrs = {'input': inp, 'output': out, 'points': str(test.points)}
            if test.group is not None:
                attrs['groupid'] = test.group
            ET.SubElement(root, 'test', attrs)
            write_test(archive, test, inp, out)
        xml_write(archive, 'testinfo.xml', root)


class Pcms2Format(XMLFormat):
    name, root_tag = 'PCMS2', 'problem'

    def recognizes(self, package, descriptor):
        return super().recognizes(package, descriptor) and package.xml(descriptor).find('judging') is not None

    def read(self, package, descriptor):
        root = package.xml(descriptor)
        sets = root.findall('./judging/testset') or root.findall('./judging/script/testset')
        ts = next((item for item in sets if item.get('name') == 'main'), sets[0] if sets else None)
        if ts is None:
            raise PackageError('В PCMS2 нет основного набора тестов.')
        title = root.find('./names/name')
        p = Problem(title.get('value', '') if title is not None else root.get('short-name', root.get('id', 'PCMS2')),
                    milliseconds(ts.findtext('time-limit') or ts.get('time-limit') or '1000'),
                    parse_size(ts.findtext('memory-limit') or ts.get('memory-limit') or '67108864'))
        judging = root.find('judging')
        p.input_file = ts.get('input-name', judging.get('input-file', ''))
        p.output_file = ts.get('output-name', judging.get('output-file', ''))
        ipat = ts.findtext('input-path-pattern') or ts.get('input-href') or 'tests/%02d'
        opat = ts.findtext('answer-path-pattern') or ts.get('answer-href') or 'tests/%02d.a'
        entries = []
        for child in ts:
            if child.tag == 'tests':
                entries.extend((node, node.get('group')) for node in child.findall('test'))
            elif child.tag == 'test':
                entries.append((child, child.get('group')))
            elif child.tag == 'test-group':
                gid = child.get('id', str(len(p.groups) + 1))
                p.groups.append(Group(gid, int(child.get('group-bonus', '0')), group_ids(child.get('require-groups'))))
                entries.extend((node, gid) for node in child.findall('test'))
        for g in ts.findall('./groups/group'):
            p.groups.append(Group(g.attrib['name'], int(g.get('points', '0')), tuple(x.attrib['group'] for x in g.findall('./dependencies/dependency'))))
        count = int(ts.findtext('test-count') or len(entries))
        if not 0 <= count <= 10000 or len(entries) > count:
            raise PackageError('Некорректное количество тестов PCMS2.')
        entries.extend((ET.Element('test'), None) for _ in range(count - len(entries)))
        for n, (node, gid) in enumerate(entries, 1):
            p.tests.append(Test(n, package.relative(descriptor, expand(ipat, n)),
                                package.relative(descriptor, expand(opat, n)), gid, int(node.get('points', '0'))))
        if not p.groups:
            p.groups = [Group(g) for g in sorted({t.group for t in p.tests if t.group is not None})]
        def asset(tag, attr):
            node = root.find(tag)
            return package.asset(descriptor, node.get(attr)) if node is not None else None
        p.checker = asset('./assets/checker/binary', 'path') or asset('./judging/script/verifier/binary', 'file')
        p.checker_source = asset('./assets/checker/source', 'path')
        p.interactor = asset('./assets/interactor/binary', 'path') or asset('./judging/script/interactor/binary', 'file')
        p.interactor_source = asset('./assets/interactor/source', 'path')
        p.solution = asset('./assets/solutions/solution[@tag="main"]/source', 'path')
        if p.checker and not p.checker_source:
            source = str(PurePosixPath(p.checker.path).with_suffix('.cpp'))
            if package.relative(descriptor, source) is not None:
                p.checker_source = package.asset(descriptor, source)
        if p.interactor and not p.interactor_source:
            source = str(PurePosixPath(p.interactor.path).with_suffix('.cpp'))
            if package.relative(descriptor, source) is not None:
                p.interactor_source = package.asset(descriptor, source)
        statements = [package.asset(descriptor, item.get('path')) for item in root.findall('./statements/statement')]
        p.statement = next((item for item in statements if item and item.data is not None), next(iter(statements), None))
        return p

    def write(self, p, archive):
        root = ET.Element('problem', {'short-name': re.sub(r'[^a-z0-9_-]+', '-', p.title.lower()).strip('-') or 'converted'})
        ET.SubElement(ET.SubElement(root, 'names'), 'name', language='russian', value=p.title)
        if name := write_asset(archive, p.statement, 'statements'):
            ET.SubElement(ET.SubElement(root, 'statements'), 'statement', path=name, language='russian', type='text/plain')
        judging = ET.SubElement(root, 'judging', {'input-file': p.input_file, 'output-file': p.output_file})
        ts = ET.SubElement(judging, 'testset', name='tests')
        for tag, value in [('time-limit', p.time_ms), ('memory-limit', p.memory_bytes), ('test-count', len(p.tests)),
                           ('input-path-pattern', 'tests/%02d'), ('answer-path-pattern', 'tests/%02d.a')]:
            ET.SubElement(ts, tag).text = str(value)
        tests = ET.SubElement(ts, 'tests')
        for n, test in enumerate(p.tests, 1):
            attrs = {'method': 'manual'}
            if test.group is not None:
                attrs['group'] = test.group
            if test.points:
                attrs['points'] = str(test.points)
            ET.SubElement(tests, 'test', attrs)
            write_test(archive, test, f'tests/{n:02d}', f'tests/{n:02d}.a')
        if p.groups:
            groups = ET.SubElement(ts, 'groups')
            for group in p.groups:
                node = ET.SubElement(groups, 'group', name=group.identifier, points=str(group.points))
                if group.prerequisites:
                    deps = ET.SubElement(node, 'dependencies')
                    for requirement in group.prerequisites:
                        ET.SubElement(deps, 'dependency', group=requirement)
        if p.checker or p.checker_source or p.interactor or p.interactor_source or p.solution:
            assets = ET.SubElement(root, 'assets')
            if p.checker or p.checker_source:
                checker = ET.SubElement(assets, 'checker', name='checker', type='testlib')
                if p.checker and not p.checker.path.startswith('$'):
                    ET.SubElement(checker, 'binary', path=write_asset(archive, p.checker, 'checker'), type='exe.win32')
                if p.checker_source:
                    ET.SubElement(checker, 'source', path=write_asset(archive, p.checker_source, 'checker-source'))
            if p.interactor or p.interactor_source:
                interactor = ET.SubElement(assets, 'interactor')
                if p.interactor:
                    ET.SubElement(interactor, 'binary', path=write_asset(archive, p.interactor, 'interactor'))
                if p.interactor_source:
                    ET.SubElement(interactor, 'source', path=write_asset(archive, p.interactor_source, 'interactor-source'))
            if p.solution:
                solution = ET.SubElement(ET.SubElement(assets, 'solutions'), 'solution', tag='main')
                ET.SubElement(solution, 'source', path=write_asset(archive, p.solution, 'solutions'))
        xml_write(archive, 'problem.xml', root)


class CatsFormat(XMLFormat):
    name, root_tag = 'CATS', 'CATS'

    def read(self, package, descriptor):
        node = package.xml(descriptor).find('Problem')
        if node is None:
            raise PackageError('В CATS отсутствует элемент Problem.')
        p = Problem(node.attrib['title'], milliseconds(node.attrib['tlimit'], True), parse_size(node.attrib['mlimit'], 'M'),
                    node.get('inputFile', '').replace('*STDIN', ''), node.get('outputFile', '').replace('*STDOUT', ''))
        checker = node.find('Checker')
        if checker is not None:
            p.checker_source = package.asset(descriptor, checker.attrib['src'])
        elif node.get('stdChecker'):
            p.checker = Asset('$' + node.attrib['stdChecker'])
        interactor = node.find('Interactor')
        if interactor is not None:
            p.interactor_source = package.asset(descriptor, interactor.attrib['src'])
        solution = node.find('Solution')
        if solution is not None:
            p.solution = package.asset(descriptor, solution.attrib['src'])
        sections = [''.join(item.itertext()).strip() for tag in ('ProblemStatement', 'ProblemConstraints', 'InputFormat', 'OutputFormat') for item in node.findall(tag)]
        if any(sections):
            p.statement = Asset('statement.txt', '\n\n'.join(sections).encode('utf-8'))
        definitions, defaults = {}, []
        for item in node:
            if item.tag == 'TestRange':
                rank = f"{item.attrib['from']}-{item.attrib['to']}"
            elif item.tag == 'Test':
                rank = item.attrib['rank']
            else:
                continue
            if rank == '*':
                defaults.append(item)
                continue
            for n in numbers(rank):
                definitions.setdefault(n, []).append(item)
        def content(item, n):
            if item is None or item.get('use'):
                return None
            if item.get('src'):
                return package.relative(descriptor, expand(item.attrib['src'], n))
            return (item.text or '').encode('utf-8')
        for n, items in sorted(definitions.items()):
            attrs, children = {}, {}
            for item in defaults + items:
                attrs.update(item.attrib)
                children.update({child.tag: child for child in item})
            p.tests.append(Test(n, content(children.get('In'), n), content(children.get('Out'), n),
                                attrs.get('group'), int(attrs.get('points', '0'))))
        group_sets = {}
        for group in node.findall('Testset'):
            group_sets[group.attrib['name']] = set(numbers(group.attrib['tests']))
        for group in node.findall('Testset'):
            gid = group.attrib['name']
            depends = set(numbers(group.get('depends_on', '')))
            prereqs = tuple(name for name, members in group_sets.items() if name != gid and members and members <= depends)
            p.groups.append(Group(gid, int(group.get('points', '0')), prereqs))
            members = group_sets[gid]
            for test in p.tests:
                if test.number in members:
                    test.group = gid
        if not p.tests:
            for sample in node.findall('Sample'):
                for n in numbers(sample.attrib['rank']):
                    p.tests.append(Test(n, content(sample.find('SampleIn'), n), content(sample.find('SampleOut'), n)))
        if node.find('.//Out[@use]') is not None:
            p.warnings.append('Часть ответов CATS генерируется эталонным решением. Код из архива не запускается.')
        return p

    def write(self, p, archive):
        root = ET.Element('CATS', version='1.9')
        node = ET.SubElement(root, 'Problem', title=p.title, lang='ru', tlimit=f'{p.time_ms/1000:g}',
                             mlimit=f'{p.memory_bytes}B', inputFile=p.input_file or '*STDIN', outputFile=p.output_file or '*STDOUT')
        if p.statement and p.statement.data:
            ET.SubElement(node, 'ProblemStatement').text = p.statement.data.decode('utf-8', 'replace')
        checker = available(p.checker_source, p.checker)
        if checker and not checker.path.startswith('$'):
            ET.SubElement(node, 'Checker', name='checker', src=write_asset(archive, checker, 'checker'), style='testlib')
        elif checker:
            node.set('stdChecker', checker.path.removeprefix('$') if checker.path != '$fc' else 'strs')
        if interactor := available(p.interactor_source, p.interactor):
            ET.SubElement(node, 'Interactor', name='interactor', src=write_asset(archive, interactor, 'interactor'))
            ET.SubElement(node, 'Run', method='interactive')
        if p.solution:
            ET.SubElement(node, 'Solution', name='solution', src=write_asset(archive, p.solution, 'solutions'))
        for n, test in enumerate(p.tests, 1):
            inp, out = f'tests/{n:02d}', f'tests/{n:02d}.a'
            item = ET.SubElement(node, 'Test', rank=str(n), points=str(test.points))
            ET.SubElement(item, 'In', src=inp)
            if test.answer is None and p.solution and p.solution.data is not None:
                ET.SubElement(item, 'Out', use='solution')
            else:
                ET.SubElement(item, 'Out', src=out)
            write_test(archive, test, inp, out)
        memberships = {group.identifier: [i for i, test in enumerate(p.tests, 1) if test.group == group.identifier] for group in p.groups}
        for group in p.groups:
            members = ranges(memberships[group.identifier])
            if members:
                attrs = {'name': group.identifier, 'tests': members, 'points': str(group.points)}
                if group.prerequisites:
                    dependencies = sorted({n for gid in group.prerequisites for n in memberships.get(gid, [])})
                    if dependencies:
                        attrs['depends_on'] = ranges(dependencies)
                ET.SubElement(node, 'Testset', attrs)
        xml_write(archive, 'problem.xml', root)


def cfg_options(text):
    match = re.search(r'^\s*\[problem\]\s*$(.*?)(?=^\s*\[|\Z)', text, re.M | re.S | re.I)
    if not match:
        return None
    result = {}
    for line in match[1].splitlines():
        pair = re.match(r'^\s*(\w+)\s*=\s*("(?:[^"\\]|\\.)*"|[^#]*?)\s*(?:#.*)?$', line)
        if pair:
            result[pair[1]] = pair[2].strip().strip('"').replace('\\"', '"')
    return result


def cfg_value(text):
    return '"' + str(text).replace('\\', '\\\\').replace('"', '\\"').replace('\n', ' ').replace('\r', ' ') + '"'


class EjudgeFormat(Format):
    name = 'EJUDGE'

    def recognizes(self, package, descriptor):
        return descriptor.lower().endswith('.cfg') and cfg_options(package.text(descriptor)) is not None

    def read(self, package, descriptor):
        opt = cfg_options(package.text(descriptor))
        if not opt or 'time_limit' not in opt or 'max_vm_size' not in opt:
            raise PackageError('В EJUDGE отсутствуют обязательные лимиты.')
        p = Problem(opt.get('long_name', opt.get('internal_name', 'EJUDGE')),
                    milliseconds(opt['time_limit'], True), parse_size(opt['max_vm_size']),
                    opt.get('input_file', ''), opt.get('output_file', ''))
        ipat, opat = opt.get('test_pat', '%02d'), opt.get('corr_pat', '%02d.a')
        local = list(package.local_names(descriptor))
        tests_dir = 'tests/' if any(name.startswith('tests/') for name in local) else ''
        valuer = next((name for name in local if '/' not in name and name.endswith('.cfg') and re.search(r'\bgroup\s+\d+\s*\{', package.relative(descriptor, name).decode('utf-8', 'replace'))), None)
        assignments, scores, declared = {}, {}, set()
        if valuer:
            text = package.relative(descriptor, valuer).decode('utf-8', 'replace')
            text = re.sub(r'#.*', '', text)
            for gid, body in re.findall(r'group\s+(\d+)\s*\{(.*?)\}', text, re.S):
                props = dict(re.findall(r'(\w+)\s+([^;]+);', body))
                members = numbers(props.get('tests', ''))
                declared.update(members)
                p.groups.append(Group(gid, int(props.get('score', '0')), group_ids(props.get('requires'))))
                for n in members:
                    assignments[n] = gid
                    scores[n] = int(props.get('test_score', '0'))
        escaped = re.sub(r'%0?\d*[dn]', lambda _: r'(\d+)', re.escape(ipat))
        for name in local:
            match = re.fullmatch(re.escape(tests_dir) + escaped, name)
            if match:
                declared.add(int(match[1]))
        if 'test_count' in opt:
            count = int(opt['test_count'])
            if not 0 <= count <= 10000:
                raise PackageError('Некорректное количество тестов EJUDGE.')
            declared.update(range(1, count + 1))
        if 'test_score_list' in opt:
            for n, score in enumerate(opt['test_score_list'].split(), 1):
                declared.add(n)
                scores[n] = int(score)
        for n in sorted(declared):
            p.tests.append(Test(n, package.relative(descriptor, tests_dir + expand(ipat, n)),
                                package.relative(descriptor, tests_dir + expand(opat, n)), assignments.get(n), scores.get(n, 0)))
        if check := opt.get('check_cmd'):
            p.checker = package.asset(descriptor, check)
            src = next((name for name in local if name in [check + suffix for suffix in ('.cpp', '.c', '.pas', '.py')]), None)
            p.checker_source = package.asset(descriptor, src)
        p.interactor = package.asset(descriptor, opt.get('interactor_cmd'))
        p.solution = package.asset(descriptor, opt.get('solution_cmd'))
        p.statement = package.asset(descriptor, opt.get('statement_file'))
        return p

    def write(self, p, archive):
        opts = {'use_stdin': int(not p.input_file), 'use_stdout': int(not p.output_file), 'use_corr': 1,
                'time_limit': f'{p.time_ms/1000:g}', 'max_vm_size': p.memory_bytes, 'long_name': cfg_value(p.title),
                'test_pat': '"%02d"', 'corr_pat': '"%02d.a"', 'test_count': len(p.tests)}
        if any(test.points for test in p.tests):
            opts['test_score_list'] = cfg_value(' '.join(str(test.points) for test in p.tests))
        if p.input_file:
            opts['input_file'] = cfg_value(p.input_file)
        if p.output_file:
            opts['output_file'] = cfg_value(p.output_file)
        for key, asset, folder in [('check_cmd', available(p.checker, p.checker_source), 'checker'),
                                   ('interactor_cmd', available(p.interactor, p.interactor_source), 'interactor'),
                                   ('solution_cmd', p.solution, 'solutions'), ('statement_file', p.statement, 'statements')]:
            if asset and not asset.path.startswith('$'):
                opts[key] = cfg_value(write_asset(archive, asset, folder))
        archive.writestr('problem.cfg', '[problem]\n' + '\n'.join(f'{key} = {value}' for key, value in opts.items()) + '\n')
        group_map = {group.identifier: str(i) for i, group in enumerate(p.groups)}
        groups = []
        for group in p.groups:
            members = [n for n, test in enumerate(p.tests, 1) if test.group == group.identifier]
            if not members:
                continue
            lines = [f'group {group_map[group.identifier]} {{', f'    tests {ranges(members)};', f'    score {group.points};']
            requires = [group_map[g] for g in group.prerequisites if g in group_map]
            if requires:
                lines.append(f'    requires {",".join(requires)};')
            lines.append('}')
            groups.append('\n'.join(lines))
        if groups:
            archive.writestr('valuer.cfg', '\n\n'.join(groups) + '\n')
        for n, test in enumerate(p.tests, 1):
            write_test(archive, test, f'tests/{n:02d}', f'tests/{n:02d}.a')


FORMATS = {fmt.name: fmt for fmt in (KrsuFormat(), Pcms2Format(), CatsFormat(), EjudgeFormat())}
