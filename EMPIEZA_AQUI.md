# Angie — CSC430, Task 4

Tu responsabilidad en el plan es **“Develop the interface that allows parents to see their kids' notes and absences.”** Este paquete contiene una primera implementación independiente de esa parte, con datos ficticios para mostrar cómo funciona.

## 1. Qué hace tu parte

- Muestra los hijos asociados al padre seleccionado.
- Permite ver sus ausencias y el estado que asignó la escuela.
- Busca por nombre del estudiante, fechas de ausencia y estado.
- Abre y descarga las notas ya registradas.
- Distingue el estado de la ausencia del estado de revisión de la nota.
- Tiene dos familias ficticias para comprobar la separación de registros.

La creación de notas y la subida de escaneos son la tarea 2 de Tavish, disponible en **Submit a note** dentro del portal de padres. La vista independiente de asistencia escolar de la tarea 5 está incluida en este prototipo; usa datos ficticios hasta que el grupo integre los servicios reales.

## 1A. Vista escolar de Task 5

Inicia sesión con `casey.staff@example.test`. La pantalla muestra estudiantes de su escuela, días de ausencia, estado de asistencia y notas vinculadas. Busca por nombre, fechas, estado de asistencia o estado de revisión. Abre una nota para comparar las fechas escritas en ella con los días del registro escolar. Puedes registrar Approved, Rejected o Needs Correction con un comentario; Approved y Rejected son finales en esta versión. Cada decisión queda en el historial de demostración.

Esta cuenta solo representa el alcance escolar de Maple Grove. No contiene datos de estudiantes reales. El recorrido de Task 5 y las responsabilidades de integración están en `docs/task-5-handoff.md`.

## 2. Cómo abrirlo en tu Mac

1. Descarga el ZIP y haz doble clic para descomprimirlo.
2. Abre **Terminal** desde Spotlight.
3. Escribe `cd `, con un espacio al final. Arrastra la carpeta **Angie_Task4_Parent_Portal** desde Finder hasta Terminal y presiona Enter. En esa carpeta debes ver `server.py`.
4. Escribe:

```bash
python3 manage.py demo-accounts
python3 server.py
```

El primer comando solo hace falta una vez. Muestra una contraseña temporal para cada cuenta ficticia: cópialas, porque no se vuelven a mostrar.

5. Deja Terminal abierta. En Chrome o Safari entra a:

**http://127.0.0.1:8000**

6. Inicia sesión con `maria@example.test` y su contraseña temporal; luego elige una contraseña nueva de al menos 12 caracteres. Las otras cuentas son `daniel@example.test` (padre), `casey.staff@example.test` (asistencia), `alex.admin@example.test` (administrador) y `dr.sam@example.test` (médico). Si olvidas una, usa `python3 manage.py reset-password correo`.

Para cerrar el programa, vuelve a Terminal y presiona **Control + C**.

**No tienes que instalar Flask, crear un entorno virtual ni ejecutar SQL a mano.** El programa utiliza las herramientas incluidas en Python y se conecta directamente a la base de datos en `data/db.sqlite3`.

Si tu Mac no encuentra `python3`, instala Python 3.9 o posterior desde https://www.python.org/downloads/ y vuelve a abrir Terminal. Este recorrido de Task 5 se ejecutó con Python 3.9.6; las verificaciones anteriores de Task 4 usaron Python 3.12.

Si aparece “Address already in use”, ejecuta `python3 server.py --port 8001` y abre **http://127.0.0.1:8001**.

Abrir `web/index.html` directamente con doble clic no conecta la base de datos: debes iniciar `server.py`.

Para presentar F7 y F8, abre **Read the school absence policy** dentro de **Submit a note**. Después de enviar una nota o registrar una decisión, abre **Demo email inbox** desde la cuenta que envió la nota. Los mensajes de la demostración se guardan en el equipo local. El recorrido completo está en la sección **F7 and F8 classroom walkthrough** del README.

Para usar otra ruta de base de datos personalizada, ejecuta desde la carpeta raíz:

```bash
python3 server.py --db ruta/a/base_de_datos.sqlite3
```

## 3. Qué mirar, cosa por cosa

