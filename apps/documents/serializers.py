import re

from rest_framework import serializers

from apps.users.serializers import UserSummarySerializer
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import WRITE_ROLES, require_role

from .models import Document, DocumentVersion

TAG_NAME_RE = re.compile(r'^[a-z0-9][a-z0-9 _-]{0,49}$')


def normalize_tag_names(names):
    cleaned = []
    for raw in names:
        name = ' '.join(str(raw).strip().lower().split())
        if not TAG_NAME_RE.match(name):
            raise serializers.ValidationError(
                f'Invalid tag "{raw}". Tags are 1-50 chars: letters, digits, spaces, "-" or "_".'
            )
        if name not in cleaned:
            cleaned.append(name)
    return cleaned


class WorkspaceSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Workspace
        fields = ['id', 'name']
        read_only_fields = fields


class DocumentSerializer(serializers.ModelSerializer):
    """Read representation used by all document responses."""

    workspace = WorkspaceSummarySerializer(read_only=True)
    created_by = UserSummarySerializer(read_only=True)
    last_edited_by = UserSummarySerializer(read_only=True)
    tags = serializers.SlugRelatedField(many=True, read_only=True, slug_field='name')
    version_count = serializers.IntegerField(read_only=True)
    comment_count = serializers.IntegerField(read_only=True)
    word_count = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            'id', 'workspace', 'title', 'content', 'status', 'tags', 'created_by',
            'last_edited_by', 'version_count', 'comment_count', 'word_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = fields

    def get_word_count(self, obj):
        return len(obj.content.split())


class DocumentWriteSerializer(serializers.ModelSerializer):
    workspace = serializers.PrimaryKeyRelatedField(queryset=Workspace.objects.all())
    tags = serializers.ListField(
        child=serializers.CharField(max_length=50), required=False, write_only=True
    )
    change_note = serializers.CharField(
        max_length=255, required=False, allow_blank=True, write_only=True
    )

    class Meta:
        model = Document
        fields = ['workspace', 'title', 'content', 'status', 'tags', 'change_note']

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is not None:
            fields['workspace'].read_only = True
            fields.pop('tags')
        return fields

    def validate_title(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError('Title must be at least 3 characters long.')
        return value

    def validate_workspace(self, workspace):
        if not workspace.is_active:
            raise serializers.ValidationError('Cannot add documents to an inactive workspace.')
        require_role(self.context['request'].user, workspace.id, WRITE_ROLES, 'create documents')
        return workspace

    def validate_tags(self, value):
        return normalize_tag_names(value)

    def validate(self, attrs):
        doc = self.instance
        if doc is not None and doc.status == Document.Status.ARCHIVED:
            new_status = attrs.get('status', doc.status)
            edits_body = any(
                key in attrs and attrs[key] != getattr(doc, key) for key in ('title', 'content')
            )
            if new_status == Document.Status.ARCHIVED and edits_body:
                raise serializers.ValidationError(
                    'Archived documents are read-only. Change status to "draft" or '
                    '"published" to edit the title or content.'
                )
        return attrs


class DocumentVersionSerializer(serializers.ModelSerializer):
    edited_by = UserSummarySerializer(read_only=True)

    class Meta:
        model = DocumentVersion
        fields = [
            'id', 'version_number', 'title', 'content', 'status', 'change_note',
            'edited_by', 'created_at',
        ]
        read_only_fields = fields


class DocumentTagsSerializer(serializers.Serializer):
    tags = serializers.ListField(child=serializers.CharField(max_length=50), allow_empty=False)

    def validate_tags(self, value):
        return normalize_tag_names(value)
