from apps.accounts.authorization import can_manage_financial_data, role_for


def authorization(request):
    if not request.user.is_authenticated:
        return {"current_role": None, "can_manage": False}
    return {
        "current_role": role_for(request.user),
        "can_manage": can_manage_financial_data(request.user),
    }
