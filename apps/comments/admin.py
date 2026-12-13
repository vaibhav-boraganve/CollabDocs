from django.contrib import admin

from .models import Comment


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('document', 'author', 'parent', 'is_resolved', 'created_at')
    list_filter = ('is_resolved',)
