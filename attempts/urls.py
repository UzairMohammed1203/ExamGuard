"""
URL routing for student exam-taking pages and JSON endpoints.
"""

# Django path helper.
from django.urls import path

# Local view imports from attempts.
from . import views

urlpatterns = [
    path("exam/<int:exam_id>/instructions/", views.exam_instructions_view, name="exam_instructions"),
    path("exam/<int:exam_id>/start/", views.exam_start_view, name="exam_start"),
    path("exam/<int:exam_id>/take/", views.exam_take_view, name="exam_take"),
    path("attempt/<int:attempt_id>/autosave/", views.autosave_answer_view, name="attempt_autosave"),
    path("attempt/<int:attempt_id>/violation/", views.record_violation_view, name="attempt_violation"),
    path("attempt/<int:attempt_id>/snapshot/", views.upload_snapshot_view, name="attempt_snapshot"),
    path("attempt/<int:attempt_id>/submit/", views.submit_attempt_view, name="attempt_submit"),
    path("attempt/<int:attempt_id>/time/", views.attempt_time_view, name="attempt_time"),
    path("attempt/<int:attempt_id>/result/", views.attempt_result_view, name="attempt_result"),
]
