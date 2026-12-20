from pathlib import Path
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from conversion.archive import MAX_UPLOAD
from conversion.model import PackageError
from conversion.plugins import PluginRegistry
from conversion.service import ConversionService
from .models import ConversionPermission, UploadedPackage

logger = logging.getLogger(__name__)
User = get_user_model()


def registry():
    return PluginRegistry(settings.PLUGIN_DIR)


def is_admin(user):
    return user.is_authenticated and user.is_staff


def admin_only(view):
    def authorized(user):
        if not is_admin(user):
            raise PermissionDenied
        return True
    return login_required(user_passes_test(authorized)(view))


def permitted_plugins(user, catalog, source):
    options = catalog.for_source(source)
    if is_admin(user):
        return options
    allowed = set(user.conversion_permissions.filter(source=source).values_list('target', flat=True))
    return [option for option in options if option.target in allowed]


@login_required
def converter(request):
    catalog = registry()
    return render(request, 'converter.html', {'formats': sorted(catalog.adapters)})


@login_required
@require_POST
def upload(request):
    catalog = registry()
    uploaded = request.FILES.get('package')
    selected = request.POST.get('source', '')
    try:
        if uploaded is None or not uploaded.name.lower().endswith('.zip'):
            raise PackageError('Выберите ZIP-архив.')
        if uploaded.size > MAX_UPLOAD:
            raise PackageError('Размер ZIP не должен превышать 32 МБ.')
        if selected and selected not in catalog.adapters:
            raise PackageError('Неизвестный исходный формат.')
        ConversionService(catalog).inspect(uploaded, selected or None)
        uploaded.seek(0)
        record = UploadedPackage.objects.create(owner=request.user, file=uploaded,
                                                original_name=Path(uploaded.name).name, selected_format=selected)
    except PackageError as error:
        messages.error(request, str(error))
        return redirect('converter')
    return redirect('package', uid=record.id)


def open_package(request, uid, catalog):
    record = get_object_or_404(UploadedPackage, id=uid, owner=request.user)
    with record.file.open('rb') as source:
        candidates = ConversionService(catalog).inspect(source, record.selected_format or None)
    selection = request.POST.get('descriptor') if request.method == 'POST' else request.GET.get('descriptor')
    chosen = next((item for item in candidates if item.descriptor == selection), None)
    if selection and chosen is None:
        raise PackageError('Выбранное описание отсутствует в пакете.')
    return record, candidates, chosen or candidates[0]


@login_required
def package(request, uid):
    catalog = registry()
    try:
        record, candidates, chosen = open_package(request, uid, catalog)
    except (PackageError, OSError) as error:
        messages.error(request, str(error))
        return redirect('converter')
    plugins = permitted_plugins(request.user, catalog, chosen.format)
    return render(request, 'package.html', {'record': record, 'candidates': candidates, 'chosen': chosen,
                                           'plugins': plugins, 'problem': chosen.problem})


@login_required
@require_POST
def convert(request, uid):
    catalog = registry()
    try:
        record, candidates, chosen = open_package(request, uid, catalog)
        plugin = catalog.get(request.POST.get('plugin'))
        if plugin is None or plugin not in permitted_plugins(request.user, catalog, chosen.format):
            raise PermissionDenied('Конвертация по этому направлению не разрешена.')
        result = ConversionService(catalog).convert(chosen, plugin)
    except PermissionDenied:
        raise
    except PackageError as error:
        messages.error(request, str(error))
        return redirect('package', uid=uid)
    except Exception:
        logger.exception('Conversion failed')
        messages.error(request, 'Конвертация завершилась ошибкой. Проверьте пакет и модуль.')
        return redirect('package', uid=uid)
    return FileResponse(result, as_attachment=True, filename=f'{plugin.source}_to_{plugin.target}.zip', content_type='application/zip')


@admin_only
def users(request):
    catalog = registry()
    form = UserCreationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        messages.success(request, f'Пользователь {user.username} создан. Назначьте ему права.')
        return redirect('permissions', user_id=user.pk)
    accounts = User.objects.order_by('username').prefetch_related('conversion_permissions')
    return render(request, 'users.html', {'accounts': accounts, 'form': form, 'directions': catalog.directions()})


@admin_only
def permissions(request, user_id):
    account = get_object_or_404(User, pk=user_id)
    if account.is_staff:
        messages.info(request, 'Администратору доступны все подключенные направления.')
        return redirect('users')
    directions = registry().directions()
    choices = {f'{source}:{target}': (source, target) for source, target in directions}
    if request.method == 'POST':
        selected = set(request.POST.getlist('directions'))
        if not selected.issubset(choices):
            raise PermissionDenied
        with transaction.atomic():
            account.conversion_permissions.all().delete()
            ConversionPermission.objects.bulk_create([ConversionPermission(user=account, source=choices[key][0],
                                                                           target=choices[key][1]) for key in selected])
        messages.success(request, 'Права сохранены.')
        return redirect('users')
    allowed = set(account.conversion_permissions.values_list('source', 'target'))
    rows = [{'key': key, 'source': source, 'target': target, 'checked': (source, target) in allowed}
            for key, (source, target) in choices.items()]
    return render(request, 'permissions.html', {'account': account, 'directions': rows})


def delete_package_files(files):
    for storage, name in files:
        try:
            storage.delete(name)
        except OSError:
            logger.exception('Could not remove deleted user package: %s', name)


@admin_only
@require_http_methods(['GET', 'POST'])
def delete_user(request, user_id):
    if user_id == request.user.pk:
        raise PermissionDenied('Нельзя удалить собственную учетную запись.')
    account = get_object_or_404(User, pk=user_id)
    if request.method == 'GET':
        return render(request, 'delete_user.html', {'account': account})
    username = account.username
    with transaction.atomic():
        packages = UploadedPackage.objects.filter(owner=account)
        files = [(package.file.storage, package.file.name) for package in packages if package.file.name]
        account.delete()
        transaction.on_commit(lambda: delete_package_files(files))
    messages.success(request, f'Пользователь {username} удален.')
    return redirect('users')


@admin_only
def plugins(request):
    catalog = registry()
    if request.method == 'POST':
        uploaded = request.FILES.get('plugin')
        try:
            if uploaded is None:
                raise PackageError('Выберите файл Python-модуля.')
            if uploaded.size > 128 * 1024:
                raise PackageError('Размер плагина превышает 128 КБ.')
            if request.POST.get('trusted') != 'yes':
                raise PackageError('Подтвердите, что источник Python-модуля вам известен.')
            catalog.install(uploaded.name, uploaded.read())
        except PackageError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f'{uploaded.name} подключен.')
        return redirect('plugins')
    return render(request, 'plugins.html', {'plugins': catalog.items, 'errors': catalog.errors})
