import random
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from django.db import transaction

from posts.models import Comment, Post, PostQuestion, QuestionAnswer, Rating, StructuredFeedback

User = get_user_model()

DEMO_USERNAME = 'demo'
DEMO_PASSWORD = 'demo1234'
DEMO_EMAIL = 'demo@example.com'

REVIEWERS = [
    ('reviewer_alex', 'alex@example.com'),
    ('reviewer_sam', 'sam@example.com'),
    ('reviewer_maya', 'maya@example.com'),
    ('reviewer_dev', 'dev@example.com'),
    ('reviewer_lin', 'lin@example.com'),
]

DEMO_POSTS = [
    {
        'title': 'CLI Habit Tracker with Plain-Text Storage',
        'project_url': 'https://example.com/plain-habits',
        'body': (
            'I built a small terminal habit tracker that stores everything in one append-only '
            'markdown file per month. No SQLite, no daemon, just git-friendly plain text.\n\n'
            'Looking for honest critique on the file format, streak calculation rules, and '
            'whether the daily prompt feels too noisy.'
        ),
        'questions': [
            'Is the plain-text monthly file format easy to inspect and edit manually?',
            'Do streak rules feel fair when a user misses a day while traveling?',
            'What single feature would make you keep using this after two weeks?',
        ],
        'high_signal_qa': [
            (
                'Monthly plain-text files hit the sweet spot for inspectability. I like that '
                'git diffs stay readable without parsing JSON. One edge case to watch is '
                'inconsistent indentation when someone edits a line in Vim—consider tolerating '
                'tabs or extra spaces when reading entries back.'
            ),
            (
                'Strict zero-grace streaks cause people to abandon trackers right after one '
                'bad day. A weekly quota mode (for example, five of seven days) or one pause '
                'marker like [skip] in the text file solves travel without hiding real gaps.'
            ),
            (
                'A compact summary command that prints a 30-day ASCII matrix and exit code 0 '
                'makes it easy to wire into a shell prompt or cron reminder.'
            ),
        ],
        'short_qa': [
            'Yes, looks clean.',
            'Maybe add a skip button.',
            'Syncing or backups.',
        ],
    },
    {
        'title': 'Browser-Based CSS Grid Layout Playground',
        'project_url': 'https://codepen.io/team/codepen/pen/PNaGbb',
        'body': (
            'An interactive playground for experimenting with named grid areas, minmax(), and '
            'responsive auto-fit columns. It outputs clean copy-paste CSS without Tailwind classes.\n\n'
            'Let me know what feels confusing on smaller laptop screens.'
        ),
        'questions': [
            'Is the generated CSS readable enough to drop straight into a production stylesheet?',
            'Which grid concept still feels awkward to manipulate visually?',
            'How should I present mobile breakpoints without cluttering the toolbar?',
        ],
        'high_signal_qa': [
            (
                'The exported CSS is clean and mercifully free of unnecessary vendor prefixes. '
                'Adding short inline comments only when minmax() falls back below a threshold '
                'would help juniors understand why a column wrapped instead of shrinking.'
            ),
            (
                'Subgrid alignment is still hard to visualize with colored boxes alone. Showing '
                'thin dashed track lines with pixel readouts while dragging makes track sizing '
                'much easier to reason about than opening DevTools separately.'
            ),
            (
                'Put breakpoint tabs along the top ruler (desktop, tablet, phone) instead of '
                'nesting another panel on the left. That mirrors browser responsive mode and '
                'preserves canvas width on 13-inch laptops.'
            ),
        ],
        'short_qa': [
            'Looks neat overall.',
            'Subgrid is confusing.',
            'Use a dropdown.',
        ],
    },
    {
        'title': 'Minimal Invoice Generator for Freelancers',
        'project_url': '',
        'body': (
            'No external link yet—just the core workflow. Fill in client details, line items, '
            'and tax rate, then export a crisp black-and-white PDF invoice. Designed to run '
            'locally with zero account signup.'
        ),
        'questions': [
            'What required invoice fields am I likely missing for international clients?',
            'Would you trust local browser storage for invoice history or prefer JSON export?',
        ],
        'high_signal_qa': [
            (
                'For cross-border work, include optional tax/VAT IDs for both sender and '
                'client, currency code alongside the symbol (USD vs CAD avoids confusion), '
                'a clear payment due date, and bank routing/IBAN instructions. A small notes '
                'footer for reverse-charge wording also saves back-and-forth emails.'
            ),
            (
                'Browser localStorage alone feels risky for tax records because clearing site '
                'data wipes history. Treat localStorage as a convenient draft cache, and make '
                'one-click JSON backup/restore the primary source of truth. Even better, warn '
                'when invoices have not been exported in the last 30 days.'
            ),
        ],
        'short_qa': [
            'Add VAT and currency.',
            'Export JSON is safer.',
        ],
    },
    {
        'title': 'Weekend Notes on SQLite Full-Text Search',
        'project_url': '',
        'body': (
            'Sharing quick notes from migrating a 40k-row personal archive from LIKE queries '
            'to SQLite FTS5. No structured questions on this post—drop freeform comments, '
            'pitfalls, or tokenizer tips below.'
        ),
        'questions': [],
        'high_signal_qa': [],
        'short_qa': [],
    },
]

