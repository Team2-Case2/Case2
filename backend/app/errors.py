class UserError(Exception):
    """Ошибка во входных данных: текст показывается пользователю (HTTP 400)."""


class ServiceError(Exception):
    """Недоступен внешний сервис или он ответил неверно (HTTP 502)."""
