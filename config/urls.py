from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.audit.views import AuditLogViewSet
from apps.comments.views import CommentViewSet
from apps.documents.views import DocumentViewSet
from apps.tags.views import TagViewSet
from apps.users.views import UserViewSet
from apps.workspaces.views import WorkspaceViewSet

router = DefaultRouter()
router.register('users', UserViewSet, basename='user')
router.register('workspaces', WorkspaceViewSet, basename='workspace')
router.register('documents', DocumentViewSet, basename='document')
router.register('comments', CommentViewSet, basename='comment')
router.register('tags', TagViewSet, basename='tag')
router.register('audit-logs', AuditLogViewSet, basename='auditlog')

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include(router.urls)),
]