DEMO_POST_TITLES = [p['title'] for p in DEMO_POSTS]

DRIVEBY_COMMENTS = [
    'Cool project!',
    'Looks great',
    'Nice idea, bookmarked.',
    'Really clean!',
]

CASUAL_COMMENTS = [
    'Tested this briefly on Firefox and the layout held up well. Would be nice to see keyboard shortcuts.',
    'I had a similar side project last year and abandoned the sync layer—glad you kept it simple.',
    'The typography feels crisp, though a slightly tighter header would show more above the fold.',
    'Ran into a minor edge case when pasting long text, otherwise smooth experience.',
    'Interesting approach. Not sure I would switch yet, but the trade-offs make sense.',
]

# 305 words (1794 chars, under max_length=2000) to verify the 160-word depth cap prevents length-gaming
FLUFFY_COMMENT = ' '.join(
    [
        'This is honestly a very interesting and exciting project that really makes you think '
        'about software development in general and all the different ways people build tools '
        'today. I have spent a lot of time thinking about projects like this project and there '
        'are so many aspects to consider when looking at the overall picture from a very high '
        'level perspective.'
    ] * 5
)

HIGH_SIGNAL_PLAIN_COMMENT = (
    'Nice write-up. Two concrete FTS5 pitfalls I hit on a similar ~50k-row archive: first, '
    'decide early whether you want porter stemming or exact prefix matching, because changing '
    'tokenizers later forces a full index rebuild. Second, keep the FTS5 table as an external '
    'content table synchronized via AFTER INSERT/UPDATE/DELETE triggers inside the same '
    'transaction—otherwise backups or manual SQL edits silently drift out of sync. Also note '
    'that FTS5 bm25() returns negative scores where lower is better, which trips people up '
    'when ordering results DESC. Wrapping queries to strip stray double quotes avoids syntax '
    'errors when users type punctuation into the search box.'
)


