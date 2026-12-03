# Observatorio de actividad sísmica

Guía didáctica para desplegar el dashboard de Streamlit en AWS y permitir que
el profesor lo consulte desde su propio ordenador mediante una URL HTTPS. El
despliegue usa Docker Compose y Caddy: solo el proxy HTTPS queda accesible
desde Internet; Streamlit y PostgreSQL permanecen en puertos privados.

## 1. ¿Qué hace el proyecto?

El dashboard presenta terremotos de la fuente USGS almacenados en PostgreSQL.
Permite seleccionar fechas, comparar dos periodos y filtrar los eventos por
magnitud, profundidad y texto del lugar. También muestra métricas, gráficos y
los eventos de mayor magnitud.

La aplicación no descarga los datos sísmicos directamente: consulta la vista
`v_terremotos` de la base de datos. Esa vista debe existir y proporcionar, como
mínimo, las columnas `id`, `time_utc`, `mag`, `mag_type`, `place` y `depth_km`.

## 2. Arquitectura del despliegue

```text
Ordenador del profesor
        │ HTTPS (443)
        ▼
DNS del proyecto ──► Caddy (servidor AWS)
                         │ proxy local
                         ▼
                    Streamlit :8501
                         │ red Docker
                         ▼
                    ssh-tunnel :5432 ── SSH ──► servidor PostgreSQL
```

Caddy termina HTTPS y reenvía las peticiones a Streamlit, que Compose enlaza a
`127.0.0.1:8501` en el servidor. El servicio `ssh-tunnel` conecta con la
máquina que aloja PostgreSQL y expone la conexión solo dentro de la red Docker.
El profesor solo necesita abrir la URL HTTPS; no necesita una cuenta SSH ni un
túnel en su ordenador.

> **Importante:** este repositorio no crea las instancias EC2 ni la base de
> datos. Antes de continuar, deben estar disponibles un servidor Linux para el
> dashboard y el servidor PostgreSQL con la vista `v_terremotos`.

## 3. Requisitos previos

- Una instancia Linux accesible por SSH para alojar el dashboard (por ejemplo,
  Ubuntu 24.04), con una dirección pública estable o Elastic IP.
- Un dominio o subdominio cuyo registro DNS `A` apunte a la dirección pública
  de esa instancia. Caddy lo necesita para obtener un certificado HTTPS
  confiable automáticamente.
- Acceso de red desde esa instancia al puerto SSH del servidor PostgreSQL.
- Una clave privada autorizada para que el contenedor `ssh-tunnel` se conecte
  al servidor PostgreSQL.
- Docker Engine y el complemento Docker Compose instalados en el servidor.

En el grupo de seguridad de la instancia del dashboard, permite SSH (TCP 22)
solo desde la IP administrativa, y HTTP/HTTPS (TCP 80 y 443) desde Internet.
Para que el túnel a la base funcione, el grupo de seguridad del servidor
PostgreSQL debe permitir SSH desde la instancia del dashboard. No abras los
puertos 5432 ni 8501 a Internet.

## 4. Preparar el servidor del dashboard

Conéctate por SSH al servidor Linux. En Ubuntu, puedes instalar Docker y el
complemento Compose con los paquetes de la distribución:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
```

Si quieres ejecutar Docker sin anteponer `sudo`, añade tu usuario al grupo
`docker` y vuelve a iniciar sesión:

```bash
sudo usermod -aG docker "$USER"
exit
```

Vuelve a conectarte por SSH y comprueba la instalación:

```bash
docker --version
docker compose version
```

Descarga o copia el proyecto en el servidor. Si está en un repositorio Git,
clónalo usando su URL:

```bash
git clone <URL_DEL_REPOSITORIO>
cd practica-aws-bastion
```

Si no está publicado en Git, copia la carpeta del proyecto al servidor y entra
en ella. Los comandos de esta guía se ejecutan desde la carpeta que contiene
`compose.yaml`.

En el proveedor DNS, crea o actualiza el registro `A` del dominio elegido para
que apunte a la IP pública de la instancia. Espera a que el cambio DNS se
propague antes de configurar HTTPS. Si la IP pública puede cambiar al detener
la instancia, asígnale una Elastic IP y utiliza esa dirección en el registro.

## 5. Configurar el acceso a PostgreSQL

En la raíz del proyecto, crea o edita el archivo `.env`. No copies credenciales
reales a este README ni las publiques en el repositorio. Usa los valores
correspondientes a tu entorno:

```dotenv
# Nombre DNS o dirección IP del servidor que acepta SSH y aloja PostgreSQL.
EC2_HOST=<HOST_O_IP_DEL_SERVIDOR_POSTGRES>

