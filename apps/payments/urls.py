from django.urls import path

from .views import CloseOrderWithPaymentView, RefundClosedOrderView, ReopenClosedOrderView

app_name = "payments"

urlpatterns = [
    path("orders/<int:order_id>/close/", CloseOrderWithPaymentView.as_view(), name="close_order"),
    path("orders/<int:order_id>/reopen/", ReopenClosedOrderView.as_view(), name="reopen_order"),
    path("orders/<int:order_id>/refund/", RefundClosedOrderView.as_view(), name="refund_order"),
]
