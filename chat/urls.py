from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),

    # 🔥 Direct chat with another user
    path('chat/<str:other_username>/', views.chat_with, name='chat_with'),

    path('upload/', views.upload_file, name='upload'),
    path('download/<int:message_id>/', views.download_file, name='download_file'),
    path('message/<int:message_id>/delete-for-me/', views.delete_for_me, name='delete_for_me'),
    path('message/<int:message_id>/delete-for-everyone/', views.delete_for_everyone, name='delete_for_everyone'),
]