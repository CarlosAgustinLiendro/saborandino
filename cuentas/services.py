"""La decisión de acceso se registra junto con quien la tomó."""

from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from .models import Usuario


def puede_resolver_solicitudes(usuario):
    return usuario.es_socio_gerente or usuario.es_responsable_compras


@transaction.atomic
def resolver_solicitud(*, usuario_id, aprobar, administrador, rol=None):
    if not administrador.is_active or not puede_resolver_solicitudes(administrador):
        raise PermissionError("Solo el administrador puede resolver solicitudes.")
    usuario = Usuario.objects.select_for_update().get(pk=usuario_id)
    if usuario.estado != Usuario.Estado.PENDIENTE:
        return False
    usuario.estado = Usuario.Estado.APROBADO if aprobar else Usuario.Estado.RECHAZADO
    usuario.is_active = aprobar
    if aprobar:
        roles_validos = {codigo for codigo, _ in Usuario.ROL_CHOICES}
        if administrador.es_socio_gerente and rol in roles_validos:
            usuario.rol = rol
        elif not administrador.es_socio_gerente:
            # El Responsable de Compras y Acopio da de alta las cuentas de acopiador de Cachi (Q5)
            usuario.rol = "acopiador"
    usuario.save(update_fields=["estado", "is_active", "rol"])
    LogEntry.objects.log_actions(
        user_id=administrador.pk,
        queryset=Usuario.objects.filter(pk=usuario.pk),
        action_flag=CHANGE,
        change_message=(
            f"Solicitud aprobada (perfil: {usuario.rol_display})"
            if aprobar
            else "Solicitud rechazada"
        ),
    )
    return True
