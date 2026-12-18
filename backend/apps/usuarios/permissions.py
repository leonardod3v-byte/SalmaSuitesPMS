"""Permisos DRF basados en roles (admin / recepcionista)."""

from rest_framework import permissions


class IsAdminRole(permissions.BasePermission):
    """
    Permite acceso solo a usuarios con role='admin'.
    """

    message = 'Solo el administrador puede realizar esta acción.'

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Lectura para cualquier autenticado; escritura solo para admin.
    """

    message = 'Solo el administrador puede modificar este recurso.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class IsRecepcionistaOrAdmin(permissions.BasePermission):
    """
    Permite acceso a recepcionista y admin (todos los autenticados actuales).
    Útil para documentar intención; hoy equivale a IsAuthenticated.
    """

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in ('admin', 'recepcionista')
        )


class CanManageCaja(permissions.BasePermission):
    """
    Solo admin puede cerrar/reabrir caja.
    """

    message = 'Solo el administrador puede gestionar el cierre de caja.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageUsuarios(permissions.BasePermission):
    """
    Solo admin puede gestionar usuarios.
    """

    message = 'Solo el administrador puede gestionar usuarios.'

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageEmpresas(permissions.BasePermission):
    """
    Lectura para todos; escritura solo admin.
    """

    message = 'Solo el administrador puede modificar empresas.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageHabitaciones(permissions.BasePermission):
    """
    Lectura para todos; creación/edición de precios/estados solo admin.
    El cambio de estado operativo (limpieza/mantenimiento) lo puede hacer recepcionista.
    """

    message = 'Solo el administrador puede crear o modificar habitaciones y precios.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        # POST, PUT, PATCH en lista_habitaciones y detalle_habitacion -> admin
        # POST en cambiar_estado -> recepcionista y admin (transiciones operativas)
        if hasattr(view, 'action') and view.action == 'cambiar_estado':
            return bool(
                request.user
                and request.user.is_authenticated
                and request.user.role in ('admin', 'recepcionista')
            )
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageInventario(permissions.BasePermission):
    """
    Solo admin puede gestionar productos y movimientos.
    """

    message = 'Solo el administrador puede gestionar el inventario.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            # movimientos_lista y alertas solo admin
            if getattr(view, 'action', None) in (
                'movimientos_lista', 'productos_bajos_count'
            ):
                return bool(
                    request.user
                    and request.user.is_authenticated
                    and request.user.role == 'admin'
                )
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageReservaciones(permissions.BasePermission):
    """
    Recepcionista y admin pueden crear/gestionar reservas.
    PATCH en detalle_reservacion (acta, motivo_cancelacion, requiere_factura):
    - recepcionista: solo acta y requiere_factura en Confirmada/EnCurso
    - admin: todos los campos
    """

    message = 'Permisos insuficientes para esta acción sobre la reserva.'

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False

        if request.method in permissions.SAFE_METHODS:
            return True

        # Acciones específicas (checkin, checkout, cancelar, noshow, consumos, pagos)
        # -> ambos roles
        if hasattr(view, 'action') and view.action in (
            'checkin', 'checkout', 'cancelar', 'noshow',
            'consumos', 'pagos', 'resumen_cancelacion', 'resumen_checkout', 'saldo'
        ):
            return request.user.role in ('admin', 'recepcionista')

        # PATCH/PUT en detalle_reservacion -> validación granular en has_object_permission
        return request.user.role in ('admin', 'recepcionista')

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True

        if request.user.role == 'admin':
            return True

        # Recepcionista: solo acta y requiere_factura en estados permitidos
        if request.method in ('PATCH', 'PUT'):
            allowed_fields = {'acta', 'requiere_factura'}
            data_fields = set(request.data.keys()) if request.data else set()
            if not data_fields.issubset(allowed_fields):
                return False
            if obj.estado not in ('Confirmada', 'EnCurso'):
                return False
            return True

        return False


class CanViewReportes(permissions.BasePermission):
    """
    Recepcionista ve últimos 7 días en detalle_diario; admin sin límite.
    """

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class CanManageConfiguracion(permissions.BasePermission):
    """
    Solo admin puede gestionar ocupaciones (CRUD completo).
    """

    message = 'Solo el administrador puede gestionar la configuración.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class CanManageBitacora(permissions.BasePermission):
    """
    Lectura para todos; cierre/reapertura de caja solo admin.
    """

    message = 'Solo el administrador puede cerrar o reabrir caja.'

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        # POST en cierres_caja, reabrir_cierre -> admin
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )