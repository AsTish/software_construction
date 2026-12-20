from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import shutil

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse

from conversion.model import PackageError
from conversion.plugins import PluginRegistry
from conversion.service import ConversionService
from .models import ConversionPermission, UploadedPackage


def sample_zip():
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('folder/custom.xml', '<problem short-name="test"><judging><testset name="tests"><time-limit>2000</time-limit><memory-limit>67108864</memory-limit><test-count>2</test-count><input-path-pattern>tests/%02d</input-path-pattern><answer-path-pattern>tests/%02d.a</answer-path-pattern><tests><test/><test/></tests></testset></judging></problem>')
        archive.writestr('folder/tests/01', b'one')
        archive.writestr('folder/tests/01.a', b'answer')
    return output.getvalue()


class ConversionTests(SimpleTestCase):
    def setUp(self):
        self.registry = PluginRegistry(settings.PLUGIN_DIR)
        self.service = ConversionService(self.registry)

    def test_all_directions_preserve_inputs_answers_and_limits(self):
        source = self.service.inspect(BytesIO(sample_zip()))[0]
        for target in ['PCMS2', 'KRSU', 'CATS', 'EJUDGE']:
            if target == source.format:
                converted = source
            else:
                plugin = next(item for item in self.registry.items if item.source == source.format and item.target == target)
                converted = self.service.inspect(self.service.convert(source, plugin), target)[0]
            for plugin in self.registry.for_source(target):
                with self.subTest(direction=plugin.direction):
                    package = self.service.inspect(self.service.convert(converted, plugin), plugin.target)[0].problem
                    self.assertEqual((package.time_ms, package.memory_bytes), (2000, 67108864))
                    self.assertEqual(len(package.tests), 2)
                    self.assertEqual(package.tests[0].input, b'one')
                    self.assertEqual(package.tests[0].answer, b'answer')
                    self.assertIsNone(package.tests[1].input)
                    self.assertIsNone(package.tests[1].answer)

    def test_invalid_archive_and_traversal(self):
        with self.assertRaises(PackageError):
            self.service.inspect(BytesIO(b'invalid'))
        data = BytesIO()
        with ZipFile(data, 'w') as archive:
            archive.writestr('../escape.xml', '<problem/>')
        with self.assertRaises(PackageError):
            self.service.inspect(data)

    def test_original_resource_archives(self):
        resources = settings.BASE_DIR.parent / 'resources'
        if not all((resources / f'{fmt}.zip').exists() for fmt in ('PCMS2', 'KRSU', 'CATS', 'EJUDGE')):
            self.skipTest('Оригинальные учебные ZIP не установлены.')
        for expected in ('PCMS2', 'KRSU', 'CATS', 'EJUDGE'):
            candidates = self.service.inspect(resources / f'{expected}.zip')
            for info in candidates:
                self.assertEqual(info.format, expected)
                for plugin in self.registry.for_source(expected):
                    with self.subTest(source=info.descriptor, target=plugin.target):
                        converted = self.service.inspect(self.service.convert(info, plugin), plugin.target)[0].problem
                        self.assertEqual(len(converted.tests), len(info.problem.tests))
                        self.assertEqual(converted.inputs_present, info.problem.inputs_present)
                        self.assertEqual(converted.answers_present, info.problem.answers_present)


