from rest_framework import serializers

from apps.documents.models import Document
from apps.users.serializers import UserSummarySerializer
from apps.workspaces.permissions import ALL_ROLES, require_role

from .models import Comment


class CommentSerializer(serializers.ModelSerializer):
    author = UserSummarySerializer(read_only=True)
    document = serializers.PrimaryKeyRelatedField(
        queryset=Document.objects.select_related('workspace')
    )
    parent = serializers.PrimaryKeyRelatedField(
        queryset=Comment.objects.all(), required=False, allow_null=True
    )
    reply_count = serializers.SerializerMethodField()
    replies = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = [
            'id', 'document', 'parent', 'author', 'content', 'is_resolved',
            'reply_count', 'replies', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'author', 'created_at', 'updated_at']

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is not None and not isinstance(self.instance, (list, tuple)):
            fields['document'].read_only = True
            fields['parent'].read_only = True
        return fields

    def _children_map(self):
        return self.context.get('children_map')

    def get_reply_count(self, obj):
        children_map = self._children_map()
        if children_map is not None:
            return len(children_map.get(obj.id, []))
        annotated = getattr(obj, 'reply_count', None)
        return annotated if annotated is not None else obj.replies.count()

    def get_replies(self, obj):
        children_map = self._children_map()
        if children_map is None:
            return []
        children = children_map.get(obj.id, [])
        return CommentSerializer(children, many=True, context=self.context).data

    def validate_content(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Comment content cannot be blank.')
        if len(value) > 5000:
            raise serializers.ValidationError('Comment content cannot exceed 5000 characters.')
        return value

    def validate_document(self, document):
        if not document.workspace.is_active:
            raise serializers.ValidationError('Cannot comment on documents in an inactive workspace.')
        require_role(self.context['request'].user, document.workspace_id, ALL_ROLES, 'comment')
        return document

    def validate(self, attrs):
        parent = attrs.get('parent')
        document = attrs.get('document')
        if parent is not None and document is not None and parent.document_id != document.id:
            raise serializers.ValidationError(
                {'parent': 'The parent comment belongs to a different document.'}
            )
        return attrs
