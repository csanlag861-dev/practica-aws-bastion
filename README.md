# Observatorio de actividad sísmica

Cuadro de mando interactivo para explorar terremotos de magnitud 4 o superior
del catálogo USGS. El proyecto combina una aplicación en Streamlit, datos
históricos almacenados en PostgreSQL y una instantánea comprimida para poder
publicar la aplicación sin exponer la base de datos.

## Aplicación publicada

**Ver el cuadro de mando:**
<https://practica-aws-bastion-noubste42occmxyj5hwrcb.streamlit.app/>

La aplicación de Streamlit Community Cloud funciona con una **instantánea
estática** incluida en el repositorio. No abre conexiones a AWS ni se actualiza
automáticamente. En la barra lateral se indica la fecha de extracción y hasta
qué fecha llegan los eventos.

## Qué muestra

Los controles del panel lateral permiten seleccionar el periodo en UTC, la
magnitud mínima, el intervalo de profundidad, filtrar por texto del lugar e
incluir o excluir eventos sin dato (ND). El cuadro de mando presenta:

- Terremotos por día y magnitud máxima.
- Número de eventos fuertes (magnitud 6 o superior) y profundidad mediana.
- Evolución temporal, distribución por magnitud y por profundidad.
- Las diez zonas con más eventos y una tabla con los cinco terremotos de mayor
  magnitud.
- Comparación con el mismo periodo del año anterior cuando hay cobertura para
  ambos periodos.

Las zonas son aproximadas: se obtienen del último fragmento del campo `place`
publicado por USGS; no representan una clasificación geográfica oficial. El
cuadro de mando es descriptivo y no predice terremotos ni evalúa el riesgo.

## Datos: origen, descarga y preparación

