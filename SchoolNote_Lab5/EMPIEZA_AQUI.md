# Tu Lab 5 de SchoolNote

Angie, esta carpeta contiene una base funcional para que tu grupo revise el Lab 5. Aprovecha el código actual de SchoolNote y tu Parent Portal. El informe para la clase está en inglés.

## Qué ya quedó preparado

- Un proyecto `service` con la API y la base de datos SQLite.
- Otro proyecto `web_app` que consulta la API por HTTP y presenta los resultados.
- Dos funciones para el lab: buscar ausencias y consultar notas justificativas.
- Documentación de la API y ejemplos reales de las respuestas.
- Un solo comando para iniciar ambos proyectos.
- 34 pruebas automáticas aprobadas y una comprobación del inicio y cierre del programa.
- Un informe Word para que el grupo lo revise y complete con las capturas.

Las capturas reales y la revisión visual ya están completas. Las imágenes están en `screenshots/` y en el informe final. Los resultados están en `docs/VERIFICATION.md`.

## Cómo abrirlo en tu Mac

1. Descomprime el ZIP y busca la carpeta `SchoolNote_Lab5`.
2. Abre Terminal.
3. Escribe `cd ` con un espacio después. Arrastra la carpeta `SchoolNote_Lab5` a Terminal y presiona Enter. Así evitas los problemas con espacios en las rutas.
4. Escribe:

```bash
python3 run.py
```

5. Deja esa ventana abierta y visita **http://127.0.0.1:8000** en tu navegador.
6. Selecciona **Parent**, **Maria Bennett** y **Open demo portal**.
7. Para cerrar todo, vuelve a Terminal y presiona **Control+C**.

Si aparece un error de puerto ocupado, usa:

```bash
python3 run.py --web-port 8010 --service-port 8011
```

En ese caso abre **http://127.0.0.1:8010**. El programa necesita Python 3.9 o superior. No necesitas instalar librerías ni pagar servicios.

## Cómo explicar tu aporte

La página es la parte que ve el padre. La API recibe la consulta, busca en SQLite y devuelve los registros. Ahora están separados en dos proyectos para demostrar lo que pide el Lab 5.

El ejemplo más claro es **Noah Bennett, del 7 al 8 de octubre de 2026**. Hay dos ausencias, pero una sola nota justifica ambos días. La API devuelve dos filas de asistencia y un documento. Eso muestra que se consultan datos relacionados sin duplicar la nota.

## Qué deben hacer mañana

1. Ejecutar la carpeta en otra computadora y confirmar que se abre el portal.
2. Revisar el informe y el contrato de la API.
3. Revisar las capturas reales ya insertadas en el informe.
4. Revisar si usarán esta base de demostración para el lab o si conectarán otra base y otro inicio de sesión. Esa integración necesita revisión; no basta con cambiar el nombre del archivo SQLite.
5. Comprimir la versión que todos revisaron y entregarla junto con el informe.

El reparto propuesto está en `docs/TEAM_REVIEW.md`. Es una propuesta para organizar la revisión, no una asignación nueva del profesor.

## Mensaje que puedes copiar al grupo

Hi everyone! I prepared a Lab 5 draft using our existing SchoolNote code. The REST service and web application are now separate projects, and the two selected functions are attendance search and submitted note search. The package includes API documentation, a report, demo data, and 34 passing automated tests. Please run `python3 run.py` and review the final report and captured screenshots. This Lab 5 package uses the included fictional SQLite database and demo accounts.

Este mensaje está preparado para que tú lo copies cuando quieras compartirlo.
