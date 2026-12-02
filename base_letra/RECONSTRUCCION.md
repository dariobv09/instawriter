# Base privada de escritura LETRA‑V2

Las fichas 1 a 3 aportan caracteres individuales. La ficha 4 aporta uniones y palabras. La ficha 5 añade variantes de P, E e I y más palabras. Los JPEG originales se conservan dentro de la base con un manifiesto de nombres, dimensiones y huellas SHA‑256.

En las páginas de cuaderno, el cuerpo de las minúsculas es bajo respecto a los palos de b, d y l. La g y la y suelen bajar con un bucle marcado. Hay palabras muy compactas con uniones parciales, y espacios mayores entre palabras. La línea de base varía levemente. Las fotos mezclan tinta azul y negra, cuadrícula, tachaduras y correcciones. Los recortes de los cuatro primeros textos se guardan para revisión y quedan desactivados de partida. La quinta página se reserva para comparar con la salida.

## Repetir este lote

Con Python, Pillow y ReportLab, ejecutar desde el proyecto. La primera orden espera los cinco archivos `WhatsApp Image 2026-11-24 at 16.21.*.jpeg` de este lote y `textoxeo1.jpeg` a `textoxeo5.jpeg`. La segunda espera un archivo UTF‑8 con el texto que se quiere probar.

```powershell
python base_letra/reconstruir_base.py "C:\ruta\a\las\fotos"
python base_letra/probar_base.py texto.txt base_letra/fichas_v2/prueba.pdf
```

El extractor usa coordenadas calibradas para estas fotografías. Con otra toma de la misma ficha, primero hay que rectificar la perspectiva con las marcas de la página o volver a calibrar las coordenadas. Al añadir texto natural, anotar el texto literal y la caja de cada fragmento; revisar en el catálogo que estén todos los trazos y diacríticos antes de activarlo. El banco indica la foto de origen, la caja del recorte, su estado y los contornos.

El PDF de prueba aplica espaciado y altura iniciales estimados. Para calibrar una versión posterior, medir en renglones limpios la altura del cuerpo, los descendentes, el ancho de las palabras y la separación respecto a la cuadrícula. Comparar después una página completa contra la quinta foto. La Í mayúscula y el ampersand necesitan muestras más claras.

Los originales, catálogos, recortes y PDF de prueba se generan en `base_letra/fichas_v2/`, excluido por `.gitignore`.
