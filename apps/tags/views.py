from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from rest_framework import permissions, status, viewsets
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.core.exceptions import ConflictError
from apps.core.filters import get_int_param
from apps.workspaces.permissions import member_workspace_ids

from .models import Tag
from .serializers import TagSerializer


class TagViewSet(viewsets.ModelViewSet):
    """
    Tags are global; document_count only counts documents the user can access.

    List filters: ?name=<icontains>  ?min_documents=<int>  ?ordering=popular|name
    Update/delete are restricted to staff users.
    """

    serializer_class = TagSerializer
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_permissions(self):
        if self.action in ('partial_update', 'destroy'):
            return [permissions.IsAdminUser()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        visible = Q(documents__workspace_id__in=member_workspace_ids(self.request.user))
        queryset = Tag.objects.annotate(
            document_count=Count('documents', filter=visible, distinct=True)
        ).order_by('name')
        if self.action != 'list':
            return queryset

        name = self.request.query_params.get('name', '').strip()
        if name:
            queryset = queryset.filter(name__icontains=name.lower())

        min_documents = get_int_param(self.request, 'min_documents', minimum=0)
        if min_documents is not None:
            queryset = queryset.filter(document_count__gte=min_documents)

        if self.request.query_params.get('ordering') == 'popular':
            queryset = queryset.order_by('-document_count', 'name')
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                tag = serializer.save()
                record_audit(
                    actor=request.user,
                    action=AuditLog.Action.CREATED,
                    model_name=AuditLog.ModelName.TAG,
                    object_id=tag.id,
                    changes={'name': tag.name},
                )
        except IntegrityError:
            raise ConflictError(f'Tag "{serializer.validated_data["name"]}" already exists.')
        tag = self.get_queryset().get(pk=tag.pk)
        return Response(self.get_serializer(tag).data, status=status.HTTP_201_CREATED)
