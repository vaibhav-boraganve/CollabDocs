from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.documents'

    def ready(self):
        from django.db.models.signals import post_save, pre_save

        from .models import Document
        from .signals import capture_adding_state, log_document_save

        pre_save.connect(
            capture_adding_state, sender=Document, dispatch_uid='document_capture_adding_state'
        )
        post_save.connect(
            log_document_save, sender=Document, dispatch_uid='document_post_save_audit'
        )
