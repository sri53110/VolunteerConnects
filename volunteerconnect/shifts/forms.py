from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import Shift, Volunteer

User = get_user_model()
DT_FORMAT = "%Y-%m-%dT%H:%M"


class RegisterForm(UserCreationForm):
    """Self-registration always creates the lowest role (volunteer). No personal data is collected."""

    class Meta:
        model = User
        fields = ("username",)

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            Volunteer.objects.get_or_create(user=user, defaults={"role": Volunteer.VOLUNTEER})
        return user


class ShiftForm(forms.ModelForm):
    class Meta:
        model = Shift
        fields = ["event", "zone", "title", "start", "end", "capacity", "status"]
        widgets = {
            "start": forms.DateTimeInput(attrs={"type": "datetime-local"}, format=DT_FORMAT),
            "end": forms.DateTimeInput(attrs={"type": "datetime-local"}, format=DT_FORMAT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start"].input_formats = [DT_FORMAT]
        self.fields["end"].input_formats = [DT_FORMAT]
        self.fields["status"].choices = [(Shift.DRAFT, "Draft"), (Shift.PUBLISHED, "Published")]

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end and end <= start:
            self.add_error("end", "End must be after the start.")
        return data
