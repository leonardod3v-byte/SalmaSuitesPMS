from django.apps import AppConfig

class HabitacionesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.habitaciones'
    verbose_name = 'Habitaciones'

    def ready(self):
        from . import signals  # noqa: F401
