import json
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Count
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST, require_http_methods

from .forms import CommentForm, PostForm, PostQuestionFormSet, StructuredFeedbackForm
from .models import Comment, Post, PostQuestion, QuestionAnswer, Rating, StructuredFeedback
from .utils import (
    HELPFUL_MODELS,
    RATEABLE_MODELS,
    VALID_SORT_MODES,
    attach_ratings,
    build_project_preview,
    get_rating_summary,
    rank_responses,
)

User = get_user_model()


def _wants_json(request):
    return (
        request.path.startswith('/api/')
        or request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
        or bool(request.content_type and 'application/json' in request.content_type)
    )


def _post_detail_context(request, post, comment_form=None, feedback_form=None):
    questions = list(post.questions.all())
    comments = list(post.comments.select_related('author').all())
    feedbacks = list(
        post.structured_feedbacks.select_related('author')
        .prefetch_related('answers__question')
        .all()
    )

    attach_ratings([post], Post, 'post', request.user)
    attach_ratings(comments, Comment, 'comment', request.user)
    attach_ratings(feedbacks, StructuredFeedback, 'feedback', request.user)

    sort_mode = request.GET.get('sort', 'genuine').lower()
    if sort_mode not in VALID_SORT_MODES:
        sort_mode = 'genuine'

    ranked_responses = rank_responses(
        comments,
        feedbacks,
        question_count=len(questions),
        sort_mode=sort_mode,
    )

    if comment_form is None:
        comment_form = CommentForm()
    if feedback_form is None and questions:
        feedback_form = StructuredFeedbackForm(questions=questions)

    return {
        'post': post,
        'project_preview': build_project_preview(post.project_url),
        'questions': questions,
        'comments': comments,
        'comment_count': len(comments),
        'structured_feedbacks': feedbacks,
        'feedback_count': len(feedbacks),
        'ranked_responses': ranked_responses,
        'response_count': len(ranked_responses),
        'sort_mode': sort_mode,
        'comment_form': comment_form,
        'feedback_form': feedback_form,
        'share_url': request.build_absolute_uri(reverse('post_detail', args=[post.id])),
    }


def _save_question_formset(formset, post):
    """Save non-empty questions with sequential order and delete flagged rows."""
    order = 0
    for q_form in formset.forms:
        if not q_form.cleaned_data:
            continue
        if q_form.cleaned_data.get('DELETE'):
            if q_form.instance.pk:
                q_form.instance.delete()
            continue
        text = q_form.cleaned_data.get('text', '').strip()
        if not text:
            if q_form.instance.pk:
                q_form.instance.delete()
            continue
        question = q_form.save(commit=False)
        question.post = post
        question.text = text
        question.order = order
        question.save()
        order += 1


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------

@require_http_methods(["GET", "HEAD"])
@ensure_csrf_cookie
def index(request):
    posts = (
        Post.objects.select_related('author')
        .annotate(
            comments_count=Count('comments', distinct=True),
            feedback_count=Count('structured_feedbacks', distinct=True),
            question_count=Count('questions', distinct=True),
        )
        .order_by('-created_at', '-id')
    )
    posts = attach_ratings(posts, Post, 'post', request.user)
    return render(request, 'index.html', {'posts': posts})


@require_http_methods(["GET", "HEAD"])
def explore(request):
    return redirect('/#explore')


@require_http_methods(["GET", "HEAD"])
def project(request):
    post_id = request.GET.get('id')
    if post_id and post_id.isdigit():
        return redirect('post_detail', post_id=int(post_id))
    latest_post = Post.objects.first()
    if latest_post:
        return redirect('post_detail', post_id=latest_post.id)
    return redirect('/#explore')


@require_http_methods(["GET", "HEAD"])
def feedback(request):
    return render(request, 'feedback.html')


@require_http_methods(["GET", "HEAD"])
@ensure_csrf_cookie
def post_detail(request, post_id):
    post = get_object_or_404(Post.objects.select_related('author'), id=post_id)
    return render(request, 'project.html', _post_detail_context(request, post))


@require_http_methods(["GET", "HEAD"])
def public_profile(request, username):
    profile_user = get_object_or_404(User, username=username)
    user_posts = (
        Post.objects.filter(author=profile_user)
        .select_related('author')
        .annotate(
            comments_count=Count('comments', distinct=True),
            feedback_count=Count('structured_feedbacks', distinct=True),
        )
        .order_by('-created_at', '-id')
    )
    user_posts = attach_ratings(user_posts, Post, 'post', request.user)
    return render(request, 'profile.html', {
        'profile_user': profile_user,
        'user_posts': user_posts,
    })


