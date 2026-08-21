from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
     path('support/', views.financial_support, name='financial_support'),
    path('register/<str:role>/', views.register, name='register'),
]