# Ruta absoluta a la clave privada autorizada en el servidor PostgreSQL.
SSH_KEY_PATH=/home/ubuntu/.ssh/clave-postgres.pem

# Credenciales de la base de datos.
POSTGRES_DB=sismos
POSTGRES_USER=<USUARIO_POSTGRES>
POSTGRES_PASSWORD=<CONTRASENA_POSTGRES>
```

Guarda la clave indicada en `SSH_KEY_PATH` en esa ruta del servidor Linux y
restringe sus permisos:

```bash
chmod 600 /home/ubuntu/.ssh/clave-postgres.pem
```

El archivo de clave debe existir antes de iniciar Compose. `EC2_HOST` es el
host al que se conecta por SSH el contenedor del túnel; no es el host que se
debe configurar en la aplicación. Dentro de Docker, la aplicación se conecta
al servicio `ssh-tunnel`.

El Compose también exige que `SSH_AUTH_SOCK` apunte al socket de un agente SSH.
Inicia el agente y añade la misma clave:

```bash
eval "$(ssh-agent -s)"
ssh-add /home/ubuntu/.ssh/clave-postgres.pem
```

`ssh-agent` define `SSH_AUTH_SOCK` en la sesión actual. Mantén esa sesión
abierta al ejecutar los comandos de Docker Compose. Si cierras la sesión,
inicia de nuevo el agente, añade la clave y vuelve a levantar los servicios.

El archivo `docker/ssh-tunnel/known_hosts` fija la identidad SSH del servidor
remoto y la conexión verifica esa identidad estrictamente. Si la clave del
servidor no coincide, detente y verifica el cambio con el administrador antes
de actualizar `known_hosts`; no desactives la verificación.

Si se reinicia la instancia AWS, inicia de nuevo el agente, añade la clave y
recrea el servicio para que Compose monte el nuevo socket:

```bash
eval "$(ssh-agent -s)"
ssh-add /home/ubuntu/.ssh/clave-postgres.pem
docker compose up -d --build --force-recreate streamlit
```

## 6. Construir e iniciar Streamlit

Desde la raíz del proyecto, construye la imagen e inicia el dashboard. Compose
iniciará también el servicio `ssh-tunnel`, del que depende Streamlit:

```bash
docker compose up -d --build streamlit
```

Comprueba que los servicios estén activos y revisa sus registros:

```bash
docker compose ps
docker compose logs --tail=100 ssh-tunnel streamlit
```

En el servidor, Streamlit queda disponible en `http://127.0.0.1:8501`. Puedes
probarlo desde una sesión SSH al propio servidor con:

```bash
curl -I http://127.0.0.1:8501
```

## 7. Publicar con HTTPS usando Caddy

