from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("", views.OrderListView.as_view(), name="list"),
    path("my-earnings/", views.WasherMyEarningsView.as_view(), name="my_earnings"),
    path("my-earnings-manager/", views.ManagerMyEarningsView.as_view(), name="my_earnings_manager"),
    path("anpr/recognize/", views.OrderAnprRecognizeView.as_view(), name="anpr_recognize"),
    path("new/", views.OrderCreateView.as_view(), name="create"),
    path("<int:pk>/transition/", views.OrderQuickTransitionView.as_view(), name="quick_transition"),
    path("<int:pk>/delay-reason/", views.OrderDelayReasonView.as_view(), name="delay_reason"),
    path("<int:pk>/cancel/", views.OrderCancelView.as_view(), name="cancel"),
    path("<int:pk>/", views.OrderDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.OrderUpdateView.as_view(), name="update"),
]
