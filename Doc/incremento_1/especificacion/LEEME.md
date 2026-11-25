# Primer incremento

Especificación del primer incremento (CU-13, CU-01, CU-03/06, CU-04/07, CU-09/10).

- `Incremento1.tex`: versión formal (portada, índices). `Incremento1_informal.tex`: versión con `\maketitle`.
- `secciones/contenido.tex`: alcance, roles y funciones. `secciones/casos_uso.tex`: fichas de los 8 CU.
- La paleta y las maquetas se toman de `../latex/secciones/10-interfaz.tex`, y el estilo de `preambulo.tex`.

Compilar: `latexmk -pdf Incremento1.tex` y `latexmk -pdf Incremento1_informal.tex`.
