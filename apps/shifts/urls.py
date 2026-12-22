from django.urls import path

from . import views

app_name = "shifts"

urlpatterns = [
    path("open/", views.OpenShiftView.as_view(), name="open"),
    path("close/", views.CloseShiftView.as_view(), name="close"),
    path("history/", views.ShiftListView.as_view(), name="list"),
    path("<int:pk>/", views.ShiftDetailView.as_view(), name="detail"),
    path("<int:pk>/cash-operations/", views.CashOperationCreateView.as_view(), name="cash_operation_create"),
    path("<int:pk>/attendance/", views.ShiftAttendanceAddView.as_view(), name="attendance_add"),
    path("<int:pk>/z-report/", views.ShiftZReportView.as_view(), name="z_report"),
    path("<int:pk>/z-report.csv", views.ShiftZReportCsvView.as_view(), name="z_report_csv"),
]
