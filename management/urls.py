from django.urls import path
from . import views

app_name = "management"


urlpatterns = [
    path("approve/<uuid:request_id>/", views.approve_request, name="approve_request"),
    path("reject/<uuid:request_id>/", views.reject_request, name="reject_request"),
    path("view-pledge/<uuid:request_id>/", views.view_pledge, name="view_pledge"),
    path("view-eligibility/<uuid:request_id>/", views.view_eligibility_proof, name="view_eligibility_proof"),
    path("assign_examiner/<uuid:circle_id>/<uuid:teacher_id>/", views.assign_examiner, name="assign_examiner"),
    path("remove_examiner/<uuid:circle_id>/", views.remove_examiner, name="remove_examiner"),
    
    # API Endpoints for Flutter
    path("api/stats/dashboard/", views.api_dashboard_stats, name="api_dashboard_stats"),
    path("api/stats/sync/", views.api_sync_stats, name="api_sync_stats"),
    path("api/register/<str:role>/", views.api_register, name="api_register"),
    path("api/forgot-password/", views.api_forgot_password, name="api_forgot_password"),
    path("api/settings/", views.api_system_settings, name="api_system_settings"),
    path("api/create_user/", views.create_management_user, name="create_management_user"),
]