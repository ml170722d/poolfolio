from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from apps.accounts.models import UserProfile, UserRole
from apps.members.models import Member
from poolfolio.forms import BootstrapFormMixin

User = get_user_model()


class PoolfolioUserCreationForm(BootstrapFormMixin, UserCreationForm):
    email = forms.EmailField(required=False)
    role = forms.ChoiceField(choices=UserRole)
    member = forms.ModelChoiceField(queryset=Member.objects.none(), required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email", "role", "member")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.order_by("name")

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            UserProfile.objects.create(
                user=user,
                role=self.cleaned_data["role"],
                member=self.cleaned_data["member"],
                must_change_password=True,
            )
        return user


class PoolfolioUserUpdateForm(BootstrapFormMixin, forms.ModelForm):
    role = forms.ChoiceField(choices=UserRole)
    member = forms.ModelChoiceField(queryset=Member.objects.none(), required=False)

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.order_by("name")
        try:
            profile = self.instance.userprofile
        except UserProfile.DoesNotExist:
            profile = None
        self.fields["role"].initial = profile.role if profile else UserRole.READ_ONLY
        self.fields["member"].initial = profile.member if profile else None

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            UserProfile.objects.update_or_create(
                user=user,
                defaults={
                    "role": self.cleaned_data["role"],
                    "member": self.cleaned_data["member"],
                },
            )
        return user
