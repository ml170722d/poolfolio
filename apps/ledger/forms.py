import uuid

from django import forms
from django.forms import BaseFormSet, formset_factory
from django.utils import timezone

from apps.funds.models import Fund, FundStatus
from apps.members.models import Member
from apps.securities.models import Security
from poolfolio.forms import BootstrapFormMixin, DateTimeLocalInput

MONEY_KWARGS = {
    "max_digits": 28,
    "decimal_places": 2,
    "min_value": 0,
    "widget": forms.NumberInput(attrs={"step": "0.01"}),
}
PRICE_KWARGS = {
    "max_digits": 28,
    "decimal_places": 3,
    "min_value": 0,
    "widget": forms.NumberInput(attrs={"step": "0.001"}),
}
QUANTITY_KWARGS = {
    "max_digits": 48,
    "decimal_places": 6,
    "min_value": 0,
    "widget": forms.NumberInput(attrs={"step": "0.000001"}),
}


def automatic_external_reference() -> str:
    timestamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    return f"PF-{timestamp}-{uuid.uuid4().hex[:6].upper()}"


class TransactionForm(BootstrapFormMixin, forms.Form):
    timestamp = forms.DateTimeField(initial=timezone.now, widget=DateTimeLocalInput())
    external_reference = forms.CharField(
        max_length=255,
        required=False,
        initial=automatic_external_reference,
        help_text=(
            "Generated automatically. Replace it with a bank or broker reference if available."
        ),
    )
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class MemberAmountForm(TransactionForm):
    member = forms.ModelChoiceField(queryset=Member.objects.none())
    amount = forms.DecimalField(**MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.filter(active=True).order_by("name")


class FundSubscriptionForm(MemberAmountForm):
    fund = forms.ModelChoiceField(queryset=Fund.objects.none())
    valuation_price = forms.DecimalField(required=False, **PRICE_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fund"].queryset = Fund.objects.filter(status=FundStatus.ACTIVE).select_related(
            "security"
        )


class FundRedemptionForm(FundSubscriptionForm):
    pass


class FundingAllocationForm(BootstrapFormMixin, forms.Form):
    member = forms.ModelChoiceField(queryset=Member.objects.none(), required=False)
    amount = forms.DecimalField(required=False, **MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.filter(active=True).order_by("name")

    def clean(self):
        cleaned = super().clean()
        if bool(cleaned.get("member")) != bool(cleaned.get("amount")):
            raise forms.ValidationError(
                "Choose both a member and an amount, or leave the row blank."
            )
        return cleaned


class BaseFundingAllocationFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        members = [
            form.cleaned_data.get("member")
            for form in self.forms
            if hasattr(form, "cleaned_data") and form.cleaned_data.get("member")
        ]
        if len({member.pk for member in members}) != len(members):
            raise forms.ValidationError("Each member can appear only once in a funding allocation.")


FundingAllocationFormSet = formset_factory(
    FundingAllocationForm,
    formset=BaseFundingAllocationFormSet,
    extra=4,
    max_num=20,
)


class BuyInvestmentForm(TransactionForm):
    security = forms.ModelChoiceField(
        label="Security",
        queryset=Security.objects.none(),
        help_text="Select the stock or ETF. Its latest tracked price is filled automatically.",
    )
    share_quantity = forms.DecimalField(label="Shares bought", **QUANTITY_KWARGS)
    security_price = forms.DecimalField(
        label="Price per share",
        help_text="Current tracked price; correct it to the actual execution price if needed.",
        **PRICE_KWARGS,
    )
    fee = forms.DecimalField(initial=0, **MONEY_KWARGS)
    valuation_price = forms.DecimalField(
        required=False,
        help_text=(
            "Leave blank normally. Use only for a backdated purchase when the Fund's fair market "
            "price immediately before new money entered differed from the execution price."
        ),
        **PRICE_KWARGS,
    )
    allocate_pro_rata = forms.BooleanField(
        required=False,
        help_text=(
            "Instead of naming payers, split the settled purchase cost among all members in "
            "proportion to their available cash."
        ),
    )
    use_fund_cash = forms.BooleanField(
        required=False,
        help_text="Buy with cash already inside the active Fund; no member units are issued.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        securities = Security.objects.filter(active=True).order_by("ticker")
        self.fields["security"].queryset = securities
        if not self.is_bound and securities.count() == 1:
            security = securities.first()
            self.initial["security"] = security
            latest = security.prices.order_by("-timestamp").first()
            if latest is not None:
                self.initial["security_price"] = f"{latest.price:.3f}"

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("allocate_pro_rata") and cleaned.get("use_fund_cash"):
            raise forms.ValidationError("Choose either member funding or existing Fund cash.")
        return cleaned


class SellInvestmentForm(TransactionForm):
    fund = forms.ModelChoiceField(queryset=Fund.objects.none())
    share_quantity = forms.DecimalField(**QUANTITY_KWARGS)
    security_price = forms.DecimalField(**PRICE_KWARGS)
    fee = forms.DecimalField(initial=0, **MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fund"].queryset = Fund.objects.filter(status=FundStatus.ACTIVE).select_related(
            "security"
        )


class DividendForm(TransactionForm):
    fund = forms.ModelChoiceField(queryset=Fund.objects.none())
    amount = forms.DecimalField(label="Gross dividend", **MONEY_KWARGS)
    withholding_tax = forms.DecimalField(initial=0, **MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fund"].queryset = Fund.objects.filter(status=FundStatus.ACTIVE).select_related(
            "security"
        )


class CostForm(TransactionForm):
    charge_to = forms.ChoiceField(
        choices=(
            ("FUND", "One investment Fund"),
            ("MEMBER", "One member's cash"),
            ("PRO_RATA", "All Funds pro-rata by NAV"),
        )
    )
    fund = forms.ModelChoiceField(queryset=Fund.objects.none(), required=False)
    member = forms.ModelChoiceField(queryset=Member.objects.none(), required=False)
    amount = forms.DecimalField(**MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fund"].queryset = Fund.objects.filter(status=FundStatus.ACTIVE)
        self.fields["member"].queryset = Member.objects.filter(active=True)

    def clean(self):
        cleaned = super().clean()
        target = cleaned.get("charge_to")
        if target == "FUND" and not cleaned.get("fund"):
            self.add_error("fund", "Choose the Fund that bears this cost.")
        if target == "MEMBER" and not cleaned.get("member"):
            self.add_error("member", "Choose the member whose cash bears this cost.")
        return cleaned


class StockSplitForm(TransactionForm):
    fund = forms.ModelChoiceField(queryset=Fund.objects.none())
    ratio = forms.DecimalField(max_digits=28, decimal_places=12, min_value=0)
    post_split_price = forms.DecimalField(required=False, **PRICE_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fund"].queryset = Fund.objects.filter(status=FundStatus.ACTIVE)


class CashTransferForm(TransactionForm):
    source = forms.ModelChoiceField(queryset=Member.objects.none())
    destination = forms.ModelChoiceField(queryset=Member.objects.none())
    amount = forms.DecimalField(**MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        members = Member.objects.filter(active=True).order_by("name")
        self.fields["source"].queryset = members
        self.fields["destination"].queryset = members


class SwitchInvestmentForm(TransactionForm):
    source_fund = forms.ModelChoiceField(queryset=Fund.objects.none())
    source_share_quantity = forms.DecimalField(**QUANTITY_KWARGS)
    source_security_price = forms.DecimalField(**PRICE_KWARGS)
    source_fee = forms.DecimalField(initial=0, **MONEY_KWARGS)
    destination_security = forms.ModelChoiceField(queryset=Security.objects.none())
    destination_share_quantity = forms.DecimalField(**QUANTITY_KWARGS)
    destination_security_price = forms.DecimalField(**PRICE_KWARGS)
    destination_fee = forms.DecimalField(initial=0, **MONEY_KWARGS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["source_fund"].queryset = Fund.objects.filter(
            status=FundStatus.ACTIVE
        ).select_related("security")
        self.fields["destination_security"].queryset = Security.objects.filter(active=True)
