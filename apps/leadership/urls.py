from django.urls import path

from . import views


app_name = 'leadership'

urlpatterns = [
    path('', views.resources, name='resources'),
    path('documents/new/', views.create_document, name='create_document'),
    path('messages/new/', views.create_message, name='create_message'),
    path('<int:pk>/document/', views.open_document, name='open_document'),
]