# ---------------------------------------------------------------------------
# Post CRUD (login required)
# ---------------------------------------------------------------------------

@login_required
@require_http_methods(["GET", "POST", "HEAD"])
@ensure_csrf_cookie
def create(request):
    if request.method == 'POST':
        form = PostForm(request.POST)
        question_formset = PostQuestionFormSet(request.POST, prefix='questions')
        if form.is_valid() and question_formset.is_valid():
            with transaction.atomic():
                post = form.save(commit=False)
                post.author = request.user
                post.save()
                question_formset.instance = post
                _save_question_formset(question_formset, post)
            messages.success(request, f'Your post "{post.title}" has been published!')
            return redirect('post_detail', post_id=post.id)
    else:
        form = PostForm()
        question_formset = PostQuestionFormSet(prefix='questions')

    return render(request, 'create.html', {
        'form': form,
        'question_formset': question_formset,
    })


@login_required
@require_http_methods(["GET", "POST", "HEAD"])
def edit_post(request, post_id):
    post = get_object_or_404(Post, id=post_id, author=request.user)

    if request.method == 'POST':
        form = PostForm(request.POST, instance=post)
        question_formset = PostQuestionFormSet(request.POST, instance=post, prefix='questions')
        if form.is_valid() and question_formset.is_valid():
            with transaction.atomic():
                updated_post = form.save(commit=False)
                updated_post.author = request.user
                updated_post.save()
                _save_question_formset(question_formset, updated_post)
            messages.success(request, f'Your post "{updated_post.title}" has been updated.')
            return redirect('post_detail', post_id=updated_post.id)
    else:
        form = PostForm(instance=post)
        question_formset = PostQuestionFormSet(instance=post, prefix='questions')

    return render(request, 'edit_post.html', {
        'form': form,
        'question_formset': question_formset,
        'post': post,
    })


@require_POST
def delete_post(request, post_id):
    is_json = _wants_json(request)
    if not request.user.is_authenticated:
        if is_json:
            return JsonResponse(
                {'error': 'You must be logged in to delete posts.', 'login_required': True},
                status=401,
            )
        return redirect(f'/login/?next=/posts/{post_id}/delete/')

    post = get_object_or_404(Post, id=post_id, author=request.user)
    title = post.title
    post.delete()
    messages.success(request, f'Your post "{title}" has been deleted.')

    if is_json:
        return JsonResponse({'success': True, 'message': 'Post deleted.'})
    return redirect('dashboard')


@login_required
@require_http_methods(["GET", "HEAD"])
def dashboard(request):
    user_posts = Post.objects.filter(author=request.user).annotate(
        comments_count=Count('comments', distinct=True),
        feedback_count=Count('structured_feedbacks', distinct=True),
        question_count=Count('questions', distinct=True),
    )
    user_posts = attach_ratings(user_posts, Post, 'post', request.user)
    return render(request, 'dashboard.html', {'user_posts': user_posts})


# ---------------------------------------------------------------------------
# JSON API
# ---------------------------------------------------------------------------

