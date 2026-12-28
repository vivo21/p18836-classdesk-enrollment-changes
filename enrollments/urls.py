from django.urls import path

from . import views


urlpatterns = [
    path("", views.home, name="home"),
    path("courses/<int:pk>/", views.course_detail, name="course_detail"),
    path("courses/<int:pk>/enroll/", views.course_enroll_form, name="course_enroll_form"),
    path("members/<int:pk>/", views.member_detail, name="member_detail"),
    path("enrollments/<int:pk>/cancel/", views.enrollment_cancel_form, name="enrollment_cancel_form"),
    path("api/courses/", views.api_course_list, name="api_course_list"),
    path("api/courses/<int:pk>/", views.api_course_detail, name="api_course_detail"),
    path("api/members/<int:pk>/", views.api_member_detail, name="api_member_detail"),
    path("api/enrollments/", views.api_create_enrollment, name="api_create_enrollment"),
    path(
        "api/enrollments/<int:pk>/cancel/",
        views.api_cancel_enrollment,
        name="api_cancel_enrollment",
    ),
]
