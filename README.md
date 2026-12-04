# Sabor Andino S.R.L. · Sistema de Registro de Acopio y Liquidación de Productores

Aplicación web desarrollada para **Práctica Profesional II** (Instituto Superior del Milagro N° 8207, Comisión 2.20, Grupo N° 7)
sobre la organización simulada **Sabor Andino S.R.L.**

El sistema cubre dos procesos de la organización:

- **P02 · Recepción y pesaje de materia prima** en el centro de acopio de Cachi.
- **P04 · Anticipos y liquidación a productores** en la oficina de Salta Capital.

Quedan fuera del alcance los demás procesos de la organización (P01, P03 y P05 a P15): pedidos, stock, depósito,
entregas, facturación y logística. El sistema no hace pagos ni reemplaza el software de facturación fiscal.

---

## Funcionalidades

- **Recepción y pesaje:** registro de cada entrega con productor, materia prima, campaña, fecha, procedencia, kilos brutos,
  tara y humedad. Los kilos netos se calculan automáticamente y se rechaza un bruto igual o menor que la tara.
- **Comprobante de acopio:** número correlativo `REC-2026-XXX`, humedad entre 0 y 100 % y vista imprimible.
- **Precios de referencia:** precio por kilo por campaña y materia prima. Solo el Socio Gerente lo fija; cada cambio crea
  un registro nuevo y el anterior queda en el histórico. Cada comprobante guarda el precio vigente al momento del pesaje.
- **Anticipos en efectivo:** registro con productor, fecha, importe positivo, usuario que lo carga y autorizante.
- **Liquidaciones:** importe bruto (kilos netos × precio de referencia), vencimiento a 30 días corridos y descuento de
  anticipos por orden FIFO: cada anticipo se imputa al comprobante pendiente más antiguo y el excedente pasa al siguiente.
  Ningún anticipo se descuenta dos veces.
- **Carga sin conexión:** si se corta la red en Cachi, la recepción se guarda en el navegador con un identificador único
  (UUID) y la fecha y hora de pesaje del dispositivo. Al volver la conexión se sincroniza sin duplicados; las posibles
  cargas dobles quedan marcadas para revisión.
- **Rectificaciones:** corrección de un comprobante con motivo obligatorio, sin borrar el registro original.
- **Consultas y reportes:** filtros por productor, campaña, materia prima y rango de fechas, con exportación a CSV.
- **Historial de actividades:** registro de recepciones, rectificaciones, cambios de precio, anticipos y liquidaciones.
- **Cuentas de usuario:** ingreso con usuario y contraseña, bloqueo tras cinco intentos fallidos y alta de cuentas sujeta
  a aprobación.

## Perfiles

| Perfil | Acciones habilitadas según el perfil |
| :--- | :--- |
| Socio Gerente | Fija los precios de referencia, rectifica comprobantes (también los ya liquidados), anula recepciones no liquidadas, registra/edita/anula anticipos, emite liquidaciones, gestiona campañas y materias primas, revisa cargas dobles, aprueba cuentas asignando perfiles y consulta el historial. |
| Responsable de Compras y Acopio | Registra, edita y anula anticipos, rectifica comprobantes no liquidados, anula recepciones no liquidadas, gestiona campañas y materias primas, revisa posibles cargas dobles y aprueba las cuentas de acopiador. |
| Acopiador | Registra recepciones de acopio (en línea y sin conexión), revisa posibles cargas dobles y anula recepciones repetidas no liquidadas. |
| Administración | Emite liquidaciones a productores y consulta el historial de actividades. |

Las consultas de recepciones, padrón de productores, precios de referencia, reportes y exportación CSV están disponibles para todo usuario habilitado; las pantallas operativas restringen las acciones según el perfil indicado.

---

## Tecnologías

- Python 3.12 y Django 5.2 (modelos, vistas, formularios, plantillas, autenticación y pruebas).
- SQLite para desarrollo local y PostgreSQL para el despliegue con Docker.
- django-axes para el bloqueo de ingreso tras cinco intentos fallidos.
- HTML, CSS y JavaScript sin librerías externas.
- Docker y Docker Compose; Gunicorn, WhiteNoise y Caddy en el despliegue.

## Estructura del proyecto