Caddy actuará como proxy inverso y solicitará automáticamente un certificado
TLS para el dominio. Instálalo desde su [repositorio oficial para
Ubuntu](https://caddyserver.com/docs/install#debian-ubuntu-raspbian):

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
  | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
sudo chmod o+r /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

Edita `/etc/caddy/Caddyfile` y reemplaza su contenido por lo siguiente,
cambiando `dashboard.ejemplo.com` por el dominio configurado en DNS:

```caddyfile
dashboard.ejemplo.com {
    reverse_proxy 127.0.0.1:8501
}
```

Valida la configuración y recarga Caddy:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
```

Caddy obtiene y renueva el certificado automáticamente cuando el dominio
resuelve a esta instancia y los puertos 80 y 443 son accesibles desde Internet.
Comprueba el sitio en `https://dashboard.ejemplo.com`. El profesor solo tiene
que abrir esa URL en su navegador; no necesita instalar nada ni conectarse por
SSH.

Por defecto, cualquiera que conozca la URL podrá ver el dashboard. Si el
contenido debe quedar limitado al profesor, añade autenticación en el proxy o
un mecanismo de acceso equivalente antes de compartir el enlace.

## 8. Detener, actualizar y diagnosticar

Para detener los contenedores sin borrar datos de la base de datos:

```bash
docker compose down
```

Para reconstruir y volver a iniciar Streamlit después de actualizar el código:

```bash
docker compose up -d --build streamlit
```

Problemas habituales:

- **El dashboard indica que no puede leer la base de datos:** revisa
  `docker compose logs ssh-tunnel`, el valor de `EC2_HOST`, la clave, el agente
  SSH, `known_hosts` y las reglas de red del puerto 22.
- **Error de autenticación de PostgreSQL:** comprueba `POSTGRES_DB`,
  `POSTGRES_USER` y `POSTGRES_PASSWORD` en `.env`.
- **El dominio no carga o no tiene certificado:** comprueba que el DNS apunte a
  la IP pública correcta, que los puertos 80 y 443 estén permitidos en el grupo
  de seguridad y revisa `sudo journalctl -u caddy --no-pager`.
- **Caddy responde, pero la aplicación no:** comprueba que Streamlit está
  activo con `docker compose ps` y que responde en
  `http://127.0.0.1:8501` desde el servidor.

## 9. Seguridad

- No publiques `.env`, contraseñas ni claves privadas.
- No abras los puertos 8501 o 5432 a Internet. Caddy es el único punto de
  entrada público de la aplicación.
- Mantén SSH (TCP 22) limitado a las direcciones IP administrativas necesarias.
- Mantén activa la comprobación de la identidad del servidor SSH.

## 10. Costes y capa gratuita de AWS

Este despliegue no garantiza un coste de 0 €. Comprueba el saldo y las
restricciones de tu cuenta AWS Student, AWS Academy o AWS Free Tier antes de
crear recursos: sus créditos, límites y servicios permitidos pueden ser
distintos.

Los principales conceptos que pueden consumir créditos o generar cargos son:

- **EC2 y EBS:** la instancia Linux del dashboard y el almacenamiento asociado.
  Si PostgreSQL está en otra instancia, esa instancia también tiene su propio
  coste.
- **Direcciones IPv4 públicas:** AWS indica una tarifa de 0,005 USD por hora y
  dirección (aproximadamente 3,60 USD por mes de 30 días). La instancia del
  dashboard necesita una dirección pública para el dominio; la instancia de
  PostgreSQL podría necesitar otra, según cómo esté configurada la red.
- **Dominio y DNS:** registrar un dominio tiene un coste aparte. Si usas una
  zona pública alojada en Route 53, su precio estándar comienza en 0,50 USD al
  mes; puedes usar un proveedor DNS distinto.
- **Transferencia de datos:** revisa las tarifas y límites aplicables a tu
  cuenta, región y volumen de visitas.

Caddy y los certificados TLS de Let's Encrypt no requieren una licencia de
pago, pero eso no elimina los posibles costes de AWS descritos arriba.

La oferta actual de AWS para cuentas Free Tier nuevas anuncia hasta 200 USD en
créditos durante un máximo de seis meses; no es una exención permanente y no
significa que esos términos se apliquen a una cuenta Student/AWS Academy.
Consulta el saldo y la fecha de caducidad en la consola de facturación y usa la
[calculadora de precios de AWS](https://calculator.aws/) para estimar el coste
en tu región. Para más información, consulta la [oferta AWS Free
Tier](https://aws.amazon.com/free/), los [precios de IPv4
pública](https://aws.amazon.com/vpc/pricing/) y los [precios de Route
53](https://aws.amazon.com/route53/pricing/).
