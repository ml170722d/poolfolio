from django import forms

from apps.members.models import Member
from poolfolio.forms import BootstrapFormMixin


class MemberForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Member
        fields = ("name", "email", "active")
