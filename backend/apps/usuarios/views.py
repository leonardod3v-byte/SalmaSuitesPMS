import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import get_random_string
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.bitacora.models import ActividadLog
from apps.bitacora.serializers import ActividadLogSerializer

from . import services
from .models import PasswordResetToken
from .serializers import (
    CambioPasswordSerializer,
    LoginSerializer,
    UserCreateUpdateSerializer,
    UserSerializer,
)

User = get_user_model()
logger = logging.getLogger(__name__)

RESET_GENERIC_MESSAGE = (
    'Si el correo está registrado, recibirás un código de verificación.'
)


# Helpers de cookies -------------------------------------------------------

def _auth_cookie_kwargs() -> dict:
    return {
        'max_age': settings.AUTH_TOKEN_COOKIE_MAX_AGE,
        'httponly': True,
        'secure': settings.AUTH_COOKIE_SECURE,
        'samesite': settings.AUTH_COOKIE_SAMESITE,
        'path': '/',
    }


def _set_auth_cookie(response, token: Token) -> None:
    response.set_cookie(
        settings.AUTH_TOKEN_COOKIE_NAME,
        token.key,
        **_auth_cookie_kwargs(),
    )


def _clear_auth_cookie(response) -> None:
    response.delete_cookie(
        settings.AUTH_TOKEN_COOKIE_NAME,
        path='/',
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def _set_csrf_cookie(request, response) -> None:
    """Expone el token CSRF (no HttpOnly) para el patrón double-submit."""
    response.set_cookie(
        settings.CSRF_COOKIE_NAME,
        get_token(request),
        max_age=settings.AUTH_TOKEN_COOKIE_MAX_AGE,
        secure=settings.CSRF_COOKIE_SECURE,
        samesite=settings.CSRF_COOKIE_SAMESITE,
        httponly=False,
        path='/',
    )


def _clear_csrf_cookie(response) -> None:
    response.delete_cookie(
        settings.CSRF_COOKIE_NAME,
        path='/',
        samesite=settings.CSRF_COOKIE_SAMESITE,
    )


def _issue_token_for(user) -> Token:
    """Invalida tokens previos y emite uno nuevo (rotación de sesión)."""
    Token.objects.filter(user=user).delete()
    return Token.objects.create(user=user)


# Autenticación ------------------------------------------------------------

@api_view(['POST'])
@permission_classes([AllowAny])
def login_view(request):
    serializer = LoginSerializer(data=request.data, context={'request': request})
    if not serializer.is_valid():
        logger.warning('Intento de login fallido: %s', serializer.errors)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    user = serializer.validated_data
    update_last_login(None, user)

    token, _ = Token.objects.get_or_create(user=user)

    response = Response(
        {'user': UserSerializer(user).data, 'token': token.key},
        status=status.HTTP_200_OK,
    )
    _set_auth_cookie(response, token)
    _set_csrf_cookie(request, response)
    return response


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_view(request):
    # Cierra todas las sesiones del usuario; la cookie se elimina abajo.
    Token.objects.filter(user=request.user).delete()

    response = Response(
        {'message': 'Sesión cerrada correctamente.'},
        status=status.HTTP_200_OK,
    )
    _clear_auth_cookie(response)
    _clear_csrf_cookie(response)
    return response


# Perfil -------------------------------------------------------------------

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def profile_view(request):
    serializer = UserSerializer(request.user)
    data = serializer.data
    # Incluir el token actual para que el frontend pueda usarlo en el header
    # Authorization y evitar validación CSRF en peticiones cross-site.
    if hasattr(request, 'auth') and request.auth:
        data['token'] = request.auth.key
    return Response(data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def cambiar_password_view(request):
    user = request.user
    serializer = CambioPasswordSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    old_password = serializer.validated_data['old_password']
    new_password = serializer.validated_data['new_password']

    if not user.check_password(old_password):
        return Response(
            {'error': 'La contraseña actual es incorrecta.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user.set_password(new_password)
    user.save(update_fields=['password'])

    # P1-18: invalida cualquier token/sesión previa y emite uno nuevo para
    # que el usuario actual no pierda la sesión.
    token = _issue_token_for(user)

    response = Response({'message': 'Contraseña actualizada correctamente.'})
    _set_auth_cookie(response, token)
    _set_csrf_cookie(request, response)
    return response


# Recuperación de contraseña ----------------------------------------------

def _normalize_email(value) -> str:
    if not isinstance(value, str):
        return ''
    return value.strip().lower()


def _generic_reset_response():
    return Response(
        {'message': RESET_GENERIC_MESSAGE},
        status=status.HTTP_200_OK,
    )


def _send_reset_email(email: str, code: str) -> None:
    send_mail(
        subject='Código de recuperación - Salma Suite VIP',
        message=(
            f'Tu código de verificación es: {code}\n\n'
            f'Este código expira en {settings.PASSWORD_RESET_CODE_TTL_MINUTES} minutos.\n\n'
            'Si no solicitaste este cambio, ignora este mensaje.'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def request_password_reset(request):
    email = _normalize_email(request.data.get('email'))
    if not email:
        return Response(
            {'error': 'El correo electrónico es obligatorio.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    now = timezone.now()
    window_start = now - timedelta(
        minutes=settings.PASSWORD_RESET_REQUEST_WINDOW_MINUTES
    )

    try:
        recent_requests = PasswordResetToken.objects.filter(
            email__iexact=email,
            created_at__gte=window_start,
        ).count()
        if recent_requests >= settings.PASSWORD_RESET_MAX_REQUESTS_PER_WINDOW:
            logger.warning(
                'Límite de solicitudes de recuperación alcanzado para %s', email
            )
            return _generic_reset_response()

        # P0-10: email no es único en datos históricos. filter() + first()
        # evita MultipleObjectsReturned (500) y se atienden todos los usuarios
        # activos encontrados, con un código distinto por cuenta.
        users = list(
            User.objects.filter(email__iexact=email, is_active=True)
            .order_by('id')[: settings.PASSWORD_RESET_MAX_TOKENS_PER_REQUEST]
        )
    except Exception:
        logger.exception('Error consultando usuarios para reset de %s', email)
        return _generic_reset_response()

    if not users:
        return _generic_reset_response()

    # Los códigos anteriores dejan de ser válidos al pedir uno nuevo.
    PasswordResetToken.objects.filter(
        user__in=users,
        used_at__isnull=True,
    ).update(used_at=now)

    for user in users:
        code = get_random_string(6, allowed_chars='0123456789')
        reset_token = PasswordResetToken(
            user=user,
            email=email,
            expires_at=now + timedelta(
                minutes=settings.PASSWORD_RESET_CODE_TTL_MINUTES
            ),
        )
        reset_token.set_code(code)
        reset_token.save()

        try:
            _send_reset_email(email, code)
            logger.info('Correo de recuperación enviado a %s', email)
        except Exception:
            # No se revela el fallo de correo al cliente (evita enumeración).
            logger.exception('Error enviando correo de recuperación a %s', email)

    return _generic_reset_response()


@api_view(['POST'])
@permission_classes([AllowAny])
def verify_reset_code(request):
    email = _normalize_email(request.data.get('email'))
    code = str(request.data.get('code') or '').strip()
    if not email or not code:
        return Response(
            {'error': 'Datos incompletos.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    now = timezone.now()
    candidates = PasswordResetToken.objects.filter(
        email__iexact=email,
        used_at__isnull=True,
        expires_at__gt=now,
        attempts__lt=settings.PASSWORD_RESET_MAX_ATTEMPTS,
    ).order_by('-created_at')

    matched = next((item for item in candidates if item.check_code(code)), None)
    if matched is None:
        latest = PasswordResetToken.objects.filter(
            email__iexact=email,
            used_at__isnull=True,
        ).order_by('-created_at').first()
        if latest:
            latest.register_failed_attempt()
        return Response(
            {'error': 'Código inválido o expirado.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw_token = secrets.token_urlsafe(32)
    matched.set_token(raw_token)
    matched.verified_at = now
    matched.expires_at = now + timedelta(
        minutes=settings.PASSWORD_RESET_TOKEN_TTL_MINUTES
    )
    matched.attempts = 0
    matched.save(
        update_fields=['token_hash', 'verified_at', 'expires_at', 'attempts']
    )

    return Response(
        {'message': 'Código verificado con éxito.', 'token': raw_token},
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def reset_password(request):
    email = _normalize_email(request.data.get('email'))
    new_password = request.data.get('new_password') or ''
    raw_token = request.data.get('token') or ''

    if not email or not new_password or not raw_token:
        return Response(
            {'error': 'Datos incompletos.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(new_password) < 8:
        return Response(
            {'error': 'La contraseña debe tener al menos 8 caracteres.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    now = timezone.now()
    candidates = PasswordResetToken.objects.filter(
        email__iexact=email,
        used_at__isnull=True,
        verified_at__isnull=False,
        expires_at__gt=now,
    ).select_related('user').order_by('-created_at')

    matched = next(
        (item for item in candidates if item.check_token(raw_token)),
        None,
    )
    if matched is None:
        return Response(
            {'error': 'La sesión de recuperación es inválida o expiró.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    with transaction.atomic():
        locked = PasswordResetToken.objects.select_for_update().get(pk=matched.pk)
        if (
            locked.used_at is not None
            or locked.expires_at <= timezone.now()
            or not locked.check_token(raw_token)
        ):
            return Response(
                {'error': 'La sesión de recuperación es inválida o expiró.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = locked.user
        user.set_password(new_password)
        user.save(update_fields=['password'])
        Token.objects.filter(user=user).delete()

        locked.used_at = timezone.now()
        locked.save(update_fields=['used_at'])
        PasswordResetToken.objects.filter(
            user=user,
            used_at__isnull=True,
        ).exclude(pk=locked.pk).update(used_at=timezone.now())

    return Response(
        {'message': 'Contraseña actualizada correctamente.'},
        status=status.HTTP_200_OK,
    )


# Gestión de usuarios ------------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def gestion_usuarios(request):
    if request.user.role != 'admin':
        return Response({'error': 'Acceso denegado.'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        usuarios = services.listar_usuarios()
        serializer = UserSerializer(usuarios, many=True)
        return Response(serializer.data)

    data = request.data.copy()
    if 'phone' not in data:
        data['phone'] = ''

    serializer = UserCreateUpdateSerializer(data=data)
    if serializer.is_valid():
        try:
            user = serializer.save()
        except IntegrityError:
            # P0-10: dos altas concurrentes con el mismo email pasan la
            # validación del serializer; el índice único de BD devuelve 400.
            logger.warning(
                'Email duplicado al crear usuario (solicitado por %s)',
                request.user.username,
            )
            return Response(
                {'email': ['Ya existe un usuario con ese correo electrónico.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        logger.info(
            'Usuario %s creado por %s', user.username, request.user.username
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    logger.warning(
        'Errores creando usuario (solicitado por %s): %s',
        request.user.username,
        serializer.errors,
    )
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def gestion_usuario_individual(request, pk):
    if request.user.role != 'admin':
        return Response({'error': 'Acceso denegado.'}, status=status.HTTP_403_FORBIDDEN)

    try:
        user = User.objects.get(pk=pk)
    except User.DoesNotExist:
        return Response({'error': 'Usuario no encontrado.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        serializer = UserSerializer(user)
        return Response(serializer.data)

    elif request.method in ('PUT', 'PATCH'):
        if user == request.user and 'role' in request.data and request.data['role'] != 'admin':
            if User.objects.filter(role='admin', is_active=True).count() <= 1:
                return Response(
                    {'error': 'No puedes quitarte el rol de administrador siendo el único administrador.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        serializer = UserCreateUpdateSerializer(user, data=request.data, partial=True)
        if serializer.is_valid():
            try:
                user = serializer.save()
            except IntegrityError:
                logger.warning(
                    'Email duplicado al actualizar usuario %s (solicitado por %s)',
                    user.username,
                    request.user.username,
                )
                return Response(
                    {'email': ['Ya existe un usuario con ese correo electrónico.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(UserSerializer(user).data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    elif request.method == 'DELETE':
        if user == request.user:
            return Response(
                {'error': 'No puedes eliminar tu propio usuario.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.is_active = False
        user.save(update_fields=['is_active'])
        Token.objects.filter(user=user).delete()
        return Response(
            {'message': f'Usuario {user.username} desactivado correctamente.'},
            status=status.HTTP_200_OK,
        )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def actividad_usuario(request, pk):
    if request.user.role != 'admin':
        return Response({'error': 'Acceso denegado.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        user = User.objects.get(pk=pk)
    except User.DoesNotExist:
        return Response({'error': 'Usuario no encontrado.'}, status=status.HTTP_404_NOT_FOUND)

    # ActividadLogSerializer lee id_usuario.username: se evita una consulta por fila.
    actividades = (
        ActividadLog.objects.filter(id_usuario=user)
        .select_related('id_usuario')
        .order_by('-fecha_hora')[:50]
    )
    serializer = ActividadLogSerializer(actividades, many=True)
    return Response(serializer.data)
