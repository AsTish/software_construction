import uuid

from django.conf import settings
from django.db import models


class UploadedPackage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    file = models.FileField(upload_to='packages/')
    original_name = models.CharField(max_length=255)
    selected_format = models.CharField(max_length=30, blank=True)


class ConversionPermission(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conversion_permissions')
    source = models.CharField(max_length=30)
    target = models.CharField(max_length=30)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'source', 'target'], name='unique_conversion_direction')]
