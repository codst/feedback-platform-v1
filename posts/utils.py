import re
from urllib.parse import parse_qs, urlparse
from django.contrib.contenttypes.models import ContentType
from django.db.models import Avg, Count
from .models import Comment, Post, Rating, StructuredFeedback

RATEABLE_MODELS = {
    'post': Post,
    'comment': Comment,
    'feedback': StructuredFeedback,
}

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
    Attach avg_rating, rating_count, user_rating, and target_type to an iterable
    of model instances in 1-2 queries total (avoids Avg() join inflation).
    """
    items = list(items)
    if not items:
        return items

    ids = [obj.id for obj in items]
    ct = ContentType.objects.get_for_model(model_cls)

    stats = {
        row['object_id']: (round(float(row['avg']), 1), row['count'])
        for row in Rating.objects.filter(content_type=ct, object_id__in=ids)
        .values('object_id')
        .annotate(avg=Avg('score'), count=Count('id'))
    }

    user_scores = {}
    if user and user.is_authenticated:
        user_scores = dict(
            Rating.objects.filter(content_type=ct, object_id__in=ids, user=user)
            .values_list('object_id', 'score')
        )

    for obj in items:
        avg, count = stats.get(obj.id, (None, 0))
        obj.rating_target_type = target_type
        obj.avg_rating = avg
        obj.rating_count = count
        obj.user_rating = user_scores.get(obj.id)

    return items
