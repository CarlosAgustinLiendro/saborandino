"""Imputación de anticipos según la respuesta Q1 del Product Owner.

Cada anticipo se imputa al comprobante pendiente más antiguo del productor; si supera
el saldo de ese comprobante, el excedente pasa al siguiente comprobante pendiente.
El acopiador no elige a qué comprobante se aplica.
"""

from collections import deque
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Anticipo, ComprobanteAcopio, ImputacionAnticipo, Liquidacion, registrar_historial, siguiente_numero


def asignacion_fifo(comprobante):
    """Devuelve [(anticipo, importe)] que le corresponden al comprobante por orden FIFO.

    Recorre los comprobantes pendientes de liquidar del productor, del más antiguo al más
    nuevo, y les asigna los saldos de anticipos en el orden en que se entregaron. Así un
    comprobante más nuevo no toma un anticipo que le corresponde a uno más antiguo, aunque
    se liquide primero.

    Los comprobantes marcados como posible carga doble no participan hasta que el acopiador
    los revisa: si uno resultara duplicado, no debe retener anticipos de los comprobantes válidos.
    """
    pendientes = ComprobanteAcopio.objects.filter(
        productor=comprobante.productor,
        liquidacion__isnull=True,
        pendiente_revision=False,
        anulado=False,
    ).order_by("fecha", "id")
    cola = deque()
    for anticipo in Anticipo.objects.filter(
        productor=comprobante.productor, imputado=False, anulado=False
    ).order_by("fecha", "id"):
        saldo = anticipo.saldo_pendiente
        if saldo > 0:
            cola.append([anticipo, saldo])

    for comp in pendientes:
        capacidad = comp.importe_bruto
        asignado = []
        while capacidad > 0 and cola:
            item = cola[0]
            importe = min(capacidad, item[1])
            asignado.append((item[0], importe))
            capacidad -= importe
            item[1] -= importe
            if item[1] == 0:
                cola.popleft()
        if comp.pk == comprobante.pk:
            return asignado
    return []


def _actualizar_estado(anticipos):
    for anticipo in anticipos:
        imputado = anticipo.saldo_pendiente == 0
        if anticipo.imputado != imputado:
            anticipo.imputado = imputado
            anticipo.save(update_fields=["imputado"])


def registrar_imputaciones(liquidacion, asignado):
    for anticipo, importe in asignado:
        ImputacionAnticipo.objects.create(liquidacion=liquidacion, anticipo=anticipo, importe=importe)
    _actualizar_estado({a for a, _ in asignado})


def reajustar_liquidacion(liquidacion):
    """Recalcula una liquidación tras rectificar el comprobante.

    Si el nuevo importe bruto es menor que lo imputado, se libera el excedente (empezando por
    la última imputación) y vuelve al saldo del anticipo para el siguiente comprobante pendiente.
    Si el bruto sube, la liquidación ya emitida no toma más anticipos: el saldo a pagar aumenta.
    """
    bruto = liquidacion.comprobante.importe_bruto
    imputaciones = list(liquidacion.imputaciones.select_related("anticipo").order_by("-id"))
    excedente = sum((i.importe for i in imputaciones), 0) - bruto
    liberados = set()
    for imp in imputaciones:
        if excedente <= 0:
            break
        quita = min(imp.importe, excedente)
        excedente -= quita
        liberados.add(imp.anticipo)
        if quita == imp.importe:
            imp.delete()
        else:
            imp.importe -= quita
            imp.save(update_fields=["importe"])
    _actualizar_estado(liberados)

    total = sum((i.importe for i in liquidacion.imputaciones.all()), 0)
    liquidacion.importe_bruto = bruto
    liquidacion.total_anticipos = total
    liquidacion.saldo_neto = bruto - total
    liquidacion.save(update_fields=["importe_bruto", "total_anticipos", "saldo_neto"])


def emitir_liquidacion(comprobante, usuario, fecha_liquidacion=None):
    """Emite la liquidación de un comprobante.

    Bruto = kilos netos × precio de referencia; descuenta los anticipos que le corresponden por
    orden FIFO y vence a los 30 días corridos de la recepción. La usan la vista y la carga de datos
    de demostración, así ambas siguen las mismas reglas.
    """
    with transaction.atomic():
        importe_bruto = comprobante.importe_bruto
        asignado = asignacion_fifo(comprobante)
        total_anticipos = sum((importe for _, importe in asignado), Decimal("0.00"))
        liquidacion = Liquidacion.objects.create(
            numero=siguiente_numero(Liquidacion, "LIQ-2026"),
            comprobante=comprobante,
            fecha_liquidacion=fecha_liquidacion or timezone.now().date(),
            fecha_vencimiento=comprobante.fecha + timedelta(days=30),
            importe_bruto=importe_bruto,
            total_anticipos=total_anticipos,
            saldo_neto=importe_bruto - total_anticipos,
            usuario_responsable=usuario,
            estado="Liquidado",
        )
        registrar_imputaciones(liquidacion, asignado)
        registrar_historial(
            usuario,
            "LIQUIDACION_EMITIR",
            "Liquidaciones",
            f"Liquidación {liquidacion.numero} emitida para {comprobante.productor.nombre_completo}. "
            f"Bruto: ${liquidacion.importe_bruto}, Anticipos: ${liquidacion.total_anticipos}, "
            f"Neto: ${liquidacion.saldo_neto}, Vence: {liquidacion.fecha_vencimiento.strftime('%d/%m/%Y')}",
            liquidacion.numero,
        )
    return liquidacion
