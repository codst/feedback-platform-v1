from django import forms
from django.forms import inlineformset_factory
from .models import Comment, Post, PostQuestion


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = ['title', 'project_url', 'body']
        widgets = {
            'title': forms.TextInput(attrs={
                'placeholder': "What's your project?",
                'id': 'post-title',
            }),
            'project_url': forms.URLInput(attrs={
                'placeholder': 'https://example.com (optional)',
                'id': 'post-project-url',
            }),
            'body': forms.Textarea(attrs={
                'placeholder': 'Describe what you built and what kind of feedback helps most...',
                'id': 'post-body',
            }),
        }
        error_messages = {
            'title': {
                'required': 'Please enter a title.',
                'max_length': 'Title must be 200 characters or fewer.',
            },
            'project_url': {
                'invalid': 'Enter a valid http:// or https:// URL.',
            },
            'body': {
                'required': 'Please enter a description.',
            },
        }

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if not title:
            raise forms.ValidationError('Please enter a title.')
        return title

    def clean_project_url(self):
        return (self.cleaned_data.get('project_url') or '').strip()

    def clean_body(self):
        body = self.cleaned_data.get('body', '').strip()
        if not body:
            raise forms.ValidationError('Please enter a description.')
        return body


class PostQuestionForm(forms.ModelForm):
    class Meta:
        model = PostQuestion
        fields = ['text']
        widgets = {
            'text': forms.TextInput(attrs={
                'placeholder': 'e.g. Is the onboarding flow clear on mobile?',
                'class': 'question-input',
            }),
        }

    def clean_text(self):
        return self.cleaned_data.get('text', '').strip()


PostQuestionFormSet = inlineformset_factory(
    Post,
    PostQuestion,
    form=PostQuestionForm,
    extra=0,
    can_delete=True,
    validate_min=False,
)


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ['content']
        widgets = {
            'content': forms.Textarea(attrs={
                'placeholder': 'Leave a quick freeform comment...',
                'id': 'comment-content',
                'rows': 3,
            }),
        }
        error_messages = {
            'content': {
                'required': 'Comment cannot be empty.',
                'max_length': 'Comment must be 2000 characters or fewer.',
            },
        }

    def clean_content(self):
        content = self.cleaned_data.get('content', '').strip()
        if not content:
            raise forms.ValidationError('Comment cannot be empty.')
        return content


class StructuredFeedbackForm(forms.Form):
    """
    Dynamically generates one required Textarea per PostQuestion.
    Fails validation unless every question on the post has a non-empty answer.
    """
    def __init__(self, *args, questions, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = list(questions)
        for q in self.questions:
            self.fields[f'q_{q.id}'] = forms.CharField(
                label=q.text,
                max_length=2000,
                required=True,
                widget=forms.Textarea(attrs={
                    'rows': 2,
                    'placeholder': 'Your answer...',
                    'class': 'qa-answer-input',
                }),
                error_messages={
                    'required': 'Please answer this question.',
                    'max_length': 'Answer must be 2000 characters or fewer.',
                },
            )

    def clean(self):
        cleaned = super().clean()
        if not self.questions:
            raise forms.ValidationError('This post has no feedback questions.')
        for q in self.questions:
            key = f'q_{q.id}'
            val = (cleaned.get(key) or '').strip()
            if not val:
                self.add_error(key, 'Please answer this question.')
            else:
                cleaned[key] = val
        return cleaned
