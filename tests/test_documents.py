from unittest import mock

from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog
from apps.documents.models import Document, DocumentVersion

from .base import APIBase


class DocumentTests(APIBase):
    def setUp(self):
        self.alice = self.make_user('alice')
        self.bob = self.make_user('bob')
        self.viewer = self.make_user('victor')
        self.outsider = self.make_user('olga')
        self.ws = self.create_workspace(self.alice)
        self.add_member(self.alice, self.ws['id'], self.bob, 'editor')
        self.add_member(self.alice, self.ws['id'], self.viewer, 'viewer')

    def test_create_makes_version_one_and_signal_audit(self):
        doc = self.create_document(self.alice, self.ws['id'], tags=['Python', 'python', 'api'])
        self.assertEqual(doc['version_count'], 1)
        self.assertEqual(sorted(doc['tags']), ['api', 'python'])
        version = DocumentVersion.objects.get(document_id=doc['id'])
        self.assertEqual(version.version_number, 1)
        log = AuditLog.objects.get(model_name='Document', object_id=doc['id'])
        self.assertEqual((log.action, log.actor), ('created', self.alice))

    def test_update_creates_new_version_and_updated_audit(self):
        doc = self.create_document(self.alice, self.ws['id'])
        self.auth(self.bob)
        response = self.client.put(f'/api/documents/{doc["id"]}/', {
            'title': 'API Design v2', 'content': 'Edited', 'status': 'published',
            'change_note': 'Polish',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['version_count'], 2)
        self.assertEqual(response.data['last_edited_by']['username'], 'bob')

        versions = list(DocumentVersion.objects.filter(document_id=doc['id']).values_list('version_number', flat=True))
        self.assertEqual(versions, [2, 1])
        log = AuditLog.objects.filter(model_name='Document', object_id=doc['id']).first()
        self.assertEqual((log.action, log.actor), ('updated', self.bob))

    def test_version_numbers_are_per_document(self):
        a = self.create_document(self.alice, self.ws['id'])
        b = self.create_document(self.alice, self.ws['id'], title='Second doc')
        self.client.patch(f'/api/documents/{a["id"]}/', {'content': 'x'}, format='json')
        self.assertEqual(DocumentVersion.objects.filter(document_id=b['id']).get().version_number, 1)
        response = self.client.get(f'/api/documents/{a["id"]}/versions/')
        self.assertEqual([v['version_number'] for v in response.data['results']], [2, 1])

    def test_update_rolls_back_document_when_version_fails(self):
        doc = self.create_document(self.alice, self.ws['id'])
        with mock.patch(
            'apps.documents.services.DocumentVersion.objects.create',
            side_effect=IntegrityError('boom'),
        ):
            response = self.client.put(f'/api/documents/{doc["id"]}/', {'title': 'Should not stick'}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Document.objects.get(pk=doc['id']).title, 'API Design')
        self.assertFalse(AuditLog.objects.filter(object_id=doc['id'], action='updated').exists())

    def test_viewer_and_outsider_cannot_create(self):
        self.auth(self.viewer)
        response = self.client.post('/api/documents/', {'workspace': self.ws['id'], 'title': 'Nope'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.auth(self.outsider)
        response = self.client.post('/api/documents/', {'workspace': self.ws['id'], 'title': 'Nope'}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_viewer_cannot_update(self):
        doc = self.create_document(self.alice, self.ws['id'])
        self.auth(self.viewer)
        response = self.client.patch(f'/api/documents/{doc["id"]}/', {'title': 'Hack'}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_validation_errors(self):
        self.auth(self.alice)
        response = self.client.post('/api/documents/', {'workspace': self.ws['id'], 'title': ' a '}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('title', response.data['details'])
        response = self.client.post('/api/documents/', {
            'workspace': self.ws['id'], 'title': 'Okay', 'tags': ['bad!tag'],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_archived_documents_are_read_only(self):
        doc = self.create_document(self.alice, self.ws['id'], status='archived')
        response = self.client.patch(f'/api/documents/{doc["id"]}/', {'content': 'new'}, format='json')
        self.assertEqual(response.status_code, 400)
        response = self.client.patch(f'/api/documents/{doc["id"]}/', {'content': 'new', 'status': 'draft'}, format='json')
        self.assertEqual(response.status_code, 200)

    def test_list_filters_and_q_search(self):
        self.create_document(self.alice, self.ws['id'], title='Python tips', status='published', tags=['python'])
        self.create_document(self.alice, self.ws['id'], title='Roadmap', content='mentions python', status='draft')
        self.create_document(self.alice, self.ws['id'], title='Budget', status='archived', tags=['finance'])

        def titles(query):
            response = self.client.get(f'/api/documents/{query}')
            self.assertEqual(response.status_code, 200, response.data)
            return sorted(d['title'] for d in response.data['results'])

        self.assertEqual(titles('?search=python'), ['Python tips', 'Roadmap'])
        self.assertEqual(titles('?search=finance'), ['Budget'])
        self.assertEqual(titles('?status=draft,archived'), ['Budget', 'Roadmap'])
        self.assertEqual(titles('?tag=python,finance'), ['Budget', 'Python tips'])
        self.assertEqual(titles(f'?workspace={self.ws["id"]}&created_after=2000-01-01'), ['Budget', 'Python tips', 'Roadmap'])
        self.assertEqual(titles('?created_before=2000-01-01'), [])
        self.assertEqual(self.client.get('/api/documents/?status=bogus').status_code, 400)
        self.assertEqual(self.client.get('/api/documents/?workspace=not-a-uuid').status_code, 400)

    def test_outsider_cannot_see_documents(self):
        doc = self.create_document(self.alice, self.ws['id'])
        self.auth(self.outsider)
        self.assertEqual(self.client.get('/api/documents/').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/documents/{doc["id"]}/').status_code, 404)

    def test_tags_action(self):
        doc = self.create_document(self.alice, self.ws['id'])
        response = self.client.post(f'/api/documents/{doc["id"]}/tags/', {'tags': ['Django', 'API']}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['tags'], ['api', 'django'])
        response = self.client.delete(f'/api/documents/{doc["id"]}/tags/', {'tags': ['api']}, format='json')
        self.assertEqual(response.data['tags'], ['django'])
        self.auth(self.viewer)
        response = self.client.post(f'/api/documents/{doc["id"]}/tags/', {'tags': ['x']}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_delete_permissions(self):
        doc = self.create_document(self.alice, self.ws['id'])
        self.auth(self.bob)
        self.assertEqual(self.client.delete(f'/api/documents/{doc["id"]}/').status_code, 403)
        self.auth(self.alice)
        self.assertEqual(self.client.delete(f'/api/documents/{doc["id"]}/').status_code, 204)
        self.assertTrue(AuditLog.objects.filter(object_id=doc['id'], action='deleted').exists())

    def test_list_query_count_does_not_grow_with_rows(self):
        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get('/api/documents/').status_code, 200)
            return len(ctx)

        self.create_document(self.alice, self.ws['id'], tags=['a'])
        baseline = count_queries()
        for i in range(5):
            self.create_document(self.alice, self.ws['id'], title=f'Doc {i}', tags=['a', f't{i}'])
        self.assertEqual(count_queries(), baseline)

    def test_summary(self):
        self.create_document(self.alice, self.ws['id'], status='published')
        self.create_document(self.alice, self.ws['id'], title='Draft one')
        response = self.client.get('/api/documents/summary/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['totals']['total'], 2)
        self.assertEqual(response.data['totals']['published'], 1)
        self.assertEqual(response.data['by_workspace'][0]['document_count'], 2)
