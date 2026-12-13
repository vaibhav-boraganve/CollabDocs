from django.contrib import admin

from .models import Document, DocumentVersion


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'workspace', 'status', 'created_by', 'updated_at')
    list_filter = ('status',)
    search_fields = ('title',)


@admin.register(DocumentVersion)
class DocumentVersionAdmin(admin.ModelAdmin):
    list_display = ('document', 'version_number', 'edited_by', 'created_at')
