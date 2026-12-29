from django.urls import path
from . import views

urlpatterns = [
    # Public pages
    path('', views.index, name='index'),
    path('index.html', views.index, name='index_html'),
    path('explore/', views.explore, name='explore'),
    path('explore.html', views.explore, name='explore_html'),
    path('project.html', views.project, name='project'),
    path('feedback.html', views.feedback, name='feedback'),

    # Post CRUD
    path('create/', views.create, name='create'),
    path('create.html', views.create, name='create_html'),
    path('posts/<int:post_id>/', views.post_detail, name='post_detail'),
    path('posts/<int:post_id>/edit/', views.edit_post, name='edit_post'),
    path('posts/<int:post_id>/delete/', views.delete_post, name='delete_post'),

    # Dashboard & profiles
    path('dashboard/', views.dashboard, name='dashboard'),
    path('users/<str:username>/', views.public_profile, name='public_profile'),

    # Simple comments
    path('posts/<int:post_id>/comments/', views.add_comment, name='add_comment'),
    path('posts/<int:post_id>/comments/<int:comment_id>/edit/', views.edit_comment, name='edit_comment'),
    path('posts/<int:post_id>/comments/<int:comment_id>/delete/', views.delete_comment, name='delete_comment'),

    # Structured feedback (Q&A)
    path('posts/<int:post_id>/feedback/', views.add_structured_feedback, name='add_structured_feedback'),
    path('posts/<int:post_id>/feedback/<int:feedback_id>/delete/', views.delete_structured_feedback, name='delete_structured_feedback'),

    # Polymorphic 5-star ratings (post | comment | feedback)
    path('rate/<str:target_type>/<int:object_id>/', views.rate_object, name='rate_object'),

    # Creator "helpful" signal (comment | feedback, post author only)
    path('posts/<int:post_id>/helpful/<str:target_type>/<int:object_id>/', views.toggle_helpful, name='toggle_helpful'),

    # JSON API
    path('api/posts/', views.api_posts, name='api_posts'),
    path('api/rate/<str:target_type>/<int:object_id>/', views.rate_object, name='api_rate_object'),
]
