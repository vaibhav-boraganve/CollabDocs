from io import StringIO
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog

from .base import APIBase


class CommentTests(APIBase):
    def setUp(self):
        self.alice = self.make_user('alice')
        self.bob = self.make_user('bob')
        self.outsider = self.make_user('olga')
        self.ws = self.create_workspace(self.alice)
        self.add_member(self.alice, self.ws['id'], self.bob, 'viewer')
        self.doc = self.create_document(self.alice, self.ws['id'])

    def comment(self, user, content, parent=None, document=None):
        self.auth(user)
        return self.client.post('/api/comments/', {
            'document': document or self.doc['id'], 'content': content, 'parent': parent,
        }, format='json')

    def test_threaded_comments(self):
        top = self.comment(self.alice, 'Top level').data
        reply = self.comment(self.bob, 'Reply', parent=top['id']).data
        self.comment(self.alice, 'Nested reply', parent=reply['id'])
        self.comment(self.bob, 'Second top level')

        response = self.client.get(f'/api/comments/?document={self.doc["id"]}')
        self.assertEqual(response.status_code, 200)
        results = response.data['results']
        self.assertEqual([c['content'] for c in results], ['Top level', 'Second top level'])
        self.assertEqual(results[0]['reply_count'], 1)
        self.assertEqual(results[0]['replies'][0]['replies'][0]['content'], 'Nested reply')

    def test_threaded_list_query_count_is_constant(self):
        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(f'/api/comments/?document={self.doc["id"]}')
            return len(ctx)

        top = self.comment(self.alice, 'Top').data
        baseline = count_queries()
        for i in range(4):
            reply = self.comment(self.bob, f'Reply {i}', parent=top['id']).data
            self.comment(self.alice, f'Nested {i}', parent=reply['id'])
        self.assertEqual(count_queries(), baseline)

    def test_parent_must_be_same_document(self):
        other = self.create_document(self.alice, self.ws['id'], title='Other doc')
        top = self.comment(self.alice, 'Top').data
        response = self.comment(self.alice, 'Bad', parent=top['id'], document=other['id'])
        self.assertEqual(response.status_code, 400)
        self.assertIn('parent', response.data['details'])

    def test_blank_and_outsider_comments_rejected(self):
        self.assertEqual(self.comment(self.alice, '   ').status_code, 400)
        self.assertEqual(self.comment(self.outsider, 'Hi').status_code, 403)

    def test_only_author_or_admin_can_modify(self):
        comment = self.comment(self.alice, 'Mine').data
        self.auth(self.bob)
        self.assertEqual(self.client.patch(f'/api/comments/{comment["id"]}/', {'content': 'x'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(f'/api/comments/{comment["id"]}/').status_code, 403)

        bobs = self.comment(self.bob, 'Bob says').data
        self.auth(self.alice)
        response = self.client.patch(f'/api/comments/{bobs["id"]}/', {'is_resolved': True}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['is_resolved'])

    def test_comment_writes_audit_log(self):
        comment = self.comment(self.alice, 'Logged').data
        self.assertTrue(AuditLog.objects.filter(model_name='Comment', object_id=comment['id']).exists())


class TagTests(APIBase):
    def setUp(self):
        self.alice = self.make_user('alice')
        self.ws = self.create_workspace(self.alice)

    def test_create_and_duplicate_conflict(self):
        response = self.client.post('/api/tags/', {'name': 'Backend'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['name'], 'backend')
        response = self.client.post('/api/tags/', {'name': 'BACKEND'}, format='json')
        self.assertEqual(response.status_code, 409)

    def test_document_count_only_counts_visible_docs(self):
        self.create_document(self.alice, self.ws['id'], tags=['python'])
        self.create_document(self.alice, self.ws['id'], title='Another', tags=['python', 'go'])
        response = self.client.get('/api/tags/?ordering=popular')
        self.assertEqual([(t['name'], t['document_count']) for t in response.data['results']], [('python', 2), ('go', 1)])
        self.assertEqual(self.client.get('/api/tags/?min_documents=2').data['count'], 1)

        stranger = self.make_user('stranger')
        self.auth(stranger)
        response = self.client.get('/api/tags/?name=pyth')
        self.assertEqual(response.data['results'][0]['document_count'], 0)

    def test_non_staff_cannot_delete_tags(self):
        tag = self.client.post('/api/tags/', {'name': 'temp'}, format='json').data
        self.assertEqual(self.client.delete(f'/api/tags/{tag["id"]}/').status_code, 403)


class AuditLogTests(APIBase):
    def setUp(self):
        self.alice = self.make_user('alice')
        self.ws = self.create_workspace(self.alice)
        self.doc = self.create_document(self.alice, self.ws['id'])
        self.client.patch(f'/api/documents/{self.doc["id"]}/', {'content': 'edit'}, format='json')

    def test_list_and_filters(self):
        response = self.client.get(f'/api/audit-logs/?model_name=Document&object_id={self.doc["id"]}')
        self.assertEqual([log['action'] for log in response.data['results']], ['updated', 'created'])
        self.assertEqual(self.client.get('/api/audit-logs/?action=nope').status_code, 400)
        self.assertEqual(self.client.get('/api/audit-logs/?since=2000-01-01&action=updated').data['count'], 1)

    def test_summary(self):
        response = self.client.get('/api/audit-logs/summary/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['by_model']['Document'], 2)
        self.assertEqual(response.data['top_actors'][0]['username'], 'alice')

    def test_outsider_sees_nothing(self):
        self.auth(self.make_user('stranger'))
        self.assertEqual(self.client.get('/api/audit-logs/').data['count'], 0)


class MiddlewareTests(APIBase):
    def test_request_logging_middleware_prints_line(self):
        with mock.patch('sys.stdout', new_callable=StringIO) as stdout:
            self.client.get('/api/users/me/')
        line = stdout.getvalue()
        self.assertIn('[REQUEST] GET /api/users/me/ -> 401', line)
        self.assertIn(' ms)', line)
