from django.contrib.auth import views as auth_views
from django.urls import path

from webapp import views

urlpatterns = [
    path('login/', auth_views.LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('', views.converter, name='converter'),
    path('upload/', views.upload, name='upload'),
    path('package/<uuid:uid>/', views.package, name='package'),
    path('package/<uuid:uid>/convert/', views.convert, name='convert'),
    path('users/', views.users, name='users'),
    path('users/<int:user_id>/permissions/', views.permissions, name='permissions'),
    path('users/<int:user_id>/delete/', views.delete_user, name='delete_user'),
    path('plugins/', views.plugins, name='plugins'),
]
