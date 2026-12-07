"""
URL routing for teacher exam management under /teacher/exams/.
"""

# Django path helper.
from django.urls import path

# Local view imports from exams.
from . import views

urlpatterns = [
    path("teacher/exams/create/", views.exam_create_view, name="exam_create"),
    path("teacher/exams/<int:exam_id>/", views.exam_detail_view, name="exam_detail"),
    path("teacher/exams/<int:exam_id>/edit/", views.exam_edit_view, name="exam_edit"),
    path("teacher/exams/<int:exam_id>/publish/", views.exam_publish_view, name="exam_publish"),
    path("teacher/exams/<int:exam_id>/delete/", views.exam_delete_view, name="exam_delete"),
    path(
        "teacher/exams/<int:exam_id>/questions/<int:question_id>/delete/",
        views.question_delete_view,
        name="question_delete",
    ),
]
