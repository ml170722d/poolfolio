from django import forms
from django.forms import BaseFormSet, formset_factory
from django.utils import timezone

from apps.securities.models import Security
from poolfolio.forms import BootstrapFormMixin, DateTimeLocalInput

MONEY_KWARGS = {"max_digits": 28, "decimal_places": 8, "min_value": 0}
QUANTITY_KWARGS = {"max_digits": 48, "decimal_places": 24, "min_value": 0}


class ReconciliationForm(BootstrapFormMixin, forms.Form):
    timestamp = forms.DateTimeField(initial=timezone.now, widget=DateTimeLocalInput())
    broker_cash = forms.DecimalField(**MONEY_KWARGS)
    broker_net_liquidation_value = forms.DecimalField(
        label="Broker net liquidation value", **MONEY_KWARGS
    )
    tolerance = forms.DecimalField(initial="0.05", **MONEY_KWARGS)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class ReconciliationLineForm(BootstrapFormMixin, forms.Form):
    security = forms.ModelChoiceField(queryset=Security.objects.none(), required=False)
    broker_quantity = forms.DecimalField(required=False, **QUANTITY_KWARGS)
    broker_price = forms.DecimalField(required=False, **MONEY_KWARGS)
    broker_market_value = forms.DecimalField(required=False, **MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["security"].queryset = Security.objects.order_by("ticker")

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("security"):
            if any(
                cleaned.get(field)
                for field in ("broker_quantity", "broker_price", "broker_market_value")
            ):
                self.add_error("security", "Choose a security for this broker position.")
            return cleaned
        if cleaned.get("broker_quantity") is None:
            self.add_error("broker_quantity", "Enter the broker quantity.")
        if cleaned.get("broker_market_value") is None and cleaned.get("broker_price") is None:
            raise forms.ValidationError("Enter a broker price or market value.")
        return cleaned


class BaseReconciliationLineFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        securities = [
            form.cleaned_data.get("security")
            for form in self.forms
            if hasattr(form, "cleaned_data") and form.cleaned_data.get("security")
        ]
        if len({security.pk for security in securities}) != len(securities):
            raise forms.ValidationError("Each security can appear only once.")


ReconciliationLineFormSet = formset_factory(
    ReconciliationLineForm,
    formset=BaseReconciliationLineFormSet,
    extra=8,
    max_num=100,
)