class Command(BaseCommand):
    help = 'Seed realistic demo posts, questions, feedback, comments, and 5-star ratings for ranking tests.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset',
            action='store_true',
            help='Delete previously seeded demo posts (and cascading demo data) before re-seeding.',
        )

    def handle(self, *args, **options):
        rng = random.Random(42)

        demo_user, demo_created = User.objects.get_or_create(
            username=DEMO_USERNAME,
            defaults={'email': DEMO_EMAIL},
        )
        if demo_created:
            demo_user.set_password(DEMO_PASSWORD)
            demo_user.save(update_fields=['password'])

        reviewer_users = []
        created_reviewers = 0
        for username, email in REVIEWERS:
            user, was_created = User.objects.get_or_create(
                username=username,
                defaults={'email': email},
            )
            if was_created:
                user.set_password(DEMO_PASSWORD)
                user.save(update_fields=['password'])
                created_reviewers += 1
            reviewer_users.append(user)

        deleted_posts = 0
        if options['reset']:
            demo_qs = Post.objects.filter(author=demo_user, title__in=DEMO_POST_TITLES)
            deleted_posts = demo_qs.count()
            demo_qs.delete()

        post_ct = ContentType.objects.get_for_model(Post)
        comment_ct = ContentType.objects.get_for_model(Comment)
        feedback_ct = ContentType.objects.get_for_model(StructuredFeedback)

        counts = {
            'posts_created': 0,
            'posts_skipped': 0,
            'questions': 0,
            'feedbacks': 0,
            'comments': 0,
            'ratings': 0,
        }

        def add_rating(ct, obj_id, user, score):
            Rating.objects.create(
                user=user,
                score=score,
                content_type=ct,
                object_id=obj_id,
            )
            counts['ratings'] += 1

        with transaction.atomic():
            for idx, spec in enumerate(DEMO_POSTS):
                if Post.objects.filter(author=demo_user, title=spec['title']).exists():
                    counts['posts_skipped'] += 1
                    continue

                post = Post.objects.create(
                    title=spec['title'],
                    body=spec['body'],
                    project_url=spec['project_url'],
                    author=demo_user,
                )
                counts['posts_created'] += 1

                # Post ratings
                for reviewer, score in zip(reviewer_users[:4], [5, 4, 5, 4]):
                    add_rating(post_ct, post.id, reviewer, score)

                questions = []
                for q_order, q_text in enumerate(spec['questions']):
                    q = PostQuestion.objects.create(post=post, text=q_text, order=q_order)
                    questions.append(q)
                    counts['questions'] += 1

                if questions:
                    # 1. High-signal structured feedback (60-150 words, multiple 4-5 star ratings, creator_helpful)
                    fb_high = StructuredFeedback.objects.create(
                        post=post,
                        author=reviewer_users[0],
                        creator_helpful=(idx % 2 == 0),  # Boost on posts 1 & 3 so you can compare both states
                    )
                    counts['feedbacks'] += 1
                    for q, ans_text in zip(questions, spec['high_signal_qa']):
                        QuestionAnswer.objects.create(feedback=fb_high, question=q, body=ans_text)
                    for reviewer, score in zip(reviewer_users[1:], [5, 5, 4, 5]):
                        add_rating(feedback_ct, fb_high.id, reviewer, score)

                    # 2. Mediocre / short structured feedback (5-15 words, mixed 3-4 stars)
                    fb_short = StructuredFeedback.objects.create(
                        post=post,
                        author=reviewer_users[1],
                        creator_helpful=False,
                    )
                    counts['feedbacks'] += 1
                    for q, ans_text in zip(questions, spec['short_qa']):
                        QuestionAnswer.objects.create(feedback=fb_short, question=q, body=ans_text)
                    add_rating(feedback_ct, fb_short.id, reviewer_users[2], 3)
                    add_rating(feedback_ct, fb_short.id, reviewer_users[3], 4)
                else:
                    # Comments-only post: add one high-signal plain comment instead
                    c_high = Comment.objects.create(
                        post=post,
                        author=reviewer_users[0],
                        content=HIGH_SIGNAL_PLAIN_COMMENT,
                        creator_helpful=True,
                    )
                    counts['comments'] += 1
                    for reviewer, score in zip(reviewer_users[1:], [5, 4, 5, 5]):
                        add_rating(comment_ct, c_high.id, reviewer, score)

                # 3. Low-effort comment with a SINGLE 5-star rating (tests Bayesian smoothing)
                driveby = Comment.objects.create(
                    post=post,
                    author=reviewer_users[2],
                    content=DRIVEBY_COMMENTS[idx % len(DRIVEBY_COMMENTS)],
                )
                counts['comments'] += 1
                add_rating(comment_ct, driveby.id, reviewer_users[3], 5)

                # 4. Long fluffy repetitive comment (250+ words, tests depth cap)
                fluffy = Comment.objects.create(
                    post=post,
                    author=reviewer_users[3],
                    content=FLUFFY_COMMENT,
                )
                counts['comments'] += 1
                add_rating(comment_ct, fluffy.id, reviewer_users[0], 2)
                add_rating(comment_ct, fluffy.id, reviewer_users[1], 2)
                add_rating(comment_ct, fluffy.id, reviewer_users[4], 3)

                # 5. Two casual 1-2 sentence comments with varied 2-5 star ratings
                selected_casual = rng.sample(CASUAL_COMMENTS, 2)
                for offset, text in enumerate(selected_casual):
                    author = reviewer_users[(4 - offset) % len(reviewer_users)]
                    c = Comment.objects.create(post=post, author=author, content=text)
                    counts['comments'] += 1
                    raters = [u for u in reviewer_users if u.id != author.id][:2]
                    for rater in raters:
                        add_rating(comment_ct, c.id, rater, rng.choice([2, 3, 4, 5]))

        self.stdout.write(self.style.SUCCESS('Demo data seed complete.'))
        if options['reset']:
            self.stdout.write(f'  Reset deleted posts: {deleted_posts}')
        self.stdout.write(
            f"  Demo user: {DEMO_USERNAME} ({'created' if demo_created else 'reused'}) "
            f"| password: {DEMO_PASSWORD if demo_created else '<existing unchanged>'}"
        )
        self.stdout.write(f"  Reviewers created: {created_reviewers} (total {len(reviewer_users)})")
        self.stdout.write(f"  Posts created: {counts['posts_created']} (skipped: {counts['posts_skipped']})")
        self.stdout.write(f"  Questions created: {counts['questions']}")
        self.stdout.write(f"  Structured feedback created: {counts['feedbacks']}")
        self.stdout.write(f"  Comments created: {counts['comments']}")
        self.stdout.write(f"  Ratings created: {counts['ratings']}")
        self.stdout.write('  Try ?sort=genuine, ?sort=rated, and ?sort=newest on any demo post.')