def api_posts(request):
    if request.method == 'GET':
        posts = (
            Post.objects.select_related('author')
            .annotate(
                comments_count=Count('comments', distinct=True),
                feedback_count=Count('structured_feedbacks', distinct=True),
                question_count=Count('questions', distinct=True),
            )
            .order_by('-created_at', '-id')
        )
        posts = attach_ratings(posts, Post, 'post', request.user)
        data = [
            {
                'id': post.id,
                'title': post.title,
                'body': post.body,
                'project_url': post.project_url,
                'created_at': post.created_at.isoformat(),
                'author': post.author.username if post.author else 'Unknown author',
                'author_profile_url': f'/users/{post.author.username}/' if post.author else None,
                'detail_url': f'/posts/{post.id}/',
                'comments_count': post.comments_count,
                'feedback_count': post.feedback_count,
                'question_count': post.question_count,
                'avg_rating': post.avg_rating,
                'rating_count': post.rating_count,
                'user_rating': post.user_rating,
            }
            for post in posts
        ]
        return JsonResponse({'posts': data}, status=200)

    if request.method == 'POST':
        if not request.user.is_authenticated:
            return JsonResponse(
                {'error': 'You must be logged in to publish a post.', 'login_required': True},
                status=401,
            )

        if request.content_type and 'application/json' in request.content_type:
            try:
                payload = json.loads(request.body.decode('utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return JsonResponse({'error': 'Invalid JSON data.'}, status=400)
            raw_questions = payload.get('questions', [])
        else:
            payload = request.POST
            raw_questions = request.POST.getlist('questions')

        form = PostForm({
            'title': payload.get('title', ''),
            'project_url': payload.get('project_url', ''),
            'body': payload.get('body', ''),
        })
        if not form.is_valid():
            errors = [err for errs in form.errors.values() for err in errs]
            return JsonResponse({'error': ' '.join(errors)}, status=400)

        if not isinstance(raw_questions, list):
            return JsonResponse({'error': 'Questions must be a list.'}, status=400)

        cleaned_questions = [str(q).strip() for q in raw_questions if str(q).strip()]
        if any(len(q) > 500 for q in cleaned_questions):
            return JsonResponse({'error': 'Each question must be 500 characters or fewer.'}, status=400)

        with transaction.atomic():
            post = form.save(commit=False)
            post.author = request.user
            post.save()
            PostQuestion.objects.bulk_create([
                PostQuestion(post=post, text=text, order=idx)
                for idx, text in enumerate(cleaned_questions)
            ])

        return JsonResponse({
            'success': True,
            'message': 'Post published successfully.',
            'post': {
                'id': post.id,
                'title': post.title,
                'body': post.body,
                'project_url': post.project_url,
                'created_at': post.created_at.isoformat(),
                'author': post.author.username,
                'author_profile_url': f'/users/{post.author.username}/',
                'detail_url': f'/posts/{post.id}/',
                'comments_count': 0,
                'feedback_count': 0,
                'question_count': len(cleaned_questions),
                'avg_rating': None,
                'rating_count': 0,
                'user_rating': None,
            },
        }, status=201)

    return JsonResponse({'error': 'Method not allowed.'}, status=405)


# ---------------------------------------------------------------------------
# Simple Comments
# ---------------------------------------------------------------------------

@require_POST
def add_comment(request, post_id):
    is_json = _wants_json(request)
    if not request.user.is_authenticated:
        if is_json:
            return JsonResponse(
                {'error': 'You must be logged in to comment.', 'login_required': True},
                status=401,
            )
        messages.error(request, 'Please log in to comment.')
        return redirect(f'/login/?next=/posts/{post_id}/')

    post = get_object_or_404(Post, id=post_id)

    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'error': 'Invalid JSON data.'}, status=400)
        form = CommentForm({'content': payload.get('content', '')})
    else:
        form = CommentForm(request.POST)

    if form.is_valid():
        comment = form.save(commit=False)
        comment.post = post
        comment.author = request.user
        comment.save()
        messages.success(request, 'Your comment has been posted.')

        if is_json:
            return JsonResponse({
                'success': True,
                'comment': {
                    'id': comment.id,
                    'author': comment.author.username,
                    'author_profile_url': f'/users/{comment.author.username}/',
                    'content': comment.content,
                    'created_at': comment.created_at.strftime('%b %d, %Y, %I:%M %p'),
                },
                'comment_count': post.comments.count(),
            }, status=201)

        return redirect(f"{reverse('post_detail', args=[post.id])}#comment-{comment.id}")

    if is_json:
        errors = [err for errs in form.errors.values() for err in errs]
        return JsonResponse({'error': ' '.join(errors)}, status=400)

    for errs in form.errors.values():
        for err in errs:
            messages.error(request, err)
    return redirect(f"{reverse('post_detail', args=[post.id])}#comments")


@login_required
@require_http_methods(["GET", "POST", "HEAD"])
def edit_comment(request, post_id, comment_id):
    post = get_object_or_404(Post, id=post_id)
    comment = get_object_or_404(Comment, id=comment_id, post=post, author=request.user)

    if request.method == 'POST':
        form = CommentForm(request.POST, instance=comment)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.author = request.user
            updated.post = post
            updated.save()
            messages.success(request, 'Your comment has been updated.')
            return redirect(f"{reverse('post_detail', args=[post.id])}#comment-{updated.id}")
    else:
        form = CommentForm(instance=comment)

    return render(request, 'edit_comment.html', {
        'form': form,
        'post': post,
        'comment': comment,
    })


@require_POST
def delete_comment(request, post_id, comment_id):
    is_json = _wants_json(request)
    if not request.user.is_authenticated:
        if is_json:
            return JsonResponse(
                {'error': 'You must be logged in to delete comments.', 'login_required': True},
                status=401,
            )
        return redirect(f'/login/?next=/posts/{post_id}/')

    post = get_object_or_404(Post, id=post_id)
    comment = get_object_or_404(Comment, id=comment_id, post=post)
    if comment.author != request.user and post.author != request.user:
        raise Http404("Comment not found.")

    comment.delete()
    messages.success(request, 'Comment has been deleted.')

    if is_json:
        return JsonResponse({'success': True, 'comment_count': post.comments.count()})
    return redirect(f"{reverse('post_detail', args=[post.id])}#comments")