La fuente es el [USGS Earthquake Catalog (API FDSN)](https://earthquake.usgs.gov/fdsnws/event/1/).
La descarga histórica se realizó consultando la API para eventos de tipo
terremoto (`eventtype=earthquake`) y magnitud mínima 4. La API limita el tamaño
de cada respuesta, por lo que la descarga se pagina con `limit` y `offset`.
Los eventos se almacenan en PostgreSQL para su consulta analítica.

La aplicación espera que PostgreSQL exponga la vista `v_terremotos` con estas
columnas: `id`, `time_utc`, `mag`, `mag_type`, `place`, `lon`, `lat` y
`depth_km`. El proyecto no modifica las tablas operativas de ingesta: usa esa
vista como interfaz de lectura.

Para publicar en Streamlit Community Cloud, se genera una instantánea desde
esa vista con [`notebooks/exportar_datos.ipynb`](notebooks/exportar_datos.ipynb):

1. El notebook se conecta a PostgreSQL a través del túnel SSH y consulta los
   registros de `v_terremotos`.
2. Escribe `terremotos.csv.gz`, un CSV comprimido, junto con
   `instantanea.json`, que registra la fecha de extracción, el número de filas
   y la cobertura temporal.
3. Comprueba el número de filas releyendo el CSV. Los dos archivos se copian a
   `dashboard/datos/`, que es la ubicación que lee la aplicación en modo
   archivo.

La instantánea actualmente incluida contiene **32.477 registros**, desde el
**1 de enero de 2024** hasta el **31 de diciembre de 2025**. Se extrajo el
**3 de diciembre de 2026**. Estos valores describen el archivo versionado; no
significan que los datos se refresquen solos. Para incorporar datos nuevos hay
que volver a generar la instantánea, copiar ambos archivos a `dashboard/datos/`
y publicar los cambios.

> El notebook versionado exporta datos desde PostgreSQL; no vuelve a descargar
> el histórico desde USGS. La ingesta original desde la API y su carga en la
> base de datos son una etapa previa del proyecto.

## Dos modos de inicialización

La aplicación usa el mismo código y las mismas visualizaciones en ambos modos.
La variable `FUENTE_DATOS` permite elegir explícitamente la fuente. Si no se
define, usa PostgreSQL cuando existe `POSTGRES_HOST` y, en caso contrario, el
archivo.

| Modo | Fuente | Uso previsto | ¿Se actualiza? |
|---|---|---|---|
| `archivo` | `dashboard/datos/terremotos.csv.gz` | Streamlit Community Cloud y ejecución local sin AWS | No; hasta regenerar y publicar el archivo |
| `db` | Vista `v_terremotos` de PostgreSQL | Ejecución local con Docker y túnel SSH a AWS | Sí; consulta la base de datos al cargar los datos |

En modo `db`, la aplicación consulta en PostgreSQL la cobertura temporal y los
eventos correspondientes al periodo y al texto de lugar seleccionados. En
modo `archivo`, lee el CSV comprimido, aplica esos filtros en memoria y
presenta la fecha de extracción para dejar clara la antigüedad de los datos.

## Arquitectura

### Aplicación publicada

```text
Navegador
   │
   ▼
Streamlit Community Cloud
   │
   └── Streamlit: dashboard/app.py
          └── dashboard/datos/terremotos.csv.gz
              (instantánea versionada en Git)
```

La aplicación pública no necesita credenciales de AWS ni acceso a PostgreSQL.
El repositorio aporta la aplicación, sus dependencias y los datos públicos
incluidos en la instantánea.

### Ejecución local conectada a AWS

```text
Streamlit / Jupyter en Docker
   │
   ▼
ssh-tunnel (contenedor)
   │ SSH y reenvío del puerto PostgreSQL
   ▼
Servidor PostgreSQL en AWS
   └── vista v_terremotos
```

Docker Compose inicia un túnel SSH hacia el servidor configurado y conecta
Streamlit y Jupyter a PostgreSQL a través de ese túnel. Streamlit y Jupyter se
publican en `127.0.0.1`; no es necesario abrir sus puertos a Internet. El
archivo `compose.yaml` contiene los servicios `ssh-tunnel`, `streamlit` y
`jupyter`. Los Dockerfiles definen las imágenes de la aplicación y del túnel.

## Tecnologías

- **Python**, **Streamlit** y **Plotly** para la aplicación y las gráficas.
- **Pandas** y **NumPy** para la lectura, filtrado y cálculos descriptivos.
- **PostgreSQL**, **SQLAlchemy** y **psycopg** para la fuente de datos en vivo.
- **Jupyter** para exportar la instantánea.
- **Docker Compose** y **OpenSSH** para ejecutar la aplicación y establecer el
  túnel hacia AWS.
- **Streamlit Community Cloud** para publicar la versión basada en archivo.

## Estructura del proyecto

```text
.
├── dashboard/
│   ├── app.py                    # Aplicación Streamlit y análisis
│   ├── Dockerfile                # Imagen de Streamlit
│   ├── requirements.txt          # Dependencias de la aplicación
│   └── datos/
│       ├── terremotos.csv.gz     # Instantánea publicada
│       └── instantanea.json      # Metadatos de extracción y cobertura
├── docker/
│   ├── jupyter/                  # Imagen y dependencias de Jupyter
│   └── ssh-tunnel/               # Imagen del cliente SSH y known_hosts
├── notebooks/
│   └── exportar_datos.ipynb      # Exporta v_terremotos al CSV comprimido
├── .streamlit/config.toml        # Tema visual
└── compose.yaml                  # Servicios locales y conexión a PostgreSQL
```

## Ejecutar en local

### Modo archivo: sin AWS ni Docker

Requiere Python y los paquetes definidos en `dashboard/requirements.txt`.
Desde la raíz del proyecto:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r dashboard/requirements.txt
FUENTE_DATOS=archivo streamlit run dashboard/app.py
```

Abre <http://localhost:8501>. En Windows, activa el entorno virtual con
`.venv\Scripts\Activate.ps1` en PowerShell y establece
`$env:FUENTE_DATOS = "archivo"` antes de ejecutar Streamlit.

### Modo PostgreSQL: Docker y túnel SSH

Este modo requiere Docker Compose, acceso SSH al servidor que permite alcanzar
PostgreSQL y una vista `v_terremotos` con el esquema indicado anteriormente.
Configura un archivo `.env` local con los valores de tu entorno:

```dotenv
EC2_HOST=<HOST_O_IP_DEL_SERVIDOR_SSH>
SSH_KEY_PATH=<RUTA_ABSOLUTA_A_LA_CLAVE_PRIVADA>
POSTGRES_DB=<NOMBRE_DE_LA_BASE>
POSTGRES_USER=<USUARIO>
POSTGRES_PASSWORD=<CONTRASENA>
```

No uses valores de ejemplo literalmente. La clave debe estar autorizada para
la conexión SSH y tener permisos restringidos; `.env` y las claves privadas no
deben subirse a GitHub.

Inicia un agente SSH y añade la clave configurada:

```bash
eval "$(ssh-agent -s)"
ssh-add <RUTA_ABSOLUTA_A_LA_CLAVE_PRIVADA>
```

Con el agente activo en esa misma sesión, inicia Streamlit y el túnel:

```bash
docker compose up -d --build streamlit
docker compose ps
docker compose logs --tail=100 ssh-tunnel streamlit
```

La aplicación local queda en <http://localhost:8501>. Para detener los
contenedores:

```bash
docker compose down
```

Jupyter puede iniciarse con `docker compose up -d jupyter` y se sirve solo en
<http://localhost:8888>. El notebook de exportación guarda inicialmente sus
archivos en `notebooks/datos_instantanea/`; después hay que copiarlos a
`dashboard/datos/` para actualizar la instantánea que se publica.

## Publicación y actualización

El despliegue actual se realiza desde el repositorio GitHub conectado a
Streamlit Community Cloud, con `dashboard/app.py` como archivo principal. La
aplicación publicada debe utilizar el modo `archivo` y tener disponibles los
dos ficheros de `dashboard/datos/`. No necesita `POSTGRES_*`, una clave SSH ni
la configuración Docker de AWS.

Para actualizar la versión publicada:

1. Ejecuta el notebook de exportación con acceso a la base de datos.
2. Copia `terremotos.csv.gz` e `instantanea.json` a `dashboard/datos/`.
3. Revisa los metadatos y confirma los cambios en Git.
4. Publica los cambios en la rama conectada a Streamlit Community Cloud; el
   servicio reconstruirá la aplicación.

## Seguridad y limitaciones

- No publiques `.env`, contraseñas, claves privadas ni otros secretos. El
  `.gitignore` excluye los archivos locales sensibles más habituales.
- La URL publicada es accesible para quienes la tengan; los datos del catálogo
  USGS son públicos, pero no se deben incluir credenciales en el repositorio.
- El modo archivo es una instantánea: no representa datos en tiempo real.
- Las ubicaciones se agrupan mediante una regla aproximada sobre el texto
  `place`; no se normalizan mediante límites geográficos.
- Los resultados son estadísticas descriptivas del catálogo, no predicciones
  ni recomendaciones de seguridad.

## Referencias

- [USGS Earthquake Catalog — API FDSN](https://earthquake.usgs.gov/fdsnws/event/1/)
- [Documentación de Streamlit](https://docs.streamlit.io/)
- [Documentación de Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud)
- [Documentación de Plotly para Python](https://plotly.com/python/)
