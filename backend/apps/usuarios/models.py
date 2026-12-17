from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class User(AbstractUser):
    ROLES = [
        ('admin', 'Administrador'),
        ('recepcionista', 'Recepcionista'),
    ]

    role = models.CharField(max_length=20, choices=ROLES, default='recepcionista')
    phone = models.CharField(max_length=20, blank=True)
    nombre_completo = models.CharField(max_length=150, blank=True)

    # Eliminamos first_name y last_name
    first_name = None
    last_name = None

    class Meta:
        db_table = 'usuarios'
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'
        constraints = [
            # P0-10: email único sin distinguir mayúsculas. La condición
            # permite que varios usuarios no tengan email (''), algo habitual
            # en el personal que solo inicia sesión con ``username``.
            models.UniqueConstraint(
                Lower('email'),
                condition=~models.Q(email=''),
                name='uniq_usuarios_email_lower',
            ),
        ]

    def __str__(self):
        return self.username

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_recepcionista(self):
        return self.role == 'recepcionista'


class PasswordResetToken(models.Model):
    """Código y token de recuperación con estado persistido en base de datos.

    Reemplaza el uso de ``LocMemCache`` (P0-9), que fallaba con más de un
    worker y se perdía en cada deploy. El código y el token se guardan
    hasheados; ambos son de un solo uso y tienen expiración e intentos
    limitados.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='password_reset_tokens',
    )
    email = models.EmailField()
    code_hash = models.CharField(max_length=128)
    token_hash = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = 'password_reset_tokens'
        verbose_name = 'Token de recuperación de contraseña'
        verbose_name_plural = 'Tokens de recuperación de contraseña'
        indexes = [
            models.Index(fields=['email', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]

    def __str__(self):
        return f'Reset {self.email} ({self.created_at:%Y-%m-%d %H:%M})'

    def set_code(self, raw_code: str) -> None:
        self.code_hash = make_password(raw_code)

    def check_code(self, raw_code: str) -> bool:
        try:
            return check_password(raw_code, self.code_hash)
        except (ValueError, TypeError):
            return False

    def set_token(self, raw_token: str) -> None:
        self.token_hash = make_password(raw_token)

    def check_token(self, raw_token: str) -> bool:
        if not self.token_hash:
            return False
        try:
            return check_password(raw_token, self.token_hash)
        except (ValueError, TypeError):
            return False

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self) -> bool:
        return (
            self.used_at is None
            and not self.is_expired
            and self.attempts < settings.PASSWORD_RESET_MAX_ATTEMPTS
        )

    def register_failed_attempt(self) -> None:
        self.attempts += 1
        self.save(update_fields=['attempts'])
