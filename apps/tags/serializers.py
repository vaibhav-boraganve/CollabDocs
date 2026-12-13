from rest_framework import serializers

from apps.core.exceptions import ConflictError
from apps.documents.serializers import normalize_tag_names

from .models import Tag


class TagSerializer(serializers.ModelSerializer):
    document_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Tag
        fields = ['id', 'name', 'document_count', 'created_at']
        read_only_fields = ['id', 'document_count', 'created_at']
        extra_kwargs = {'name': {'validators': []}}

    def validate_name(self, value):
        name = normalize_tag_names([value])[0]
        clash = Tag.objects.filter(name__iexact=name)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise ConflictError(f'Tag "{name}" already exists.')
        return name
