from django.core.cache import cache
from rest_framework.permissions import IsAuthenticated
from rest_framework import viewsets
from rest_framework.response import Response
from apps.usuarios.permissions import CanManageConfiguracion

from apps.cache_utils import KEY_OCUPACIONES, TTL_CATALOGOS

from .models import Ocupacion
from .serializers import OcupacionSerializer


class OcupacionViewSet(viewsets.ModelViewSet):
    queryset = Ocupacion.objects.all().order_by('nombre')
    serializer_class = OcupacionSerializer
    permission_classes = [IsAuthenticated, CanManageConfiguracion]
    pagination_class = None

    def list(self, request, *args, **kwargs):
        # Catálogo de solo lectura frecuente: se sirve desde caché (TTL 300 s).
        # Las señales post_save/post_delete invalidan la clave al modificarlo.
        data = cache.get(KEY_OCUPACIONES)
        if data is None:
            data = self.get_serializer(self.filter_queryset(self.get_queryset()), many=True).data
            cache.set(KEY_OCUPACIONES, data, TTL_CATALOGOS)
        return Response(data)