class WebTests(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        base = Path(self.directory.name)
        module_dir = base / 'plugins'
        shutil.copytree(settings.PLUGIN_DIR, module_dir, ignore=shutil.ignore_patterns('uploaded', '__pycache__'))
        self.options = override_settings(MEDIA_ROOT=base / 'media', PLUGIN_DIR=module_dir)
        self.options.enable()
        self.addCleanup(self.options.disable)
        self.admin = get_user_model().objects.create_superuser('admin', password='admin-password-123')
        self.user = get_user_model().objects.create_user('student', password='student-password-123')

    def upload(self):
        response = self.client.post(reverse('upload'), {'package': SimpleUploadedFile('sample.zip', sample_zip()), 'source': ''})
        self.assertEqual(response.status_code, 302)
        record = UploadedPackage.objects.latest('id')
        return record

    def test_login_and_permissions(self):
        self.assertEqual(self.client.get(reverse('converter')).status_code, 302)
        self.assertTrue(self.client.login(username='student', password='student-password-123'))
        record = self.upload()
        self.assertContains(self.client.get(reverse('package', args=[record.id])), 'нет разрешенных направлений')
        self.assertEqual(self.client.get(reverse('users')).status_code, 403)
        plugin = next(item for item in PluginRegistry(settings.PLUGIN_DIR).items if item.source == 'PCMS2' and item.target == 'KRSU')
        route = reverse('convert', args=[record.id])
        self.assertEqual(self.client.post(route, {'plugin': plugin.identifier}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('permissions', args=[self.user.id]), {'directions': ['PCMS2:KRSU']}).status_code, 302)
        self.assertEqual(self.client.get(reverse('package', args=[record.id])).status_code, 404)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('package', args=[record.id])), 'PCMS2 → KRSU')
        response = self.client.post(route, {'plugin': plugin.identifier, 'descriptor': 'folder/custom.xml'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('PCMS2_to_KRSU.zip', response['Content-Disposition'])
        with ZipFile(BytesIO(b''.join(response.streaming_content))) as archive:
            self.assertEqual(archive.read('input01.txt'), b'one')
            self.assertNotIn('output02.txt', archive.namelist())
        self.client.force_login(self.admin)
        self.client.post(reverse('permissions', args=[self.user.id]), {})
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(route, {'plugin': plugin.identifier}).status_code, 403)

    def test_admin_registration_and_plugin_upload(self):
        self.client.force_login(self.admin)
        user_form = {'username': 'newstudent', 'password1': 'Unique-study-8973', 'password2': 'Unique-study-8973'}
        self.assertEqual(self.client.post(reverse('users'), user_form).status_code, 302)
        self.assertTrue(get_user_model().objects.filter(username='newstudent').exists())
        content = b'from conversion.plugins import FormatConversion\nPLUGINS = [FormatConversion("PCMS2", "KRSU", "Custom module")]\n'
        response = self.client.post(reverse('plugins'), {'plugin': SimpleUploadedFile('custom.py', content), 'trusted': 'yes'}, follow=True)
        self.assertContains(response, 'Custom module')
        record = self.upload()
        self.assertContains(self.client.get(reverse('package', args=[record.id])), 'Custom module')
        response = self.client.post(reverse('plugins'), {'plugin': SimpleUploadedFile('broken.py', b'PLUGINS = []'), 'trusted': 'yes'}, follow=True)
        self.assertContains(response, 'Не удалось подключить модуль')
        self.assertFalse((settings.PLUGIN_DIR / 'uploaded' / 'broken.py').exists())
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('plugins'), {'plugin': SimpleUploadedFile('unauthorized.py', content), 'trusted': 'yes'}).status_code, 403)

    def test_password_controls_and_user_deletion(self):
        self.assertContains(self.client.get(reverse('login')), 'aria-controls="id_password"')
        self.client.force_login(self.user)
        deletion_url = reverse('delete_user', args=[self.user.pk])
        self.assertEqual(self.client.post(deletion_url).status_code, 403)
        record = self.upload()
        file_path = Path(record.file.path)
        ConversionPermission.objects.create(user=self.user, source='PCMS2', target='KRSU')
        self.client.force_login(self.admin)
        page = self.client.get(reverse('users'))
        self.assertContains(page, 'aria-controls="id_password1"')
        self.assertContains(page, 'aria-controls="id_password2"')
        self.assertContains(page, deletion_url)
        self_url = reverse('delete_user', args=[self.admin.pk])
        self.assertNotContains(page, self_url)
        self.assertEqual(self.client.get(self_url).status_code, 403)
        self.assertEqual(self.client.post(self_url).status_code, 403)
        self.assertContains(self.client.get(deletion_url), 'Удалить пользователя?')
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(deletion_url), reverse('users'))
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertFalse(ConversionPermission.objects.filter(user_id=self.user.pk).exists())
        self.assertFalse(UploadedPackage.objects.filter(pk=record.pk).exists())
        self.assertFalse(file_path.exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.admin.pk).exists())
