from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts import views

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view()),
    path("auth/token/", views.LoginView.as_view()),
    path("auth/token/refresh/", TokenRefreshView.as_view()),
    path("auth/me/", views.MeView.as_view()),
    path("company/", views.CompanyView.as_view()),
    path("company/members/", views.MemberListView.as_view()),
    path("company/members/<uuid:pk>/", views.MemberDetailView.as_view()),
]
