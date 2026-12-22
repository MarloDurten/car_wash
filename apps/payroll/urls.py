from django.urls import path

from . import views

app_name = "payroll"

urlpatterns = [
    path("", views.PayoutListView.as_view(), name="list"),
    path("new/", views.PayoutCreateView.as_view(), name="create"),
    path("reconciliation/", views.PayrollReconciliationView.as_view(), name="reconciliation"),
]
