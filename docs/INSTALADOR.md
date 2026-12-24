# Instalador para Windows

Instala el sistema en una computadora con Windows 10 u 11, sin escribir comandos. Para Linux o para
usar un MySQL que ya administrás, seguí `INSTALACION.md`.

## Antes de empezar

- Windows de 64 bits, 5 GB libres y conexión a Internet.
- Una cuenta de Windows que pueda aceptar el permiso de administrador.
- Entre 10 y 20 minutos, según la conexión.
- El nombre del negocio, tu email y una contraseña de 12 caracteres o más.

## Instalar

1. Descomprimí el paquete completo: clic derecho → **Extraer todo**.
2. Entrá en la carpeta `instalador` y hacé doble clic en **Instalar.cmd**.
3. Si Windows muestra un aviso azul, comprobá primero que el paquete sea el que te entregaron
   (`ACTUALIZACION.md`, «Verificar la integridad del paquete»). Después: **Más información** →
   **Ejecutar de todas formas**.
4. Aceptá el permiso de administrador.
5. Si faltan Python o MySQL, te pregunta si aceptás sus licencias y los instala.
6. Escribí los datos del negocio y de la primera cuenta. La contraseña no se ve mientras la
   escribís: es normal.

Al terminar se abre el sistema y queda el acceso directo **Aemi Control de Stock** en el
escritorio. Anotá tu contraseña en un lugar seguro: el instalador no la guarda.

## Qué deja funcionando

| Qué | Detalle |
|---|---|
| Programa y datos | `C:\AemiStock`, con permisos solo para tu cuenta y los administradores |
| Base de datos | Un MySQL propio, en otro puerto y con otro servicio (`AemiStockMySQL`). Solo se puede usar desde ese equipo y no toca otro MySQL |
| Claves | Al azar y distintas para cada cuenta de la base. No se muestran ni se registran |
| Arranque | El sistema se abre solo al prender la computadora |
| Respaldo | Todos los días a las 02:30, o al prender si estaba apagada. También las demás tareas de `SERVICIO.md` |

Los respaldos quedan en `C:\AemiStock\instance\backups`. **Copialos seguido a un disco externo o a una
nube privada:** si se rompe la computadora, los que están adentro se pierden con ella.

## Si algo falla

Volvé a abrir **Instalar.cmd**. Continúa desde donde quedó y no borra datos. Si se repite, el
detalle está en `C:\AemiStock\instance\logs\instalacion.log`, que no contiene contraseñas.

| Mensaje | Qué hacer |
|---|---|
| Falta el instalador de aplicaciones de Windows (winget) | Actualizar «Instalador de aplicación» desde Microsoft Store |
| La carpeta ya existe y no la creó este instalador | No la modifica. Revisá qué contiene |
| No se pudieron bajar los componentes | Revisar la conexión y repetir |

## Actualizar

Descomprimí la versión nueva en otra carpeta y abrí su **Instalar.cmd**. Hace un respaldo, reemplaza
el programa y conserva los datos y las claves. No permite instalar una versión anterior sobre una
nueva.

Python y MySQL se actualizan aparte.

## Desinstalar

En `C:\AemiStock\instalador`, doble clic en **Desinstalar.cmd**. Hace un último respaldo y quita el
programa, el servicio, las tareas y el acceso directo. **Conserva la base, la configuración, las
imágenes y los respaldos:** si volvés a instalar, el sistema recupera todo.

Para borrar también los datos, abrí PowerShell y ejecutá la línea siguiente. Pide escribir
`BORRAR TODO` y no se puede deshacer:

```powershell
powershell -ExecutionPolicy Bypass -File C:\AemiStock\instalador\desinstalar.ps1 -BorrarDatos
```

Python y MySQL quedan instalados, porque los pueden usar otros programas.

## Estado de las pruebas

Se probó en carpetas aisladas: instalar, retomar una instalación interrumpida, repetir, desinstalar
conservando datos, recuperarlos y borrar todo. **Falta probarlo en una computadora limpia y con
permisos de administrador:** la descarga de Python y MySQL, el servicio de Windows, las tareas, el
acceso directo y el reinicio del equipo. La carga de la primera cuenta se probó en una consola de
Windows, pero por separado, no dentro del recorrido del instalador. Hasta entonces, no lo uses con
los datos de un negocio.
