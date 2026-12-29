import re
from urllib.parse import parse_qs, urlparse
from django.contrib.contenttypes.models import ContentType
from django.db.models import Avg, Count, Sum
from .models import Comment, Post, Rating, StructuredFeedback

RATEABLE_MODELS = {
    'post': Post,
    'comment': Comment,
    'feedback': StructuredFeedback,
}

# Models that support the project creator's "helpful" signal
HELPFUL_MODELS = {
    'comment': Comment,
    'feedback': StructuredFeedback,
}

# Single place to tune the Genuine Feedback Ranking Algorithm
RANKING_WEIGHTS = {
    'structure_bonus': 1.5,        # Added when StructuredFeedback answers all PostQuestions
    'depth_max_bonus': 1.5,        # Max points for word count / detail
    'depth_word_cap': 160,         # Words required for full depth bonus (text past cap = 0 extra)
    'rating_weight': 1.5,          # Multiplier applied to Bayesian-smoothed 1-5 rating
    'bayesian_prior_mean': 3.0,    # Neutral prior star average (m)
    'bayesian_prior_count': 2.0,   # Prior pseudo-vote count (C)
    'creator_helpful_bonus': 1.5,  # Boost when post.author marks feedback as helpful
}

VALID_SORT_MODES = ('genuine', 'rated', 'newest')

_YOUTUBE_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_VIMEO_ID = re.compile(r'^/(\d+)')
_CODEPEN_PATH = re.compile(r'^/([^/]+)/pen/([A-Za-z0-9]+)')


def build_project_preview(url):
    """
    Validate a project URL and return safe preview/embed metadata for templates.
    Only http/https URLs are ever rendered.
    """
    if not url:
        return None

    parsed = urlparse(url.strip())
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return None

    host = parsed.netloc.lower().removeprefix('www.')
    embed_url = None
    provider = None

    if host == 'youtu.be':
        vid = parsed.path.lstrip('/').split('/')[0]
        if _YOUTUBE_ID.match(vid):
            embed_url = f'https://www.youtube-nocookie.com/embed/{vid}'
            provider = 'YouTube'
    elif host in ('youtube.com', 'm.youtube.com'):
        qs = parse_qs(parsed.query)
        vid = qs.get('v', [''])[0]
        if not vid and parsed.path.startswith('/shorts/'):
            parts = parsed.path.split('/')
            if len(parts) > 2:
                vid = parts[2]
        if _YOUTUBE_ID.match(vid):
            embed_url = f'https://www.youtube-nocookie.com/embed/{vid}'
            provider = 'YouTube'
    elif host == 'vimeo.com':
        m = _VIMEO_ID.match(parsed.path)
        if m:
            embed_url = f'https://player.vimeo.com/video/{m.group(1)}'
            provider = 'Vimeo'
    elif host == 'codepen.io':
        m = _CODEPEN_PATH.match(parsed.path)
        if m:
            embed_url = f'https://codepen.io/{m.group(1)}/embed/{m.group(2)}?default-tab=result'
            provider = 'CodePen'

    return {
        'url': url.strip(),
        'host': host,
        'provider': provider,
        'embed_url': embed_url,
    }


def get_rating_summary(model_cls, object_id, user=None):
    """Return avg_rating, rating_count, and user_rating for a single object."""
    ct = ContentType.objects.get_for_model(model_cls)
    agg = Rating.objects.filter(content_type=ct, object_id=object_id).aggregate(
        avg=Avg('score'),
        count=Count('id'),
    )
    user_score = None
    if user and user.is_authenticated:
        user_score = (
            Rating.objects.filter(content_type=ct, object_id=object_id, user=user)
            .values_list('score', flat=True)
            .first()
        )
    return {
        'avg_rating': round(float(agg['avg']), 1) if agg['avg'] is not None else None,
        'rating_count': agg['count'] or 0,
        'user_rating': user_score,
    }


