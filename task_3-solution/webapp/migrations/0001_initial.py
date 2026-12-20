import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name='UploadedPackage', fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('original_name', models.CharField(max_length=255)),
            ('file', models.FileField(upload_to='packages/')),
            ('selected_format', models.CharField(blank=True, max_length=30)),
            ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
        ]),
        migrations.CreateModel(name='ConversionPermission', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('source', models.CharField(max_length=30)), ('target', models.CharField(max_length=30)),
            ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='conversion_permissions', to=settings.AUTH_USER_MODEL)),
        ], options={'constraints': [models.UniqueConstraint(fields=('user', 'source', 'target'), name='unique_conversion_direction')]}),
    ]
