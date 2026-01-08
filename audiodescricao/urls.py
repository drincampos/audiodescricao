from django.urls import path

from . import views

app_name = 'audiodescricao'

urlpatterns = [
    path('', views.index, name='index'),
    path('api/descricao-imagem/', views.describe_image, name='describe_image'),
    path('api/audio/gerar/', views.generate_audio, name='generate_audio'),
    path('api/audio/salvar/', views.save_audio, name='save_audio'),
]
