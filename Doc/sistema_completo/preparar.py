# Copia los textos de cada incremento a fuentes/ con las etiquetas prefijadas, para que no choquen entre sí.
import re, shutil, pathlib
aqui = pathlib.Path(__file__).parent
docs = {"i1": "incremento_1/especificacion", "i1c": "incremento_1/complementos", "i2": "incremento_2/especificacion",
        "i2c": "incremento_2/complementos", "i2p": "incremento_2/prueba", "i3": "incremento_3/especificacion",
        "i3c": "incremento_3/complementos", "i3p": "incremento_3/prueba", "pa": "pruebas_administrador"}
shutil.rmtree(aqui / "fuentes", ignore_errors=True)
for pre, carpeta in docs.items():
    origen = aqui.parent / carpeta
    destino = aqui / "fuentes" / pre
    for tex in (origen / "secciones").glob("*.tex"):
        s = tex.read_text()
        s = re.sub(r"\\(label|cref|Cref|ref|pageref)\{([^}]*)\}",
                   lambda m: "\\%s{%s}" % (m.group(1), ",".join(pre + ":" + x.strip() for x in m.group(2).split(","))), s)
        (destino / "secciones").mkdir(parents=True, exist_ok=True)
        (destino / "secciones" / tex.name).write_text(s)
    if (origen / "figuras").exists():
        shutil.copytree(origen / "figuras", destino / "figuras")
