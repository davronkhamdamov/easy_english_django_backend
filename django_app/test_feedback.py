import uuid

from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.feedback.models import FeedbackSubmission


@override_settings(GATEWAY_SECRET='feedback-test-secret')
class FeedbackTests(APITestCase):
    submit_url = '/api/v1/feedback/'
    admin_url = '/api/v1/feedback/admin/'
    learner = {
        'HTTP_X_USER_ID': 'learner-123',
        'HTTP_X_USER_ROLE': 'student',
        'HTTP_X_GATEWAY_SECRET': 'feedback-test-secret',
    }
    admin = {**learner, 'HTTP_X_USER_ID': 'admin-123', 'HTTP_X_USER_ROLE': 'admin'}
    report = {'category': 'report', 'title': 'Audio issue', 'message': 'Playback stops early.'}

    def submit(self, **fields):
        return self.client.post(self.submit_url, {**self.report, **fields}, format='json', **self.learner)

    def test_requires_authenticated_learner_for_submission_and_admin_for_review(self):
        response = self.client.post(self.submit_url, self.report, format='json')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get(self.admin_url).status_code, 401)
        self.assertEqual(self.client.get(self.admin_url, **self.learner).status_code, 403)
        forged = {**self.admin, 'HTTP_X_GATEWAY_SECRET': 'forged'}
        self.assertEqual(self.client.get(self.admin_url, **forged).status_code, 401)

        created = self.submit()
        self.assertEqual(created.status_code, 201)
        detail_url = f"{self.admin_url}{created.data['id']}/"
        self.assertEqual(
            self.client.patch(detail_url, {'status': 'resolved'}, format='json', **self.learner).status_code,
            403,
        )

    def test_validates_submission_fields_and_uses_authenticated_submitter(self):
        for fields in (
            {'category': 'unknown'},
            {'title': '  '},
            {'title': 't' * 121},
            {'message': '\n'},
            {'message': 'm' * 4001},
        ):
            with self.subTest(fields=list(fields)):
                self.assertEqual(self.submit(**fields).status_code, 400)
        self.assertFalse(FeedbackSubmission.objects.exists())

        for category in FeedbackSubmission.Category.values:
            response = self.submit(
                category=category,
                title='  Audio issue  ',
                message='  Playback stops early.  ',
                gateway_user_id='someone-else',
                status='resolved',
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.data['status'], 'new')
            self.assertEqual(response.data['title'], self.report['title'])
            self.assertEqual(response.data['message'], self.report['message'])
        self.assertEqual(
            set(FeedbackSubmission.objects.values_list('gateway_user_id', flat=True)),
            {'learner-123'},
        )

    def test_retry_is_idempotent_per_submitter(self):
        headers = {**self.learner, 'HTTP_IDEMPOTENCY_KEY': uuid.uuid4().hex}
        created = self.client.post(self.submit_url, self.report, format='json', **headers)
        replay = self.client.post(self.submit_url, self.report, format='json', **headers)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data['id'], created.data['id'])
        self.assertEqual(FeedbackSubmission.objects.count(), 1)
        conflict = self.client.post(
            self.submit_url, {**self.report, 'title': 'Different title'}, format='json', **headers,
        )
        self.assertEqual(conflict.status_code, 409)
        other_learner = {**headers, 'HTTP_X_USER_ID': 'learner-456'}
        other = self.client.post(self.submit_url, self.report, format='json', **other_learner)
        self.assertEqual(other.status_code, 201)
        self.assertNotEqual(other.data['id'], created.data['id'])
        invalid = {**headers, 'HTTP_IDEMPOTENCY_KEY': 'invalid'}
        self.assertEqual(self.client.post(self.submit_url, self.report, format='json', **invalid).status_code, 400)

    def test_admin_filters_pages_and_changes_only_the_status(self):
        first = self.submit().data
        second = self.submit(category='suggestion', title='Dark mode').data
        third = self.submit(title='Another problem').data
        page = self.client.get(self.admin_url, {'page_size': 1}, **self.admin).data
        self.assertEqual(page['count'], 3)
        self.assertEqual(page['results'][0]['id'], third['id'])
        self.assertIsNotNone(page['next'])
        page = self.client.get(self.admin_url, {'page_size': 1, 'page': 2}, **self.admin).data
        self.assertEqual(page['results'][0]['id'], second['id'])
        self.assertEqual(page['results'][0]['gateway_user_id'], 'learner-123')

        detail_url = f"{self.admin_url}{first['id']}/"
        for data in ({}, {'status': 'invalid'}):
            self.assertEqual(self.client.patch(detail_url, data, format='json', **self.admin).status_code, 400)
        for new_status in ('in_progress', 'resolved'):
            updated = self.client.patch(
                detail_url, {'status': new_status, 'message': 'Overwrite'}, format='json', **self.admin,
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.data['status'], new_status)
            self.assertEqual(updated.data['message'], self.report['message'])
        filtered = self.client.get(
            self.admin_url, {'status': 'resolved', 'category': 'report'}, **self.admin,
        ).data
        self.assertEqual([item['id'] for item in filtered['results']], [first['id']])

    def test_account_deletion_removes_submissions(self):
        self.assertEqual(self.submit().status_code, 201)
        response = self.client.delete(
            '/internal/accounts/learner-123/', HTTP_X_GATEWAY_SECRET='feedback-test-secret',
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(FeedbackSubmission.objects.exists())
