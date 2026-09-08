from django import forms
from django.utils import timezone

from apps.securities.models import PriceSource, Security
from poolfolio.forms import BootstrapFormMixin, DateTimeLocalInput


class SecurityForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Security
        fields = ("ticker", "name", "isin", "exchange", "currency", "security_type", "active")


class SecurityLookupForm(BootstrapFormMixin, forms.Form):
    ticker = forms.CharField(
        max_length=32,
        required=False,
        help_text="Use the exchange ticker when known, for example VWRL.AS or SAP.DE.",
    )
    isin = forms.CharField(
        label="ISIN",
        max_length=12,
        required=False,
        help_text="Enter the 12-character ISIN when the ticker is unknown.",
    )

    def clean(self):
        cleaned = super().clean()
        ticker = (cleaned.get("ticker") or "").strip().upper()
        isin = (cleaned.get("isin") or "").strip().upper()
        if not ticker and not isin:
            raise forms.ValidationError("Enter a ticker or ISIN.")
        if isin and len(isin) != 12:
            self.add_error("isin", "An ISIN must contain exactly 12 characters.")
        cleaned["ticker"] = ticker
        cleaned["isin"] = isin
        return cleaned


class PriceForm(BootstrapFormMixin, forms.Form):
    security = forms.ModelChoiceField(queryset=Security.objects.none())
    price = forms.DecimalField(
        max_digits=28,
        decimal_places=3,
        min_value=0,
        widget=forms.NumberInput(attrs={"step": "0.001"}),
    )
    timestamp = forms.DateTimeField(initial=timezone.now, widget=DateTimeLocalInput())
    source = forms.ChoiceField(choices=PriceSource, initial=PriceSource.MANUAL)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["security"].queryset = Security.objects.filter(active=True).order_by("ticker")
