from django.core.exceptions import ValidationError


class AccountingError(ValidationError):
    pass


class MissingHistoricalPrice(AccountingError):
    pass
