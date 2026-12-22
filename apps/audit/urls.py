from django.urls import path

from .views import AuditGlobalHistoryView, AuditOrderHistoryView

app_name = "audit"

urlpatterns = [
    path("audit/history/", AuditGlobalHistoryView.as_view(), name="history"),
    path("audit/orders/<int:order_id>/", AuditOrderHistoryView.as_view(), name="order_history"),
]
