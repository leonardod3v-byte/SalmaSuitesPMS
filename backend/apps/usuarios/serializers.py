from django.contrib.auth import authenticate
from rest_framework import serializers

from apps.utils import (
    validar_email,
    validar_nombre,
    validar_telefono,
    validar_username,
)

from .models import User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'role', 'phone', 'nombre_completo', 'is_active', 'last_login']
        read_only_fields = ['id', 'last_login']


class UserCreateUpdateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, min_length=8)
    phone = serializers.CharField(required=False, allow_blank=True)
    nombre_completo = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'role', 'phone', 'nombre_completo', 'password', 'is_active']
        read_only_fields = ['id']

    def validate_username(self, value):
        return validar_username(value)

    def validate_email(self, value):
        value = validar_email(value)
        if not value:
            return value

        qs = User.objects.filter(email__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                'Ya existe un usuario con ese correo electrónico.'
            )
        return value

    def validate_phone(self, value):
        return validar_telefono(value)

    def validate_nombre_completo(self, value):
        return validar_nombre(value, campo="nombre completo")

    def validate(self, data):
        # P1-17: la contraseña es obligatoria al crear; en edición es opcional.
        if self.instance is None and not data.get('password'):
            raise serializers.ValidationError(
                {'password': 'La contraseña es obligatoria para crear un usuario.'}
            )
        return data

    def create(self, validated_data):
        password = validated_data.pop('password', None)
        user = User(**validated_data)
        if password:
            user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if password:
            instance.set_password(password)
        instance.save()

        if password:
            # Al cambiar la contraseña, todas las sesiones previas dejan de ser válidas.
            from rest_framework.authtoken.models import Token

            Token.objects.filter(user=instance).delete()
        return instance


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        # P1-16: autenticar primero evita filtrar por tiempo si el usuario existe.
        user = authenticate(
            request=self.context.get('request'),
            username=data.get('username'),
            password=data.get('password'),
        )
        if user is None:
            raise serializers.ValidationError('Usuario o contraseña incorrectos.')

        # ModelBackend ya rechaza inactivos, pero se mantiene la comprobación
        # explícita después de autenticar (defensa en profundidad).
        if not user.is_active:
            raise serializers.ValidationError('Usuario o contraseña incorrectos.')

        return user


class CambioPasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, data):
        if data['new_password'] != data['confirm_password']:
            raise serializers.ValidationError({'confirm_password': 'Las contraseñas no coinciden.'})
        return data
