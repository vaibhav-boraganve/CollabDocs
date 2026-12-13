from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

User = get_user_model()


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name']
        read_only_fields = fields


class UserSerializer(serializers.ModelSerializer):
    workspace_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'email', 'first_name', 'last_name', 'bio',
            'workspace_count', 'date_joined',
        ]
        read_only_fields = ['id', 'username', 'date_joined', 'workspace_count']

    def get_workspace_count(self, obj):
        annotated = getattr(obj, 'workspace_count', None)
        if annotated is not None:
            return annotated
        return obj.memberships.filter(workspace__is_active=True).count()

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError('This email is already used by another account.')
        return value


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'password', 'first_name', 'last_name', 'bio']
        read_only_fields = ['id']
        extra_kwargs = {'email': {'validators': []}}

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('An account with this email already exists.')
        return value

    def validate(self, attrs):
        candidate = User(
            username=attrs.get('username'),
            email=attrs.get('email'),
            first_name=attrs.get('first_name', ''),
            last_name=attrs.get('last_name', ''),
        )
        try:
            validate_password(attrs['password'], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'password': list(exc.messages)})
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(help_text='Username or email address.')
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    def validate(self, attrs):
        identifier = attrs['username'].strip()
        if '@' in identifier:
            username = (
                User.objects.filter(email__iexact=identifier)
                .values_list('username', flat=True)
                .first()
            )
        else:
            username = identifier

        user = authenticate(
            request=self.context.get('request'), username=username, password=attrs['password']
        ) if username else None
        if user is None:
            raise serializers.ValidationError('Invalid username/email or password.')
        attrs['user'] = user
        return attrs
