from apps.audit.models import AuditLog
from apps.workspaces.models import Workspace, WorkspaceMember

from .base import APIBase


class WorkspaceTests(APIBase):
    def setUp(self):
        self.alice = self.make_user('alice')
        self.bob = self.make_user('bob')
        self.carol = self.make_user('carol')

    def test_create_adds_owner_as_admin_atomically(self):
        data = self.create_workspace(self.alice)
        self.assertEqual(data['current_user_role'], 'admin')
        self.assertEqual(data['member_count'], 1)
        membership = WorkspaceMember.objects.get(workspace_id=data['id'])
        self.assertEqual((membership.user, membership.role), (self.alice, 'admin'))
        self.assertTrue(AuditLog.objects.filter(object_id=data['id'], action='created').exists())

    def test_create_with_initial_members(self):
        data = self.create_workspace(
            self.alice, members=[{'email': 'bob@example.com', 'role': 'editor'}]
        )
        self.assertEqual(data['member_count'], 2)
        roles = {m['user']['username']: m['role'] for m in data['memberships']}
        self.assertEqual(roles, {'alice': 'admin', 'bob': 'editor'})

    def test_create_rolls_back_when_member_email_unknown(self):
        self.auth(self.alice)
        response = self.client.post('/api/workspaces/', {
            'name': 'Rollback Demo',
            'members': [{'email': 'bob@example.com'}, {'email': 'ghost@example.com'}],
        }, format='json')
        self.assertEqual(response.status_code, 404)
        self.assertIn('rolled back', response.data['error'])
        self.assertFalse(Workspace.objects.filter(name='Rollback Demo').exists())
        self.assertEqual(WorkspaceMember.objects.count(), 0)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_create_rolls_back_on_duplicate_member(self):
        self.auth(self.alice)
        response = self.client.post('/api/workspaces/', {
            'name': 'Dup Demo', 'members': [{'email': 'alice@example.com'}],
        }, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Workspace.objects.filter(name='Dup Demo').exists())

    def test_name_validation(self):
        self.create_workspace(self.alice, name='Engineering')
        response = self.client.post('/api/workspaces/', {'name': 'engineering'}, format='json')
        self.assertEqual(response.status_code, 400)
        response = self.client.post('/api/workspaces/', {'name': 'ab'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_add_member_and_duplicate_returns_409(self):
        ws = self.create_workspace(self.alice)
        self.add_member(self.alice, ws['id'], self.bob, 'editor')
        response = self.client.post(
            f'/api/workspaces/{ws["id"]}/members/', {'email': 'bob@example.com'}, format='json'
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn('already a member', response.data['error'])

    def test_add_unknown_member_returns_404(self):
        ws = self.create_workspace(self.alice)
        response = self.client.post(
            f'/api/workspaces/{ws["id"]}/members/', {'email': 'nobody@example.com'}, format='json'
        )
        self.assertEqual(response.status_code, 404)

    def test_only_admin_can_add_members(self):
        ws = self.create_workspace(self.alice)
        self.add_member(self.alice, ws['id'], self.bob, 'editor')
        self.auth(self.bob)
        response = self.client.post(
            f'/api/workspaces/{ws["id"]}/members/', {'user_id': str(self.carol.id)}, format='json'
        )
        self.assertEqual(response.status_code, 403)

    def test_non_member_cannot_see_workspace(self):
        ws = self.create_workspace(self.alice)
        self.auth(self.bob)
        self.assertEqual(self.client.get(f'/api/workspaces/{ws["id"]}/').status_code, 404)
        self.assertEqual(self.client.get('/api/workspaces/').data['count'], 0)

    def test_list_filters(self):
        self.create_workspace(self.alice, name='Engineering')
        self.create_workspace(self.alice, name='Marketing')
        response = self.client.get('/api/workspaces/?name=market')
        self.assertEqual([w['name'] for w in response.data['results']], ['Marketing'])
        response = self.client.get('/api/workspaces/?created_after=2000-01-01&role=admin')
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(self.client.get('/api/workspaces/?created_before=2000-01-01').data['count'], 0)

    def test_soft_delete(self):
        ws = self.create_workspace(self.alice)
        self.assertEqual(self.client.delete(f'/api/workspaces/{ws["id"]}/').status_code, 204)
        self.assertFalse(Workspace.objects.get(pk=ws['id']).is_active)
        self.assertEqual(self.client.get('/api/workspaces/').data['count'], 0)
        self.assertEqual(self.client.get('/api/workspaces/?is_active=false').data['count'], 1)

    def test_stats(self):
        ws = self.create_workspace(self.alice)
        self.add_member(self.alice, ws['id'], self.bob, 'viewer')
        doc = self.create_document(self.alice, ws['id'], tags=['python'], status='published')
        self.client.put(f'/api/documents/{doc["id"]}/', {'title': 'API Design v2'}, format='json')
        self.client.post('/api/comments/', {'document': doc['id'], 'content': 'Nice'}, format='json')

        response = self.client.get(f'/api/workspaces/{ws["id"]}/stats/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['members']['total'], 2)
        self.assertEqual(response.data['members']['viewers'], 1)
        self.assertEqual(response.data['documents']['published'], 1)
        self.assertEqual(response.data['total_versions'], 2)
        self.assertEqual(response.data['comments']['total'], 1)
        self.assertEqual(response.data['top_tags'][0]['name'], 'python')
        self.assertEqual(response.data['top_contributors'][0]['edit_count'], 2)