# ---------------------------------------------------------------------------
# Structured Feedback (Q&A)
# ---------------------------------------------------------------------------

@require_POST
def add_structured_feedback(request, post_id):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to submit structured feedback.')
        return redirect(f'/login/?next=/posts/{post_id}/')

    post = get_object_or_404(Post.objects.select_related('author'), id=post_id)
    questions = list(post.questions.all())
    if not questions:
        messages.error(request, 'This post does not have feedback questions.')
        return redirect('post_detail', post_id=post.id)

    form = StructuredFeedbackForm(request.POST, questions=questions)
    if form.is_valid():
        with transaction.atomic():
            fb = StructuredFeedback.objects.create(post=post, author=request.user)
            QuestionAnswer.objects.bulk_create([
                QuestionAnswer(
                    feedback=fb,
                    question=q,
                    body=form.cleaned_data[f'q_{q.id}'],
                )
                for q in questions
            ])
        messages.success(request, 'Structured feedback submitted.')
        return redirect(f"{reverse('post_detail', args=[post.id])}#feedback-{fb.id}")

    return render(
        request,
        'project.html',
        _post_detail_context(request, post, feedback_form=form),
        status=400,
    )


@require_POST
def delete_structured_feedback(request, post_id, feedback_id):
    if not request.user.is_authenticated:
        return redirect(f'/login/?next=/posts/{post_id}/')

    post = get_object_or_404(Post, id=post_id)
    fb = get_object_or_404(StructuredFeedback, id=feedback_id, post=post)
    if fb.author != request.user and post.author != request.user:
        raise Http404("Feedback not found.")

    fb.delete()
    messages.success(request, 'Structured feedback deleted.')
    return redirect(f"{reverse('post_detail', args=[post.id])}#structured-feedback")


# ---------------------------------------------------------------------------
# Polymorphic 5-Star Ratings
# ---------------------------------------------------------------------------

@require_POST
def rate_object(request, target_type, object_id):
    is_json = _wants_json(request)
    model_cls = RATEABLE_MODELS.get(target_type)
    if model_cls is None:
        raise Http404("Invalid rating target.")

    if not request.user.is_authenticated:
        if is_json:
            return JsonResponse(
                {'error': 'You must be logged in to rate.', 'login_required': True},
                status=401,
            )
        next_url = request.META.get('HTTP_REFERER') or '/'
        return redirect(f'/login/?next={next_url}')

    obj = get_object_or_404(model_cls, id=object_id)

    raw_score = None
    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8'))
            raw_score = payload.get('score')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'error': 'Invalid JSON data.'}, status=400)
    else:
        raw_score = request.POST.get('score')

    try:
        score = int(raw_score)
    except (TypeError, ValueError):
        score = 0

    if not 1 <= score <= 5:
        if is_json:
            return JsonResponse({'error': 'Rating must be an integer from 1 to 5.'}, status=400)
        messages.error(request, 'Rating must be between 1 and 5.')
        return redirect(request.META.get('HTTP_REFERER') or '/')

    ct = ContentType.objects.get_for_model(model_cls)
    Rating.objects.update_or_create(
        user=request.user,
        content_type=ct,
        object_id=obj.id,
        defaults={'score': score},
    )

    summary = get_rating_summary(model_cls, obj.id, request.user)
    if is_json:
        return JsonResponse({
            'success': True,
            'target_type': target_type,
            'object_id': obj.id,
            **summary,
        })

    return redirect(request.META.get('HTTP_REFERER') or '/')


# ---------------------------------------------------------------------------
# Creator Helpful Signal (post owner only)
# ---------------------------------------------------------------------------

@require_POST
def toggle_helpful(request, post_id, target_type, object_id):
    if not request.user.is_authenticated:
        return redirect(f'/login/?next=/posts/{post_id}/')

    model_cls = HELPFUL_MODELS.get(target_type)
    if model_cls is None:
        raise Http404("Invalid target type.")

    post = get_object_or_404(Post, id=post_id, author=request.user)
    obj = get_object_or_404(model_cls, id=object_id, post=post)
    obj.creator_helpful = not obj.creator_helpful
    obj.save(update_fields=['creator_helpful'])

    anchor = f"{'feedback' if target_type == 'feedback' else 'comment'}-{obj.id}"
    return redirect(f"{reverse('post_detail', args=[post.id])}#{anchor}")
