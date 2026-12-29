import json
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse
from .models import Comment, Post, PostQuestion, QuestionAnswer, Rating, StructuredFeedback
from .utils import build_project_preview


class PostPublishingFlowTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin_user = User.objects.create_superuser(
            username='admin_test',
            password='password123',
            email='admin@test.com',
        )

    def test_valid_post_creation_saves_to_db(self):
        self.client.force_login(self.admin_user)
        csrf_token = self.client.get('/create/').cookies['csrftoken'].value

        response = self.client.post(
            '/api/posts/',
            data=json.dumps({
                'title': 'Unit Test Post',
                'body': 'Body from test',
                'project_url': 'https://example.com/demo',
                'questions': ['How is the UX?', 'Any bugs?'],
            }),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json().get('success'))
        self.assertEqual(Post.objects.count(), 1)
        post = Post.objects.first()
        self.assertEqual(post.title, 'Unit Test Post')
        self.assertEqual(post.body, 'Body from test')
        self.assertEqual(post.project_url, 'https://example.com/demo')
        self.assertEqual(post.author, self.admin_user)
        self.assertEqual(list(post.questions.values_list('text', flat=True)), ['How is the UX?', 'Any bugs?'])

    def test_post_without_project_url_and_questions_allowed(self):
        self.client.force_login(self.admin_user)
        csrf_token = self.client.get('/create/').cookies['csrftoken'].value

        response = self.client.post(
            reverse('create'),
            data={
                'title': 'Text Only Post',
                'project_url': '',
                'body': 'Just a description.',
                'questions-TOTAL_FORMS': '0',
                'questions-INITIAL_FORMS': '0',
                'questions-MIN_NUM_FORMS': '0',
                'questions-MAX_NUM_FORMS': '1000',
            },
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 302)
        post = Post.objects.get(title='Text Only Post')
        self.assertEqual(post.project_url, '')
        self.assertEqual(post.questions.count(), 0)

    def test_javascript_project_url_rejected(self):
        self.client.force_login(self.admin_user)
        csrf_token = self.client.get('/create/').cookies['csrftoken'].value

        response = self.client.post(
            '/api/posts/',
            data=json.dumps({
                'title': 'Bad URL',
                'body': 'Trying XSS scheme',
                'project_url': 'javascript:alert(1)',
            }),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Post.objects.count(), 0)

    def test_empty_submission_rejected(self):
        self.client.force_login(self.admin_user)
        csrf_token = self.client.get('/create/').cookies['csrftoken'].value

        res1 = self.client.post(
            '/api/posts/',
            data=json.dumps({'title': '', 'body': 'Valid body'}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(res1.status_code, 400)

        res2 = self.client.post(
            '/api/posts/',
            data=json.dumps({'title': 'Valid title', 'body': ''}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(res2.status_code, 400)
        self.assertEqual(Post.objects.count(), 0)

    def test_csrf_protection_enforced(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(
            '/api/posts/',
            data=json.dumps({'title': 'No CSRF', 'body': 'Test'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Post.objects.count(), 0)

    def test_api_posts_list_returns_saved_posts(self):
        Post.objects.create(title='Post 1', body='Body 1', author=self.admin_user)
        Post.objects.create(title='Post 2', body='Body 2', author=self.admin_user)

        response = self.client.get('/api/posts/')
        self.assertEqual(response.status_code, 200)
        posts = response.json()['posts']
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0]['title'], 'Post 2')
        self.assertEqual(posts[1]['title'], 'Post 1')
        self.assertEqual(posts[0]['author'], 'admin_test')

    def test_post_visible_in_django_admin(self):
        Post.objects.create(title='Admin Visible Post', body='Checking admin page', author=self.admin_user)
        self.client.force_login(self.admin_user)
        response = self.client.get('/admin/posts/post/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Admin Visible Post')


class PostAuthenticationTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.alice = User.objects.create_user(
            username='alice', email='alice@example.com', password='AlicePass123!'
        )
        self.bob = User.objects.create_user(
            username='bob', email='bob@example.com', password='BobPass456!'
        )
        self.alice_post = Post.objects.create(
            title="Alice's Post", body="Written by Alice", author=self.alice
        )

    def test_anonymous_cannot_create_post_via_api(self):
        csrf_token = self.client.get('/').cookies['csrftoken'].value
        res = self.client.post(
            '/api/posts/',
            data=json.dumps({'title': 'Anon post', 'body': 'Should fail'}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(res.status_code, 401)
        self.assertTrue(res.json().get('login_required'))
        self.assertEqual(Post.objects.count(), 1)

    def test_anonymous_create_page_redirects_to_login(self):
        response = self.client.get('/create/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_submitted_author_id_is_ignored(self):
        self.client.force_login(self.bob)
        csrf_token = self.client.get('/create/').cookies['csrftoken'].value

        res = self.client.post(
            '/api/posts/',
            data=json.dumps({
                'title': 'Tampered post',
                'body': 'Bob tries to forge Alice as author',
                'author': self.alice.id,
                'author_id': self.alice.id,
            }),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(res.status_code, 201)
        tampered = Post.objects.get(title='Tampered post')
        self.assertEqual(tampered.author, self.bob)

    def test_owner_can_edit_own_post_and_questions(self):
        self.client.force_login(self.alice)
        edit_url = reverse('edit_post', args=[self.alice_post.id])
        get_response = self.client.get(edit_url)
        self.assertEqual(get_response.status_code, 200)
        csrf_token = get_response.cookies['csrftoken'].value

        post_response = self.client.post(
            edit_url,
            data={
                'title': 'Updated title',
                'project_url': 'https://youtu.be/dQw4w9WgXcQ',
                'body': 'Updated body',
                'questions-TOTAL_FORMS': '1',
                'questions-INITIAL_FORMS': '0',
                'questions-MIN_NUM_FORMS': '0',
                'questions-MAX_NUM_FORMS': '1000',
                'questions-0-text': 'How does the audio sound?',
            },
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(post_response.status_code, 302)
        self.alice_post.refresh_from_db()
        self.assertEqual(self.alice_post.title, 'Updated title')
        self.assertEqual(self.alice_post.questions.count(), 1)

    def test_non_owner_cannot_edit_or_delete_post(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse('edit_post', args=[self.alice_post.id])).status_code, 404)
        csrf_token = self.client.get('/').cookies['csrftoken'].value
        self.assertEqual(
            self.client.post(reverse('delete_post', args=[self.alice_post.id]), HTTP_X_CSRFTOKEN=csrf_token).status_code,
            404,
        )
        self.assertTrue(Post.objects.filter(id=self.alice_post.id).exists())

    def test_owner_can_delete_own_post(self):
        self.client.force_login(self.alice)
        csrf_token = self.client.get('/').cookies['csrftoken'].value
        response = self.client.post(
            reverse('delete_post', args=[self.alice_post.id]),
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Post.objects.filter(id=self.alice_post.id).exists())

    def test_dashboard_and_profile_views(self):
        self.client.force_login(self.alice)
        dash = self.client.get(reverse('dashboard'))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "Alice&#x27;s Post")

        prof = self.client.get(reverse('public_profile', args=['alice']))
        self.assertEqual(prof.status_code, 200)
        self.assertContains(prof, "Alice&#x27;s Post")
        self.assertNotContains(prof, 'alice@example.com')

        self.assertEqual(self.client.get(reverse('public_profile', args=['nobody'])).status_code, 404)

    def test_authorless_post_renders_fallback(self):
        post = Post.objects.create(title='Legacy Note', body='Old body', author=None)
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'by Unknown author')
        self.assertIn('Unknown author', str(post))


class FeedbackAndRatingTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.alice = User.objects.create_user(
            username='alice', email='alice@example.com', password='AlicePass123!'
        )
        self.bob = User.objects.create_user(
            username='bob', email='bob@example.com', password='BobPass456!'
        )
        self.charlie = User.objects.create_user(
            username='charlie', email='charlie@example.com', password='CharliePass789!'
        )
        self.post = Post.objects.create(
            title="Alice's App",
            body="Project description.",
            project_url='https://example.com/app',
            author=self.alice,
        )
        self.q1 = PostQuestion.objects.create(post=self.post, text='What works well?', order=0)
        self.q2 = PostQuestion.objects.create(post=self.post, text='What should change?', order=1)
        self.comment = Comment.objects.create(post=self.post, author=self.bob, content='Nice start!')

    def test_build_project_preview_helper(self):
        yt = build_project_preview('https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        self.assertEqual(yt['embed_url'], 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ')

        generic = build_project_preview('https://example.org/demo')
        self.assertIsNone(generic['embed_url'])
        self.assertEqual(generic['host'], 'example.org')

        self.assertIsNone(build_project_preview('javascript:alert(1)'))

    def test_structured_feedback_requires_all_questions(self):
        self.client.force_login(self.bob)
        csrf_token = self.client.get(reverse('post_detail', args=[self.post.id])).cookies['csrftoken'].value

        # Missing second answer -> 400 and nothing saved
        bad_res = self.client.post(
            reverse('add_structured_feedback', args=[self.post.id]),
            data={f'q_{self.q1.id}': 'Clean layout.', f'q_{self.q2.id}': '   '},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(bad_res.status_code, 400)
        self.assertEqual(StructuredFeedback.objects.count(), 0)
        self.assertEqual(QuestionAnswer.objects.count(), 0)

        # Both answers present -> saved atomically
        ok_res = self.client.post(
            reverse('add_structured_feedback', args=[self.post.id]),
            data={f'q_{self.q1.id}': 'Clean layout.', f'q_{self.q2.id}': 'Tighter contrast.'},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(ok_res.status_code, 302)
        self.assertEqual(StructuredFeedback.objects.count(), 1)
        self.assertEqual(QuestionAnswer.objects.count(), 2)

    def test_polymorphic_ratings_create_update_and_aggregate(self):
        fb = StructuredFeedback.objects.create(post=self.post, author=self.charlie)
        QuestionAnswer.objects.create(feedback=fb, question=self.q1, body='Fast')
        QuestionAnswer.objects.create(feedback=fb, question=self.q2, body='Add dark mode')
        # Add a second comment to ensure post rating average isn't skewed by joins
        Comment.objects.create(post=self.post, author=self.charlie, content='Second comment')

        self.client.force_login(self.bob)
        csrf_token = self.client.get(reverse('post_detail', args=[self.post.id])).cookies['csrftoken'].value

        # Rate post 4
        r1 = self.client.post(
            reverse('rate_object', args=['post', self.post.id]),
            data=json.dumps({'score': 4}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()['avg_rating'], 4.0)
        self.assertEqual(r1.json()['rating_count'], 1)

        # Bob updates post rating to 2 (still count=1)
        r2 = self.client.post(
            reverse('rate_object', args=['post', self.post.id]),
            data=json.dumps({'score': 2}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()['avg_rating'], 2.0)
        self.assertEqual(r2.json()['rating_count'], 1)

        # Charlie rates post 5 -> avg (2 + 5)/2 = 3.5, count=2
        self.client.force_login(self.charlie)
        r3 = self.client.post(
            reverse('rate_object', args=['post', self.post.id]),
            data=json.dumps({'score': 5}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(r3.json()['avg_rating'], 3.5)
        self.assertEqual(r3.json()['rating_count'], 2)

        # Verify homepage & detail page show exact average (no join inflation)
        index_res = self.client.get('/')
        self.assertContains(index_res, '3.5/5 (2)')

        # Rate comment & structured feedback
        rc = self.client.post(
            reverse('rate_object', args=['comment', self.comment.id]),
            data=json.dumps({'score': 5}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(rc.status_code, 200)
        self.assertEqual(rc.json()['avg_rating'], 5.0)

        rf = self.client.post(
            reverse('rate_object', args=['feedback', fb.id]),
            data=json.dumps({'score': 3}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(rf.status_code, 200)
        self.assertEqual(rf.json()['avg_rating'], 3.0)

        # Invalid score and invalid target type rejected
        bad_score = self.client.post(
            reverse('rate_object', args=['post', self.post.id]),
            data=json.dumps({'score': 6}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(bad_score.status_code, 400)

        bad_target = self.client.post(
            reverse('rate_object', args=['user', self.alice.id]),
            data=json.dumps({'score': 5}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(bad_target.status_code, 404)

    def test_rating_db_constraints(self):
        ct = ContentType.objects.get_for_model(Post)
        Rating.objects.create(user=self.bob, content_type=ct, object_id=self.post.id, score=4)
        with self.assertRaises(IntegrityError):
            Rating.objects.create(user=self.bob, content_type=ct, object_id=self.post.id, score=5)

    def test_rating_check_constraint_rejects_out_of_range(self):
        ct = ContentType.objects.get_for_model(Post)
        with self.assertRaises(IntegrityError):
            Rating.objects.create(user=self.bob, content_type=ct, object_id=self.post.id, score=0)

    def test_anonymous_cannot_rate(self):
        csrf_token = self.client.get(reverse('post_detail', args=[self.post.id])).cookies['csrftoken'].value
        res = self.client.post(
            reverse('rate_object', args=['post', self.post.id]),
            data=json.dumps({'score': 5}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(Rating.objects.count(), 0)

    def test_comment_and_feedback_deletion_permissions(self):
        fb = StructuredFeedback.objects.create(post=self.post, author=self.bob)
        csrf_token = self.client.get('/').cookies['csrftoken'].value

        # Unrelated user cannot delete
        self.client.force_login(self.charlie)
        self.assertEqual(
            self.client.post(
                reverse('delete_structured_feedback', args=[self.post.id, fb.id]),
                HTTP_X_CSRFTOKEN=csrf_token,
            ).status_code,
            404,
        )
        # Post owner can moderate
        self.client.force_login(self.alice)
        self.assertEqual(
            self.client.post(
                reverse('delete_structured_feedback', args=[self.post.id, fb.id]),
                HTTP_X_CSRFTOKEN=csrf_token,
            ).status_code,
            302,
        )
        self.assertFalse(StructuredFeedback.objects.filter(id=fb.id).exists())

    def test_like_endpoint_removed(self):
        self.client.force_login(self.bob)
        csrf_token = self.client.get('/').cookies['csrftoken'].value
        res = self.client.post(f'/posts/{self.post.id}/like/', HTTP_X_CSRFTOKEN=csrf_token)
        self.assertEqual(res.status_code, 404)


class GenuineFeedbackRankingTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.creator = User.objects.create_user(
            username='creator', email='creator@example.com', password='CreatorPass123!'
        )
        self.users = [
            User.objects.create_user(username=f'u{i}', email=f'u{i}@example.com', password='UserPass123!')
            for i in range(12)
        ]
        self.post = Post.objects.create(
            title='Ranked Project',
            body='Testing genuine feedback ranking.',
            author=self.creator,
        )
        self.q1 = PostQuestion.objects.create(post=self.post, text='What works?', order=0)
        self.q2 = PostQuestion.objects.create(post=self.post, text='What needs work?', order=1)

    def _rate(self, obj, user, score):
        ct = ContentType.objects.get_for_model(obj.__class__)
        Rating.objects.create(user=user, content_type=ct, object_id=obj.id, score=score)

    def test_bayesian_smoothing_prevents_single_five_star_dominance(self):
        from .utils import compute_bayesian_rating
        single_five = compute_bayesian_rating(rating_sum=5, rating_count=1)
        ten_4_6 = compute_bayesian_rating(rating_sum=46, rating_count=10)
        self.assertGreater(ten_4_6, single_five)

    def test_depth_score_capped_at_word_cap(self):
        from .utils import RANKING_WEIGHTS, attach_ratings, compute_genuineness_score
        cap = RANKING_WEIGHTS['depth_word_cap']
        at_cap = Comment.objects.create(post=self.post, author=self.users[0], content='word ' * cap)
        way_over = Comment.objects.create(post=self.post, author=self.users[1], content='word ' * (cap * 3))
        attach_ratings([at_cap, way_over], Comment, 'comment')
        s1 = compute_genuineness_score(at_cap, 'comment')['genuineness_score']
        s2 = compute_genuineness_score(way_over, 'comment')['genuineness_score']
        self.assertEqual(s1, s2)

    def test_genuine_sort_ranks_structured_and_detailed_above_driveby(self):
        # Short drive-by comment with a single 5-star vote
        driveby = Comment.objects.create(post=self.post, author=self.users[0], content='Cool!')
        self._rate(driveby, self.users[1], 5)

        # Detailed comment with 10 votes averaging 4.6 (six 5s + four 4s = 46)
        detailed = Comment.objects.create(post=self.post, author=self.users[2], content='thoughtful ' * 120)
        for u in self.users[:6]:
            self._rate(detailed, u, 5)
        for u in self.users[6:10]:
            self._rate(detailed, u, 4)

        # Unrated structured Q&A with 100 words
        qa = StructuredFeedback.objects.create(post=self.post, author=self.users[3])
        QuestionAnswer.objects.create(feedback=qa, question=self.q1, body='good ' * 50)
        QuestionAnswer.objects.create(feedback=qa, question=self.q2, body='improve ' * 50)

        # Default genuine sort: detailed (7.63) > qa (6.94) > driveby (5.52)
        res = self.client.get(reverse('post_detail', args=[self.post.id]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['sort_mode'], 'genuine')
        ranked = res.context['ranked_responses']
        self.assertEqual([r.id for r in ranked], [detailed.id, qa.id, driveby.id])

        # Highest rated sort (raw avg): driveby (5.0) > detailed (4.6) > qa (unrated)
        res_rated = self.client.get(reverse('post_detail', args=[self.post.id]) + '?sort=rated')
        self.assertEqual(res_rated.context['sort_mode'], 'rated')
        self.assertEqual([r.id for r in res_rated.context['ranked_responses']], [driveby.id, detailed.id, qa.id])

        # Invalid sort parameter falls back to genuine
        res_bad = self.client.get(reverse('post_detail', args=[self.post.id]) + '?sort=nonsense')
        self.assertEqual(res_bad.context['sort_mode'], 'genuine')

        # Newest sort: qa created last
        res_newest = self.client.get(reverse('post_detail', args=[self.post.id]) + '?sort=newest')
        self.assertEqual(res_newest.context['sort_mode'], 'newest')
        self.assertEqual(res_newest.context['ranked_responses'][0].id, qa.id)

    def test_creator_helpful_toggle_permissions_and_boost(self):
        c = Comment.objects.create(post=self.post, author=self.users[0], content='Helpful note')
        csrf_token = self.client.get(reverse('post_detail', args=[self.post.id])).cookies['csrftoken'].value
        url = reverse('toggle_helpful', args=[self.post.id, 'comment', c.id])

        # Non-owner gets 404
        self.client.force_login(self.users[1])
        self.assertEqual(self.client.post(url, HTTP_X_CSRFTOKEN=csrf_token).status_code, 404)
        c.refresh_from_db()
        self.assertFalse(c.creator_helpful)

        # Creator marks helpful -> boosts score
        self.client.force_login(self.creator)
        res = self.client.post(url, HTTP_X_CSRFTOKEN=csrf_token)
        self.assertEqual(res.status_code, 302)
        c.refresh_from_db()
        self.assertTrue(c.creator_helpful)

        detail = self.client.get(reverse('post_detail', args=[self.post.id]))
        self.assertContains(detail, '[helpful]')