```text
saborandino/
├── acopio/        Recepción y pesaje, precios, anticipos, liquidaciones, reportes e historial (P02 y P04)
├── cuentas/       Usuarios, perfiles, ingreso, aprobación de cuentas y recuperación de contraseña
├── inicio/        Panel principal y comando crear_datos_iniciales con los datos de demostración
├── catalogo/      Módulo de catálogo de productos (fuera del alcance de P02 y P04)
├── config/        Configuración de Django (settings, urls, wsgi)
├── templates/     Plantillas HTML de cada módulo
├── static/        Estilos, imágenes y JavaScript
├── scripts/       configurar.py genera el archivo .env con claves propias
├── docs/          Guías de instalación y despliegue del sistema
├── infra/         Configuración del servidor web (Caddy)
├── compose.yaml   Sistema completo con PostgreSQL en contenedores
└── manage.py
```

---

## Instalación local

1. Clonar el repositorio y crear un entorno virtual con Python 3.12:
   ```bash
   git clone https://github.com/CarlosAgustinLiendro/saborandino.git
   cd saborandino
   python -m venv .venv
   source .venv/bin/activate        # En Windows: .\.venv\Scripts\activate
   ```
2. Instalar las dependencias:
   ```bash
   pip install -r requirements.txt
   ```
3. Crear el archivo de configuración `.env` con claves propias:
   ```bash
   python scripts/configurar.py
   ```
   Para trabajar sin Docker, agregar en `.env` la línea `USE_SQLITE=True` (la variable `SITE_NAME=Sabor Andino S.R.L.` ya viene configurada por defecto).
4. Crear la base de datos y cargar los datos de demostración:
   ```bash
   python manage.py migrate
   python manage.py crear_datos_iniciales
   ```
5. Iniciar el servidor y abrir [http://localhost:8000](http://localhost:8000):
   ```bash
   python manage.py runserver
   ```

### Alternativa con Docker y PostgreSQL

Después de crear el `.env` (paso 3, sin `USE_SQLITE`):

```bash
docker compose up --build -d
```

## Usuarios de demostración

`crear_datos_iniciales` crea estas cuentas, todas con la contraseña `SaborAndino2026!`:

| Perfil | Usuario | Correo electrónico |
| :--- | :--- | :--- |
| Socio Gerente (superusuario) | `carlos` | `carlos@saborandino.com` |
| Socio Gerente | `rzerpa` | `rzerpa@saborandino.com` |
| Responsable de Compras y Acopio | `compras` | `compras@saborandino.com` |
| Acopiador | `operador` | `operador@saborandino.com` |
| Acopiador (segundo puesto de Cachi) | `acopiador2` | `acopiador2@saborandino.com` |
| Administración | `administracion` | `administracion@saborandino.com` |

También carga campañas, materias primas, precios con su histórico, recepciones (dos sincronizadas desde Cachi y una
rectificada), anticipos, liquidaciones con imputación FIFO y el historial de actividades, además de dos solicitudes de
alta pendientes (`julio.cruz` y `silvia.mamani`), una rechazada y una cuenta dada de baja. Se puede ejecutar varias veces
sin duplicar datos.

## Pruebas automatizadas

Antes de ejecutar la suite de pruebas, compilar los archivos estáticos:

```bash
python manage.py collectstatic --noinput
python manage.py test
```

## Limitaciones conocidas

- La carga sin conexión requiere abrir el formulario de recepción con conexión antes del corte. Las recepciones quedan
  guardadas en ese navegador hasta sincronizarse: no deben borrarse los datos del navegador mientras haya pendientes.
- La numeración de comprobantes, anticipos y liquidaciones corresponde a la campaña 2026 (`REC-2026`, `ANT-2026`, `LIQ-2026`).
- El autorizante de un anticipo se registra como texto; el usuario que lo carga queda registrado por el sistema.
- La recuperación de contraseña no envía correos (el mensaje se escribe en la consola del servidor). En desarrollo
  (`DJANGO_DEBUG=True`) el enlace se muestra en pantalla para poder probar el flujo.

---

## Integrantes

| Integrante | Rol Scrum | Rol en el equipo |
| :--- | :--- | :--- |
| Condori, Marcelo Alejandro | Development Team | Pruebas funcionales |
| Huichulef Yévenes, Bruno Nilo Emmanuel | Development Team | Backend / API |
| Liendro, Carlos Francisco | Development Team | Datos / persistencia |
| Liendro, Carlos Agustin | Development Team | Documentación y trazabilidad |
| Orellana, Maia Candela | Development Team | UX y accesibilidad |
| Pacheco, Dario Exequiel | Scrum Master | Coordinación del equipo |
| Ruiz Vilca, Andres | Development Team | Frontend |

Product Owner: Roberto Zerpa, socio gerente de Sabor Andino S.R.L. (rol asumido por el docente, Lic. Adrián Aguirre).
