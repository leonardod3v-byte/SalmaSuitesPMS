from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator

class Habitacion(models.Model):
    CATEGORIA_TIPO = [
        ('Uni-Familiar', 'Uni-Familiar'),
        ('Doble Individual', 'Doble Individual'),
        ('Doble Matrimonial', 'Doble Matrimonial'),
        ('Matrimonial', 'Matrimonial'),
        ('Triple Individual', 'Triple Individual'),
        ('Suite', 'Suite'),
        ('Queen', 'Queen'),
    ]
    ESTADO = [
        ('Disponible', 'Disponible'),
        ('Ocupada', 'Ocupada'),
        ('Limpieza', 'Limpieza'),
        ('Mantenimiento', 'Mantenimiento'),
        ('Obra', 'Obra'),
    ]

    numero = models.CharField(max_length=10, unique=True)
    piso = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(20)]
    )
    cantidad_camas = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    capacidad_maxima = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    categoria_tipo = models.CharField(max_length=25, choices=CATEGORIA_TIPO)
    precio_por_noche = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)]
    )
    precio_empresa = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Si se deja vacío, se usará el precio normal"
    )

    estado = models.CharField(max_length=15, choices=ESTADO, default='Disponible')
    notas = models.TextField(blank=True)
    imagen = models.ImageField(upload_to='habitaciones/', null=True, blank=True)

    class Meta:
        db_table = 'habitaciones'
        verbose_name = 'Habitación'
        verbose_name_plural = 'Habitaciones'
        constraints = [
            models.CheckConstraint(
                name='check_habitacion_precios_no_negativos',
                condition=(
                    models.Q(precio_por_noche__gte=0)
                    & models.Q(precio_empresa__gte=0)
                ),
            ),
        ]

    def __str__(self):
        return f"Habitación {self.numero} - {self.categoria_tipo}"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.cantidad_camas and self.capacidad_maxima:
            if self.capacidad_maxima < self.cantidad_camas:
                raise ValidationError({
                    'capacidad_maxima': 'La capacidad máxima no puede ser menor que la cantidad de camas.'
                })

        # Solo se valida el contenido si hay una imagen nueva sin guardar.
        if self.imagen and not getattr(self.imagen, '_committed', True):
            from .validators import validar_imagen_habitacion

            try:
                validar_imagen_habitacion(self.imagen)
            except ValidationError as exc:
                raise ValidationError({'imagen': exc.messages})
