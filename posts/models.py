from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models


class Rating(models.Model):
    """Single 1-5 star rating attached polymorphically to Post, Comment, or StructuredFeedback."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ratings',
    )
    score = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'content_type', 'object_id'],
                name='unique_user_object_rating',
            ),
            models.CheckConstraint(
                condition=models.Q(score__gte=1, score__lte=5),
                name='rating_score_between_1_and_5',
            ),
        ]
        indexes = [
            models.Index(fields=['content_type', 'object_id']),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.score}/5 on {self.content_type.model}#{self.object_id}"


class Post(models.Model):
    title = models.CharField(max_length=200)
    body = models.TextField()
    project_url = models.URLField(
        max_length=500,
        blank=True,
        default='',
        validators=[URLValidator(schemes=['http', 'https'])],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='posts',
    )
    ratings = GenericRelation(Rating, related_query_name='post')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        author_name = self.author.username if self.author else "Unknown author"
        return f"{self.title} (by {author_name})"


class PostQuestion(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name='questions',
    )
    text = models.CharField(max_length=500)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"Q{self.order + 1} on Post#{self.post_id}: {self.text[:50]}"


class Comment(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    content = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    creator_helpful = models.BooleanField(default=False)
    ratings = GenericRelation(Rating, related_query_name='comment')

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"Comment by {self.author.username} on '{self.post.title}'"


class StructuredFeedback(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name='structured_feedbacks',
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='structured_feedbacks',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    creator_helpful = models.BooleanField(default=False)
    ratings = GenericRelation(Rating, related_query_name='structured_feedback')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Structured feedback by {self.author.username} on '{self.post.title}'"


class QuestionAnswer(models.Model):
    feedback = models.ForeignKey(
        StructuredFeedback,
        on_delete=models.CASCADE,
        related_name='answers',
    )
    question = models.ForeignKey(
        PostQuestion,
        on_delete=models.CASCADE,
        related_name='answers',
    )
    body = models.TextField(max_length=2000)

    class Meta:
        ordering = ['question__order', 'question_id']
        constraints = [
            models.UniqueConstraint(
                fields=['feedback', 'question'],
                name='unique_feedback_question_answer',
            ),
        ]

    def __str__(self):
        return f"Answer to Q#{self.question_id} in Feedback#{self.feedback_id}"
