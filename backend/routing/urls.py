from django.urls import path

from . import views

urlpatterns = [
    path('health/', views.health, name='health'),
    path('routes/', views.plan_routes, name='plan-routes'),
    path('heatmap/', views.corridor_heatmap, name='corridor-heatmap'),
]
