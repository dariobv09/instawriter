# InstaWriter

Descarga la plantilla A4 de cinco páginas desde la web, rellénala y sube las fotos en orden. La plantilla actual lleva marcas cuadradas negras que permiten corregir la perspectiva y comprobar el número de página. Usa la plantilla descargada desde esta versión.

El lector también admite las fotos LETRA‑V2 del lote calibrado, identificadas por el encabezado impreso de cada hoja. Estas fotos se procesan con los mismos recortes y filtros del extractor local. Si ya están subidas y requieren revisión, se pueden reprocesar desde Fichas sin seleccionarlas de nuevo. El reconocimiento LETRA‑V2 está calibrado para ese encuadre. Para sesiones de fotos nuevas, usa la plantilla actual.

Las fotos opcionales de escritura natural ajustan el interlineado y el espaciado. Las formas de las letras y las uniones proceden de las fichas. El editor muestra el PDF que se entrega al descargar.

## Desarrollo y despliegue

El proyecto usa el punto de entrada `app:app` de `pyproject.toml`. Configura Supabase mediante las variables de `.env.example`. Si preparas un Supabase nuevo, aplica las migraciones incluidas en orden. El flujo usa los buckets privados `samples`, `libraries` y `documents`. Si ya está aplicado el esquema del repositorio, este cambio no requiere otra migración.

Para comprobar la generación localmente con las dependencias del proyecto:

```text
python tests/test_backend.py
python tests/test_handwriting_flow.py
```

La segunda prueba simula Supabase y comprueba la subida, la lectura de las cinco páginas con perspectiva, la calibración opcional, los márgenes y la igualdad entre el PDF mostrado y el descargado. Para regenerar los PDF públicos de la plantilla, ejecuta `python crear_plantilla_5p.py`.
