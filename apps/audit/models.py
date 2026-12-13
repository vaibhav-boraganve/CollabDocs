import uuid

from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    class Action(models.TextChoices):
        CREATED = 'created', 'Created'
        UPDATED = 'updated', 'Updated'
        DELETED = 'deleted', 'Deleted'

    class ModelName(models.TextChoices):
        WORKSPACE = 'Workspace', 'Workspace'
        WORKSPACE_MEMBER = 'WorkspaceMember', 'Workspace member'
        DOCUMENT = 'Document', 'Document'
        COMMENT = 'Comment', 'Comment'
        TAG = 'Tag', 'Tag'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs',
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    model_name = models.CharField(max_length=50, choices=ModelName.choices)
    object_id = models.UUIDField()
    workspace = models.ForeignKey(
        'workspaces.Workspace',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs',
    )
    changes = models.JSONField(default=dict, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-timestamp']
        indexes = [models.Index(fields=['model_name', 'object_id'])]

    def __str__(self):
        return f'{self.actor} {self.action} {self.model_name} {self.object_id}'
