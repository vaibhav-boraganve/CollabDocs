from django.db import transaction

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.tags.models import Tag

from .models import Document, DocumentVersion


def _create_version(document, user, change_note=''):
    return DocumentVersion.objects.create(
        document=document,
        version_number=document.versions.count() + 1,
        title=document.title,
        content=document.content,
        status=document.status,
        change_note=change_note,
        edited_by=user,
    )


def attach_tags(document, tag_names, actor):
    tags = []
    for name in tag_names:
        tag, created = Tag.objects.get_or_create(name=name)
        if created:
            record_audit(
                actor=actor,
                action=AuditLog.Action.CREATED,
                model_name=AuditLog.ModelName.TAG,
                object_id=tag.id,
                changes={'name': name},
            )
        tags.append(tag)
    document.tags.add(*tags)
    return tags


def create_document(*, user, workspace, title, content='', status=Document.Status.DRAFT,
                    tags=None, change_note=''):
    """Document row, version 1, tags and the post_save AuditLog all commit or roll back together."""
    with transaction.atomic():
        document = Document.objects.create(
            workspace=workspace,
            title=title,
            content=content,
            status=status,
            created_by=user,
            last_edited_by=user,
        )
        _create_version(document, user, change_note or 'Initial version')
        if tags:
            attach_tags(document, tags, actor=user)
    return document


def update_document(*, document_id, user, change_note='', **fields):
    """Every save produces a new DocumentVersion in the same transaction."""
    with transaction.atomic():
        document = Document.objects.select_for_update().get(pk=document_id)
        for key, value in fields.items():
            setattr(document, key, value)
        document.last_edited_by = user
        document.save()
        _create_version(document, user, change_note)
    return document


def delete_document(*, document, actor):
    with transaction.atomic():
        record_audit(
            actor=actor,
            action=AuditLog.Action.DELETED,
            model_name=AuditLog.ModelName.DOCUMENT,
            object_id=document.id,
            workspace=document.workspace,
            changes={'title': document.title},
        )
        document.delete()