1. **Overview:** Maria debe ver Noah, Emma y Lily. Aparecen 9 ausencias: 4 excused, 2 pending review y 2 sin nota. La otra ausencia unexcused sí tiene una nota rechazada; por eso “missing notes” no equivale a “unexcused”.
2. **Elige Noah:** deben aparecer 5 ausencias. Lily no tiene ninguna y muestra una pantalla vacía con conteos en cero.
3. **Fechas:** con todos los niños seleccionados, filtra del 7 al 8 de octubre de 2026. Aparecen 2 ausencias de Noah. En Submitted notes aparece 1 documento que cubre ambos días.
4. **View note:** abre el contenido, revisa las fechas y usa Download note. Todos los ejemplos están marcados como ficticios.
5. **Submitted notes:** Maria tiene 6 documentos en total. Una nota puede justificar varios días y se cuenta una sola vez.
6. **Sign out:** entra como Daniel Reed. Solo debe aparecer Lucas, con 2 ausencias y 1 documento. No debe mostrar a los Bennett.
7. **Reset:** limpia todos los filtros y vuelve a la vista completa de la familia activa.

## 4. Qué archivos son tu trabajo

| Archivo | Para qué sirve |
| --- | --- |
| `web/index.html` | Estructura de las pantallas de padres y asistencia escolar. |
| `web/style.css` | Diseño responsive y accesible para ambas vistas. |
| `web/app.js` | Filtros, llamadas a la API, visor de notas y revisión escolar. |
| `server.py` | API local con inicio de sesión y acceso limitado por familia o escuela. |
| `schema.sql` | Esquema completo de la demostración; no es una migración del proyecto del grupo. |
| `seed_demo.py` | Cuentas y datos ficticios de Task 4 y Task 5. |
| `docs/task-5-handoff.md` | Contrato de integración, límites y checklist de la próxima fase de pruebas. |
| `README.md` | Contrato de integración y explicación técnica en inglés para el grupo. |
| `tests/test_portal.py` | Pruebas de filtros, documentos y acceso por familia. |

## 5. Qué falta para que sea parte del proyecto del grupo

Esta versión **funciona por separado**, pero todavía no está conectada al código de tus compañeros, porque no compartiste ese código ni el lenguaje que ya eligieron.

1. **Con Allen:** confirmar cómo identificarán estudiantes, padres, ausencias y la nota de cada ausencia. En el esquema original falta esa relación y las claves foráneas dicen `user` en vez de `users`. No sustituyas su base de datos con esta demostración.
2. **Con Tavish:** acordar cómo guardar el documento y sus datos: estudiante, fechas que cubre, tipo, fecha de envío, nombre de archivo y tipo de archivo. Tu pantalla debe leer exactamente esos datos.
3. **Con el grupo:** decidir si usarán las cuentas incluidas (`auth.py`) o un inicio de sesión del distrito.
4. **Con Rashen:** integrar la vista escolar y las decisiones de revisión en los servicios compartidos. La revisión de una nota no cambia por sí sola el estado de asistencia.
5. **Con Jason:** ejecutar las pruebas y los pasos de la sección 3 después de conectar todas las partes.

Si el grupo usa otro lenguaje o una app de escritorio, esta versión sirve como prototipo y referencia funcional. `README.md` describe los datos que necesita tu interfaz para poder adaptarla.

## 6. Cómo explicarlo durante la demo

“My part is the parent interface. A parent can select one of their children, view absence records, filter by student and date, and open submitted notes. The portal shows attendance status separately from the note's review status. This standalone prototype uses fictional data; the next step is connecting it to our shared database.”

Puedes mostrarlo en este orden: abrir Maria → elegir Noah → filtrar October 7–8 → abrir la nota → cambiar a Lily → cambiar a Daniel. Eso demuestra los casos principales sin alargar la presentación.

## 7. Alcance de esta entrega

Es un prototipo local de las tareas 2, 4 y 5. Tiene inicio de sesión con contraseña, administración de usuarios y un portal para médicos (ver `README.md`), pero no está integrado con la base de datos del grupo. Los padres pueden enviar notas con una plantilla o subir un PDF, PNG o JPEG, pero no hay reconocimiento de texto ni captura con la cámara del teléfono. La vista escolar registra decisiones de revisión en su base ficticia, pero no modifica el estado de asistencia. Los documentos de muestra son texto; los archivos subidos solo se han comprobado en Chrome de escritorio.

El servidor solo escucha en tu propio equipo. No lo publiques ni lo uses con datos reales de estudiantes. Para reiniciar los ejemplos, detén el programa y elimina el archivo `data/db.sqlite3`; se vuelve a crear en el siguiente inicio. Esto también borra las cuentas: ejecuta otra vez `python3 manage.py demo-accounts`.
