from django.db.models import Count, Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.filters import apply_date_range, get_list_param, get_uuid_param
from apps.workspaces.permissions import member_workspace_ids

from .models import AuditLog
from .serializers import AuditLogSerializer


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Read-only. Shows entries for workspaces the user belongs to, plus the user's own actions.

    Filters: ?action=created,updated  ?model_name=Document,Comment  ?object_id=<uuid>
             ?actor=<uuid>  ?workspace=<uuid>  ?since=<date|datetime>  ?until=<date|datetime>
    """

    serializer_class = AuditLogSerializer

    def get_queryset(self):
        user = self.request.user
        queryset = AuditLog.objects.filter(
            Q(workspace_id__in=member_workspace_ids(user)) | Q(actor=user)
        ).select_related('actor', 'workspace')
        if self.action not in ('list', 'summary'):
            return queryset

        request = self.request
        actions = get_list_param(request, 'action', choices=AuditLog.Action.values)
        if actions:
            queryset = queryset.filter(action__in=actions)

        model_names = get_list_param(request, 'model_name', choices=AuditLog.ModelName.values)
        if model_names:
            queryset = queryset.filter(model_name__in=model_names)

        for param, field in (('object_id', 'object_id'), ('actor', 'actor_id'), ('workspace', 'workspace_id')):
            value = get_uuid_param(request, param)
            if value:
                queryset = queryset.filter(**{field: value})

        return apply_date_range(queryset, request, 'timestamp', 'since', 'until')

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Counts grouped by action, model and actor (respects the same filters as list)."""
        queryset = self.get_queryset()
        by_action = queryset.values('action').annotate(count=Count('id')).order_by('-count')
        by_model = queryset.values('model_name').annotate(count=Count('id')).order_by('-count')
        top_actors = (
            queryset.filter(actor__isnull=False)
            .values('actor_id', 'actor__username')
            .annotate(count=Count('id'))
            .order_by('-count')[:5]
        )
        return Response({
            'total': queryset.count(),
            'by_action': {row['action']: row['count'] for row in by_action},
            'by_model': {row['model_name']: row['count'] for row in by_model},
            'top_actors': [
                {'id': row['actor_id'], 'username': row['actor__username'], 'count': row['count']}
                for row in top_actors
            ],
        })
