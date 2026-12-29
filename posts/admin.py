from django.contrib import admin
from .models import Comment, Post, PostQuestion, QuestionAnswer, Rating, StructuredFeedback


class PostQuestionInline(admin.TabularInline):
    model = PostQuestion
    extra = 0


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'author', 'project_url', 'comments_count', 'feedback_count', 'created_at')
    list_filter = ('author', 'created_at')
    search_fields = ('title', 'body', 'project_url', 'author__username')
    ordering = ('-created_at',)
    raw_id_fields = ('author',)
    inlines = [PostQuestionInline]

    def comments_count(self, obj):
        return obj.comments.count()

    def feedback_count(self, obj):
        return obj.structured_feedbacks.count()


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'post', 'author', 'created_at', 'updated_at')
    search_fields = ('content', 'author__username', 'post__title')
    raw_id_fields = ('author', 'post')


class QuestionAnswerInline(admin.TabularInline):
    model = QuestionAnswer
    extra = 0


@admin.register(StructuredFeedback)
class StructuredFeedbackAdmin(admin.ModelAdmin):
    list_display = ('id', 'post', 'author', 'created_at')
    raw_id_fields = ('author', 'post')
    inlines = [QuestionAnswerInline]


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'score', 'content_type', 'object_id', 'updated_at')
    list_filter = ('score', 'content_type')
    raw_id_fields = ('user',)
