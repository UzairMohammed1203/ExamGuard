"""
Forms for the exams app: creating/editing exams (with cheating rules)
and adding MCQ, short-answer, or code questions.
"""

# Django imports for forms and date-time inputs.
from django import forms

# Local model imports from exams and accounts.
from accounts.models import Branch
from .models import Exam, Question


class ExamForm(forms.ModelForm):
    """Form for teachers to create or edit an exam and its proctoring rules."""

    class Meta:
        model = Exam
        fields = [
            "title",
            "description",
            "branch",
            "start_time",
            "end_time",
            "duration_minutes",
            "passing_marks",
            "require_camera",
            "require_fullscreen",
            "max_violations",
            "block_copy_paste",
            "shuffle_questions",
            "shuffle_options",
            "show_correct_answers",
            "snapshot_mode",
            "max_snapshots_per_attempt",
            "snapshot_interval_seconds",
        ]
        # Render HTML5 datetime-local inputs with Bootstrap classes for clear entry.
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "branch": forms.Select(attrs={"class": "form-select"}),
            "start_time": forms.DateTimeInput(
                attrs={"class": "form-control", "type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "end_time": forms.DateTimeInput(
                attrs={"class": "form-control", "type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "duration_minutes": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "passing_marks": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "max_violations": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "snapshot_mode": forms.Select(attrs={"class": "form-select", "id": "id_snapshot_mode"}),
            "max_snapshots_per_attempt": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "snapshot_interval_seconds": forms.NumberInput(attrs={"class": "form-control", "min": 60}),
            "require_camera": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "require_fullscreen": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "block_copy_paste": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "shuffle_questions": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "shuffle_options": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "show_correct_answers": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        """Ensure HTML5 datetime-local format parses cleanly on submit and prefill."""
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.all()
        self.fields["start_time"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]
        self.fields["end_time"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]

    def clean(self):
        """Ensure end_time is after start_time, duration is positive, and snapshot settings are valid."""
        cleaned_data = super().clean()
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        duration_minutes = cleaned_data.get("duration_minutes")
        snapshot_mode = cleaned_data.get("snapshot_mode")
        snapshot_interval = cleaned_data.get("snapshot_interval_seconds")
        max_snapshots = cleaned_data.get("max_snapshots_per_attempt")

        if start_time and end_time and end_time <= start_time:
            self.add_error("end_time", "End time must be after start time.")
        if duration_minutes is not None and duration_minutes <= 0:
            self.add_error("duration_minutes", "Duration must be greater than 0 minutes.")

        # Enforce minimum 60-second interval when periodic snapshots are selected.
        if snapshot_mode == Exam.SnapshotMode.PERIODIC:
            if snapshot_interval is None or snapshot_interval < 60:
                self.add_error("snapshot_interval_seconds", "Periodic snapshot interval must be at least 60 seconds.")
        elif snapshot_interval is None:
            cleaned_data["snapshot_interval_seconds"] = 180

        if max_snapshots is not None and max_snapshots < 1:
            self.add_error("max_snapshots_per_attempt", "Maximum snapshots must be at least 1.")

        return cleaned_data


class QuestionForm(forms.Form):
    """Unified builder form for adding an MCQ (4 options), short-answer, or code question."""

    question_type = forms.ChoiceField(
        choices=Question.Type.choices,
        widget=forms.Select(attrs={"class": "form-select", "id": "id_question_type"}),
    )
    order = forms.IntegerField(
        min_value=1,
        initial=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    marks = forms.IntegerField(
        min_value=1,
        initial=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    text = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Enter the question prompt"}),
    )

    # Four MCQ option inputs (validated only when question_type == 'mcq').
    option_1 = forms.CharField(required=False, max_length=500, widget=forms.TextInput(attrs={"class": "form-control"}))
    option_2 = forms.CharField(required=False, max_length=500, widget=forms.TextInput(attrs={"class": "form-control"}))
    option_3 = forms.CharField(required=False, max_length=500, widget=forms.TextInput(attrs={"class": "form-control"}))
    option_4 = forms.CharField(required=False, max_length=500, widget=forms.TextInput(attrs={"class": "form-control"}))
    correct_option = forms.ChoiceField(
        required=False,
        choices=[("0", "Option 1"), ("1", "Option 2"), ("2", "Option 3"), ("3", "Option 4")],
        initial="0",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    # Optional sample I/O fields used for code questions.
    sample_input = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )
    expected_output = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )

    def clean(self):
        """Enforce 4 non-empty options and 1 correct index whenever question_type is MCQ."""
        cleaned_data = super().clean()
        q_type = cleaned_data.get("question_type")

        if q_type == Question.Type.MCQ:
            options = [
                (cleaned_data.get("option_1") or "").strip(),
                (cleaned_data.get("option_2") or "").strip(),
                (cleaned_data.get("option_3") or "").strip(),
                (cleaned_data.get("option_4") or "").strip(),
            ]
            if any(not opt for opt in options):
                raise forms.ValidationError("All 4 options are required for an MCQ question.")
            cleaned_data["option_texts"] = options
            correct_raw = cleaned_data.get("correct_option")
            if correct_raw not in ("0", "1", "2", "3"):
                raise forms.ValidationError("Please choose which option is correct.")
            cleaned_data["correct_index"] = int(correct_raw)

        return cleaned_data