def attach_ratings(items, model_cls, target_type, user=None):
    """
    Attach avg_rating, rating_count, rating_sum, user_rating, and target_type
    to an iterable of model instances in 1-2 queries total (avoids Avg() join inflation).
    """
    items = list(items)
    if not items:
        return items

    ids = [obj.id for obj in items]
    ct = ContentType.objects.get_for_model(model_cls)

    stats = {
        row['object_id']: (
            round(float(row['avg']), 1),
            row['count'],
            int(row['total'] or 0),
        )
        for row in Rating.objects.filter(content_type=ct, object_id__in=ids)
        .values('object_id')
        .annotate(avg=Avg('score'), count=Count('id'), total=Sum('score'))
    }

    user_scores = {}
    if user and user.is_authenticated:
        user_scores = dict(
            Rating.objects.filter(content_type=ct, object_id__in=ids, user=user)
            .values_list('object_id', 'score')
        )

    for obj in items:
        avg, count, total = stats.get(obj.id, (None, 0, 0))
        obj.rating_target_type = target_type
        obj.avg_rating = avg
        obj.rating_count = count
        obj.rating_sum = total
        obj.user_rating = user_scores.get(obj.id)

    return items


def compute_bayesian_rating(rating_sum, rating_count, weights=RANKING_WEIGHTS):
    """Smooth a 1-5 star average toward a neutral prior so single votes cannot dominate."""
    prior_mean = weights['bayesian_prior_mean']
    prior_count = weights['bayesian_prior_count']
    return (prior_count * prior_mean + rating_sum) / (prior_count + rating_count)


def compute_genuineness_score(item, kind, question_count=0, weights=RANKING_WEIGHTS):
    """
    Deterministic, transparent genuineness score for a Comment ('comment')
    or StructuredFeedback ('feedback'). Requires attach_ratings() first.
    """
    if kind == 'feedback':
        answers = list(item.answers.all())
        is_complete = question_count > 0 and len(answers) >= question_count
        structure = weights['structure_bonus'] if is_complete else 0.0
        word_count = sum(len((ans.body or '').split()) for ans in answers)
    else:
        structure = 0.0
        word_count = len((item.content or '').split())

    word_cap = weights['depth_word_cap']
    depth = weights['depth_max_bonus'] * (min(word_count, word_cap) / word_cap)

    rating_sum = getattr(item, 'rating_sum', 0) or 0
    rating_count = getattr(item, 'rating_count', 0) or 0
    bayes = compute_bayesian_rating(rating_sum, rating_count, weights=weights)
    rating_component = weights['rating_weight'] * bayes

    helpful = weights['creator_helpful_bonus'] if getattr(item, 'creator_helpful', False) else 0.0

    total = structure + depth + rating_component + helpful
    return {
        'genuineness_score': round(total, 2),
        'bayesian_rating': round(bayes, 2),
        'word_count': word_count,
    }


def rank_responses(comments, feedbacks, question_count=0, sort_mode='genuine'):
    """
    Combine comments and structured feedback into a single ranked list.
    sort_mode: 'genuine' (default) | 'rated' | 'newest'
    """
    if sort_mode not in VALID_SORT_MODES:
        sort_mode = 'genuine'

    entries = []
    for kind, items in (('comment', comments), ('feedback', feedbacks)):
        for item in items:
            meta = compute_genuineness_score(item, kind, question_count=question_count)
            item.response_kind = kind
            item.genuineness_score = meta['genuineness_score']
            item.bayesian_rating = meta['bayesian_rating']
            item.word_count = meta['word_count']
            entries.append(item)

    if sort_mode == 'rated':
        entries.sort(
            key=lambda x: (
                -(x.avg_rating if x.avg_rating is not None else -1.0),
                -(x.rating_count or 0),
                -x.created_at.timestamp(),
            )
        )
    elif sort_mode == 'newest':
        entries.sort(key=lambda x: -x.created_at.timestamp())
    else:
        entries.sort(key=lambda x: (-x.genuineness_score, -x.created_at.timestamp()))

    return entries
