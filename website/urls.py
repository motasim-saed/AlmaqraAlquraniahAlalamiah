from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('register/<str:role>/', views.register, name='register'),
]