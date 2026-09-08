from datetime import date

from django import forms

from apps.members.models import Member
from poolfolio.forms import BootstrapFormMixin


class MemberStatementForm(BootstrapFormMixin, forms.Form):
    member = forms.ModelChoiceField(queryset=Member.objects.none())
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), initial=date.today)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.order_by("name")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start_date") and cleaned.get("end_date"):
            if cleaned["start_date"] > cleaned["end_date"]:
                raise forms.ValidationError("Start date must not be after end date.")
        return cleaned


class TransactionImportForm(BootstrapFormMixin, forms.Form):
    csv_file = forms.FileField(label="CSV file")

    def clean_csv_file(self):
        uploaded = self.cleaned_data["csv_file"]
        if uploaded.size > 5 * 1024 * 1024:
            raise forms.ValidationError("CSV file must be 5 MB or smaller.")
        if not uploaded.name.lower().endswith(".csv"):
            raise forms.ValidationError("Choose a .csv file.")
        return uploaded
