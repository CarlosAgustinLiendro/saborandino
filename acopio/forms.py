from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from .models import ComprobanteAcopio, Anticipo, PrecioReferencia, Productor, Campania, TipoMateriaPrima


class ComprobanteAcopioForm(forms.ModelForm):
    # Los completa el navegador al guardar una recepción sin conexión en Cachi
    uuid_local = forms.UUIDField(required=False, widget=forms.HiddenInput)
    fecha_hora_pesaje = forms.DateTimeField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = ComprobanteAcopio
        fields = [
            "productor",
            "tipo_producto",
            "campania",
            "fecha",
            "procedencia",
            "kilos_brutos",
            "tara",
            "porcentaje_humedad",
            "observaciones",
        ]
        widgets = {
            "productor": forms.Select(attrs={"class": "input-redondeado"}),
            "tipo_producto": forms.Select(attrs={"class": "input-redondeado"}),
            "campania": forms.Select(attrs={"class": "input-redondeado"}),
            "fecha": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input-redondeado"}),
            "procedencia": forms.TextInput(attrs={"placeholder": "Ej. Cachi, Finca Las Pailas", "class": "input-redondeado"}),
            "kilos_brutos": forms.NumberInput(attrs={"placeholder": "0.00", "step": "0.01", "class": "input-redondeado", "id": "id_kilos_brutos"}),
            "tara": forms.NumberInput(attrs={"placeholder": "0.00", "step": "0.01", "class": "input-redondeado", "id": "id_tara"}),
            "porcentaje_humedad": forms.NumberInput(attrs={"placeholder": "Ej. 12.5", "step": "0.1", "min": "0", "max": "100", "class": "input-redondeado"}),
            "observaciones": forms.Textarea(attrs={"rows": 2, "placeholder": "Observaciones de la carga, estado de bolsas, etc.", "class": "input-redondeado"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "productor" in self.fields:
            self.fields["productor"].queryset = Productor.objects.filter(activo=True)
            self.fields["productor"].empty_label = "-- Seleccionar productor --"
        if "tipo_producto" in self.fields:
            self.fields["tipo_producto"].empty_label = "-- Seleccionar materia prima --"
        if "campania" in self.fields:
            self.fields["campania"].queryset = Campania.objects.filter(activa=True)
            self.fields["campania"].empty_label = "-- Seleccionar campaña --"
        if "fecha" in self.fields:
            self.fields["fecha"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_fecha(self):
        fecha = self.cleaned_data.get("fecha")
        if fecha and fecha > timezone.localdate():
            raise ValidationError("La fecha de recepción no puede ser futura.")
        return fecha

    def clean(self):
        cleaned_data = super().clean()
        kilos_brutos = cleaned_data.get("kilos_brutos")
        tara = cleaned_data.get("tara")
        humedad = cleaned_data.get("porcentaje_humedad")

        if kilos_brutos is not None and tara is not None:
            if kilos_brutos <= tara:
                raise ValidationError("Los kilos brutos deben ser mayores que la tara del camión/envase.")

        if humedad is not None and (humedad < 0 or humedad > 100):
            raise ValidationError("El porcentaje de humedad debe estar comprendido entre 0% y 100%.")

        return cleaned_data


AUTORIZANTES_ANTICIPO = [
    ("", "-- Seleccionar autorizante --"),
    ("Roberto Zerpa (Socio Gerente)", "Roberto Zerpa (Socio Gerente)"),
    ("Responsable de Compras y Acopio", "Responsable de Compras y Acopio"),
]


class AnticipoForm(forms.ModelForm):
    class Meta:
        model = Anticipo
        fields = ["productor", "fecha", "importe", "autorizado_por", "observaciones"]
        widgets = {
            "productor": forms.Select(attrs={"class": "input-redondeado"}),
            "fecha": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input-redondeado"}),
            "importe": forms.NumberInput(attrs={"placeholder": "Importe en pesos ($)", "step": "0.01", "min": "0.01", "class": "input-redondeado"}),
            "autorizado_por": forms.Select(choices=AUTORIZANTES_ANTICIPO, attrs={"class": "input-redondeado"}),
            "observaciones": forms.Textarea(attrs={"rows": 2, "placeholder": "Motivo del anticipo en efectivo...", "class": "input-redondeado"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "productor" in self.fields:
            if self.instance and self.instance.pk and self.instance.productor_id:
                self.fields["productor"].queryset = Productor.objects.filter(
                    Q(activo=True) | Q(pk=self.instance.productor_id)
                )
            else:
                self.fields["productor"].queryset = Productor.objects.filter(activo=True)
            self.fields["productor"].empty_label = "-- Seleccionar productor --"
        if "fecha" in self.fields:
            self.fields["fecha"].widget.attrs["max"] = timezone.localdate().isoformat()
        if self.instance and self.instance.pk and "autorizado_por" in self.fields:
            actual = self.instance.autorizado_por
            opciones = list(AUTORIZANTES_ANTICIPO)
            if actual and all(valor != actual for valor, _ in opciones):
                opciones.append((actual, actual))
            self.fields["autorizado_por"].widget.choices = opciones

    def clean_productor(self):
        productor = self.cleaned_data.get("productor")
        if productor and not productor.activo:
            if not (self.instance and self.instance.pk and productor.pk == self.instance.productor_id):
                raise ValidationError("No se puede seleccionar un productor dado de baja.")
        return productor

    def clean_fecha(self):
        fecha = self.cleaned_data.get("fecha")
        if fecha and fecha > timezone.localdate():
            raise ValidationError("La fecha del anticipo no puede ser futura.")
        return fecha

    def clean_importe(self):
        importe = self.cleaned_data.get("importe")
        if importe is None or importe <= 0:
            raise ValidationError("El importe del anticipo debe ser un valor positivo mayor a cero.")
        return importe


class PrecioReferenciaForm(forms.ModelForm):
    class Meta:
        model = PrecioReferencia
        fields = ["tipo_producto", "campania", "precio_por_kg"]
        widgets = {
            "tipo_producto": forms.Select(attrs={"class": "input-redondeado"}),
            "campania": forms.Select(attrs={"class": "input-redondeado"}),
            "precio_por_kg": forms.NumberInput(attrs={"placeholder": "Precio por kg ($)", "step": "0.01", "min": "0.01", "class": "input-redondeado"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "tipo_producto" in self.fields:
            self.fields["tipo_producto"].empty_label = "-- Seleccionar materia prima --"
        if "campania" in self.fields:
            self.fields["campania"].queryset = Campania.objects.filter(activa=True)
            self.fields["campania"].empty_label = "-- Seleccionar campaña --"


class ProductorForm(forms.ModelForm):
    class Meta:
        model = Productor
        fields = ["nombre_completo", "cuit", "localidad", "telefono", "activo"]
        widgets = {
            "nombre_completo": forms.TextInput(attrs={"placeholder": "Nombre completo o Razón Social", "class": "input-redondeado"}),
            "cuit": forms.TextInput(attrs={"placeholder": "XX-XXXXXXXX-X", "class": "input-redondeado"}),
            "localidad": forms.TextInput(attrs={"placeholder": "Ej. Cachi, Molinos, Seclantás", "class": "input-redondeado"}),
            "telefono": forms.TextInput(attrs={"placeholder": "Teléfono de contacto", "class": "input-redondeado"}),
            "activo": forms.CheckboxInput(attrs={"class": "check-verde"}),
        }

    def clean_cuit(self):
        cuit = (self.cleaned_data.get("cuit") or "").strip()
        if not cuit:
            return ""
        digitos = "".join(ch for ch in cuit if ch.isdigit())
        qs = Productor.objects.exclude(pk=self.instance.pk).exclude(cuit="")
        for existente in qs:
            ex_digitos = "".join(ch for ch in existente.cuit if ch.isdigit())
            if existente.cuit.strip().lower() == cuit.lower() or (digitos and ex_digitos == digitos):
                raise ValidationError("Ya existe un productor registrado con ese CUIT.")
        return cuit


class CampaniaForm(forms.ModelForm):
    class Meta:
        model = Campania
        fields = ["nombre", "fecha_inicio", "fecha_fin", "activa"]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej. Campaña Pimiento y Especias 2027", "class": "input-redondeado"}),
            "fecha_inicio": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input-redondeado"}),
            "fecha_fin": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input-redondeado"}),
            "activa": forms.CheckboxInput(attrs={"class": "check-verde"}),
        }

    def clean_nombre(self):
        nombre = (self.cleaned_data.get("nombre") or "").strip()
        if not nombre:
            raise ValidationError("Ingresá un nombre para la campaña.")
        if Campania.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Ya existe una campaña con ese nombre.")
        return nombre

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get("fecha_inicio")
        fin = cleaned_data.get("fecha_fin")
        if inicio and fin and fin < inicio:
            raise ValidationError("La fecha de fin no puede ser anterior a la fecha de inicio.")
        return cleaned_data


class TipoMateriaPrimaForm(forms.ModelForm):
    class Meta:
        model = TipoMateriaPrima
        fields = ["nombre"]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej. Pimiento para pimentón", "class": "input-redondeado"}),
        }

    def clean_nombre(self):
        nombre = (self.cleaned_data.get("nombre") or "").strip()
        if not nombre:
            raise ValidationError("Ingresá el nombre de la materia prima.")
        if TipoMateriaPrima.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Ya existe una materia prima con ese nombre.")
        return nombre


class AnulacionForm(forms.Form):
    motivo_anulacion = forms.CharField(
        label="Motivo de anulación",
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Detallá el motivo de la anulación (ej. 'Carga repetida del mismo pesaje')...",
            "class": "input-redondeado",
            "required": True,
        }),
    )

    def clean_motivo_anulacion(self):
        motivo = (self.cleaned_data.get("motivo_anulacion") or "").strip()
        if not motivo:
            raise ValidationError("Debés ingresar obligatoriamente el motivo de la anulación.")
        return motivo


class RectificacionForm(forms.ModelForm):
    motivo_rectificacion = forms.CharField(
        label="Motivo de la rectificación y autorización",
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Detallar el motivo de la corrección y quién autorizó (ej. 'Pesaje corregido por tara de cajones errónea - Aut. Roberto Zerpa')...",
            "class": "input-redondeado",
            "required": True,
        }),
    )

    class Meta:
        model = ComprobanteAcopio
        fields = ["kilos_brutos", "tara", "porcentaje_humedad", "observaciones", "motivo_rectificacion"]
        widgets = {
            "kilos_brutos": forms.NumberInput(attrs={"step": "0.01", "class": "input-redondeado", "id": "id_kilos_brutos"}),
            "tara": forms.NumberInput(attrs={"step": "0.01", "class": "input-redondeado", "id": "id_tara"}),
            "porcentaje_humedad": forms.NumberInput(attrs={"step": "0.1", "min": "0", "max": "100", "class": "input-redondeado"}),
            "observaciones": forms.Textarea(attrs={"rows": 2, "class": "input-redondeado"}),
        }

    def clean(self):
        cleaned_data = super().clean()
        kilos_brutos = cleaned_data.get("kilos_brutos")
        tara = cleaned_data.get("tara")
        humedad = cleaned_data.get("porcentaje_humedad")
        motivo = cleaned_data.get("motivo_rectificacion")

        if kilos_brutos is not None and tara is not None:
            if kilos_brutos <= tara:
                raise ValidationError("Los kilos brutos deben ser mayores que la tara.")

        if humedad is not None and (humedad < 0 or humedad > 100):
            raise ValidationError("El porcentaje de humedad debe estar entre 0% y 100%.")

        if not motivo or not motivo.strip():
            raise ValidationError("Debe ingresar obligatoriamente un motivo para la rectificación.")

        return cleaned_data

