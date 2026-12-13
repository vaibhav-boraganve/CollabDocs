from rest_framework import serializers

from apps.users.serializers import UserSummarySerializer

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor = UserSummarySerializer(read_only=True)
    workspace_name = serializers.CharField(source='workspace.name', read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            'id', 'actor', 'action', 'model_name', 'object_id', 'workspace',
            'workspace_name', 'changes', 'timestamp',
        ]
        read_only_fields = fields
