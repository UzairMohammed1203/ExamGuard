"""
URL routing for Student, Teacher, and Admin dashboards and exam lists.
"""

# Django path helper.
from django.urls import path

# Local view imports from dashboard.
from . import views

urlpatterns = [
    path("student/", views.student_dashboard_view, name="student_dashboard"),
    path("student/exams/<str:status>/", views.student_exam_list_view, name="student_exam_list"),
    path("teacher/", views.teacher_dashboard_view, name="teacher_dashboard"),
    path("teacher/exams/<int:exam_id>/stats/", views.exam_statistics_view, name="exam_stats"),
    path("teacher/exams/<int:exam_id>/students/", views.exam_student_records_view, name="exam_students"),
    path("teacher/attempts/<int:attempt_id>/", views.teacher_attempt_detail_view, name="teacher_attempt_detail"),
    path("teacher/review/", views.teacher_review_list_view, name="teacher_review_list"),
    path("teacher/review/<int:attempt_id>/", views.teacher_review_detail_view, name="teacher_review_detail"),
    path("teacher/exams/<str:status>/", views.teacher_exam_list_view, name="teacher_exam_list"),
    path("manage/", views.admin_dashboard_view, name="admin_dashboard"),
    path("manage/attempts/", views.admin_attempts_list_view, name="admin_attempts_list"),
    path("manage/attempts/<int:attempt_id>/", views.admin_attempt_detail_view, name="admin_attempt_detail"),
]
