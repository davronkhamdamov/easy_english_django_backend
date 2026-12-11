from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.identity.models import User
from django_app.features.vocabulary.models import VocabularyTestCategory, VocabularyTestWord


@override_settings(GATEWAY_SECRET='test-gateway-secret')
class VocabularyTestsAPI(APITestCase):
    catalog = '/api/v1/vocabulary/tests/'
    admin_categories = '/api/v1/vocabulary/admin/test-categories/'
    admin = {
        'HTTP_X_USER_ID': 'admin-1',
        'HTTP_X_USER_ROLES': 'admin',
        'HTTP_X_GATEWAY_SECRET': 'test-gateway-secret',
    }
    word = {
        'word': 'run',
        'part_of_speech': 'verb',
        'context_sentence': 'She runs the research laboratory.',
        'highlighted_word': 'runs',
        'options': ['Move fast', 'Manage', 'Flow', 'Campaign'],
        'correct_option_index': 1,
        'explanation': 'Here, runs means manages the laboratory.',
    }

    def make_category(self, **fields):
        response = self.client.post(self.admin_categories, {'title': 'Academic verbs', **fields}, **self.admin)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data['id']

    def test_admin_content_reaches_mobile_after_publication(self):
        category_id = self.make_category(description='Words in context')
        admin_detail = f'{self.admin_categories}{category_id}/'
        words = f'{admin_detail}words/'
        mobile_detail = f'{self.catalog}{category_id}/'

        created = self.client.post(words, self.word, format='json', **self.admin)
        self.assertEqual(created.status_code, 201, created.data)
        word_detail = f"{words}{created.data['id']}/"
        self.assertEqual(self.client.get(admin_detail, **self.admin).data['word_count'], 1)
        self.assertEqual(self.client.get(self.catalog).data, [])
        self.assertEqual(self.client.get(mobile_detail).status_code, 404)

        missing_lesson = self.client.patch(admin_detail, {'is_published': True}, format='json', **self.admin)
        self.assertEqual(missing_lesson.status_code, 400)
        self.assertIn('lesson_id', missing_lesson.data)

        lesson_id = 'vocab_everyday_actions'
        published = self.client.patch(admin_detail, {'is_published': True, 'lesson_id': lesson_id},
                                      format='json', **self.admin)
        self.assertEqual(published.status_code, 200, published.data)
        self.assertEqual(published.data['lesson_title'], 'Everyday Actions')
        catalog = self.client.get(self.catalog).data
        self.assertEqual(catalog, [{
            'id': category_id, 'title': 'Academic verbs', 'description': 'Words in context', 'word_count': 1,
        }])
        self.assertEqual(self.client.get(mobile_detail).data['words'], [created.data])
        self.assertEqual(self.client.get(self.catalog, {'lesson_id': lesson_id}).data, catalog)
        self.assertEqual(self.client.get(self.catalog, {'lesson_id': 'vocab_getting_around'}).data, [])

        updated = self.client.patch(word_detail, {'explanation': 'It means she is in charge.'},
                                    format='json', **self.admin)
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(self.client.get(mobile_detail).data['words'][0]['explanation'],
                         'It means she is in charge.')

        self.client.patch(admin_detail, {'is_published': False}, format='json', **self.admin)
        self.assertEqual(self.client.get(mobile_detail).status_code, 404)
        self.client.patch(admin_detail, {'is_published': True}, format='json', **self.admin)
        self.assertEqual(self.client.delete(word_detail, **self.admin).status_code, 204)
        self.assertEqual(self.client.get(self.catalog).data, [])
        self.assertEqual(self.client.delete(admin_detail, **self.admin).status_code, 204)

    def test_lesson_links_can_be_reassigned_and_survive_lesson_deletion(self):
        lesson_id = 'vocab_everyday_actions'
        other_lesson_id = 'vocab_getting_around'
        wrong_type = GrammarTopicModel.objects.create(id='g_test', title='Grammar topic')
        category_id = self.make_category(lesson_id=lesson_id)
        detail = f'{self.admin_categories}{category_id}/'
        self.client.post(f'{detail}words/', self.word, format='json', **self.admin)

        invalid = self.client.patch(detail, {'lesson_id': wrong_type.pk}, format='json', **self.admin)
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('lesson_id', invalid.data)
        self.assertEqual(self.client.get(self.catalog, {'lesson_id': lesson_id}).data, [])

        moved = self.client.patch(detail, {'is_published': True, 'lesson_id': other_lesson_id},
                                  format='json', **self.admin)
        self.assertEqual(moved.status_code, 200, moved.data)
        self.assertEqual(self.client.get(self.catalog, {'lesson_id': lesson_id}).data, [])
        linked = self.client.get(self.catalog, {'lesson_id': other_lesson_id}).data
        self.assertEqual([test['id'] for test in linked], [category_id])

        GrammarTopicModel.objects.filter(id=other_lesson_id).delete()
        self.assertEqual(self.client.get(self.catalog, {'lesson_id': other_lesson_id}).data, [])
        remaining = self.client.get(detail, **self.admin).data
        self.assertIsNone(remaining['lesson_id'])
        self.assertEqual(remaining['word_count'], 1)

    def test_admin_routes_require_admin_role(self):
        self.assertEqual(self.client.get(self.admin_categories).status_code, 401)
        self.assertEqual(self.client.get(self.admin_categories, **{
            **self.admin, 'HTTP_X_GATEWAY_SECRET': 'incorrect',
        }).status_code, 401)
        student = {**self.admin, 'HTTP_X_USER_ID': 'student-1', 'HTTP_X_USER_ROLES': 'student'}
        self.assertEqual(self.client.get(self.admin_categories, **student).status_code, 403)
        self.assertEqual(self.client.post(self.admin_categories, {'title': 'Forbidden'}, **student).status_code, 403)
        category_id = self.make_category()
        words = f'{self.admin_categories}{category_id}/words/'
        self.assertEqual(self.client.post(words, self.word, format='json', **student).status_code, 403)

    def test_context_answers_are_graded_and_credited_once_per_learner(self):
        lesson = GrammarTopicModel.objects.create(id='context-test-lesson', type='vocabulary', title='Context')
        category = VocabularyTestCategory.objects.create(title='Academic verbs', is_published=True, lesson=lesson)
        question = VocabularyTestWord.objects.create(category=category, **self.word)
        route = f'{self.catalog}{category.pk}/submit/'
        overview = '/api/v1/dashboard/overview/'
        correct_answer = {'answers': {str(question.pk): 1}}
        self.assertEqual(self.client.post(route, correct_answer, format='json').status_code, 401)

        user = User.objects.create_user(username='vocab_student', email='vocab@example.test')
        self.client.force_authenticate(user)
        unknown = {'answers': {'unknown': 1}}
        self.assertEqual(self.client.post(route, unknown, format='json').status_code, 400)
        wrong = {'answers': {str(question.pk): 0}}
        self.assertEqual(self.client.post(route, wrong, format='json').status_code, 204)
        self.assertEqual(
            self.client.get(overview).data['skill_progress']['vocabulary']['correct_context_answers'], 0,
        )
        for _ in range(2):
            self.assertEqual(self.client.post(route, correct_answer, format='json').status_code, 204)
        self.assertEqual(
            self.client.get(overview).data['skill_progress']['vocabulary']['correct_context_answers'], 1,
        )

        other = User.objects.create_user(username='other_vocab_student', email='other-vocab@example.test')
        self.client.force_authenticate(other)
        self.assertEqual(
            self.client.get(overview).data['skill_progress']['vocabulary']['correct_context_answers'], 0,
        )

    def test_word_validation_and_category_scoping(self):
        first = self.make_category()
        second = self.make_category(title='Travel')
        words = f'{self.admin_categories}{first}/words/'
        for field, invalid in (
            ('options', ['Same', ' same ', 'Three', 'Four']),
            ('options', ['Only one']),
            ('correct_option_index', 4),
            ('highlighted_word', 'missing'),
            ('context_sentence', '   '),
        ):
            with self.subTest(field=field, value=invalid):
                response = self.client.post(words, {**self.word, field: invalid}, format='json', **self.admin)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)

        created = self.client.post(words, self.word, format='json', **self.admin)
        self.assertEqual(created.status_code, 201)
        word_id = created.data['id']
        self.assertEqual(self.client.delete(f'{self.admin_categories}{second}/words/{word_id}/',
                                            **self.admin).status_code, 404)
        invalid_patch = self.client.patch(f'{words}{word_id}/', {'context_sentence': 'It is open.'},
                                          format='json', **self.admin)
        self.assertEqual(invalid_patch.status_code, 400)
        self.assertIn('highlighted_word', invalid_patch.data)


    def test_deleted_vocabulary_lesson_hides_linked_quiz(self):
        lesson = GrammarTopicModel.objects.create(id='removed-vocab-lesson', type='vocabulary', title='Removed')
        category = VocabularyTestCategory.objects.create(title='Quiz', is_published=True, lesson=lesson)
        VocabularyTestWord.objects.create(category=category, **self.word)
        route = f'{self.catalog}{category.pk}/'
        self.assertEqual(self.client.get(route).status_code, 200)

        lesson.delete()
        category.refresh_from_db()
        self.assertIsNone(category.lesson_id)
        self.assertFalse(category.is_published)
        self.assertEqual(self.client.get(route).status_code, 404)
        self.assertEqual(self.client.get(self.catalog).data, [])
