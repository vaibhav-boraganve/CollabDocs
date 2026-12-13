from rest_framework import serializers

from apps.users.serializers import UserSummarySerializer

from .models import Workspace, WorkspaceMember


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ['id', 'user', 'role', 'joined_at']
        read_only_fields = fields


class InitialMemberSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(
        choices=WorkspaceMember.Role.choices, default=WorkspaceMember.Role.VIEWER
    )


class AddMemberSerializer(serializers.Serializer):
    user_id = serializers.UUIDField(required=False)
    email = serializers.EmailField(required=False)
    role = serializers.ChoiceField(
        choices=WorkspaceMember.Role.choices, default=WorkspaceMember.Role.VIEWER
    )

    def validate(self, attrs):
        has_id, has_email = 'user_id' in attrs, 'email' in attrs
        if has_id == has_email:
            raise serializers.ValidationError('Provide exactly one of "user_id" or "email".')
        return attrs


class WorkspaceSerializer(serializers.ModelSerializer):
    owner = UserSummarySerializer(read_only=True)
    member_count = serializers.IntegerField(read_only=True)
    document_count = serializers.IntegerField(read_only=True)
    current_user_role = serializers.SerializerMethodField()
    members = InitialMemberSerializer(
        many=True,
        write_only=True,
        required=False,
        help_text='Optional collaborators to add atomically on creation.',
    )

    class Meta:
        model = Workspace
        fields = [
            'id', 'name', 'description', 'owner', 'is_active', 'member_count',
            'document_count', 'current_user_role', 'members', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'owner', 'is_active', 'created_at', 'updated_at']

    def get_current_user_role(self, obj):
        annotated = getattr(obj, 'current_user_role', None)
        if annotated is not None:
            return annotated
        request = self.context.get('request')
        if request is None:
            return None
        return (
            obj.memberships.filter(user=request.user).values_list('role', flat=True).first()
        )

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError('Workspace name must be at least 3 characters long.')

        request = self.context['request']
        owner = self.instance.owner if self.instance else request.user
        clash = Workspace.objects.filter(owner=owner, is_active=True, name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(
                f'The owner already has an active workspace named "{value}".'
            )
        return value


class WorkspaceDetailSerializer(WorkspaceSerializer):
    memberships = WorkspaceMemberSerializer(many=True, read_only=True)

    class Meta(WorkspaceSerializer.Meta):
        fields = WorkspaceSerializer.Meta.fields + ['memberships']
