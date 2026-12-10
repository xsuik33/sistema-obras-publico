# Genera los dos documentos de pruebas de los 19 casos de uso a partir de las fichas de la especificación general.
import re, pathlib
src = re.sub(r"\s*\(\\cref\{[^}]*\}\)", "", pathlib.Path("../latex/secciones/05-casos-uso.tex").read_text())

def grupos(s, i, n):  # lee n grupos {...} balanceados desde i
    out = []
    for _ in range(n):
        while s[i] != "{": i += 1
        d, j = 0, i
        while True:
            if s[j] == "{" and s[j-1] != "\\": d += 1
            elif s[j] == "}" and s[j-1] != "\\":
                d -= 1
                if d == 0: break
            j += 1
        out.append(s[i+1:j]); i = j + 1
    return out

def items(t):
    return [x.strip() for x in re.split(r"\\item\s", t) if x.strip()]

cus = []
for m in re.finditer(r"\\casouso\{", src):
    g = grupos(src, m.start() + 8, 9)
    cus.append(dict(id=g[0], act=g[1], nom=g[2], desc=g[3], fp=items(g[4]), alt=items(g[5]),
                    pre=items(g[6]), post=items(g[7]), rf=g[8], raw=src[m.start():m.start()+8] + "".join("{%s}" % x for x in g)))

def alt_partes(a):  # "\textbf{4a. Título:} texto" -> (etiqueta, título, texto)
    m = re.match(r"\\textbf\{(.*?)\}\s*(.*)", a, re.S)
    if not m: return "", "Flujo alternativo", a
    cab, txt = m.group(1).rstrip(":").strip(), m.group(2).strip()
    m2 = re.match(r"(\d+[a-z])\.\s*(.*)", cab)
    return (m2.group(1), m2.group(2), txt) if m2 else ("", cab, txt)

import unicodedata, glob, os
def slug(t):
    t = unicodedata.normalize("NFD", t.lower()); t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")
NOTAS = {"CU-12_a4b": "Sin captura: el error al cargar una sección no se puede provocar desde la interfaz.",
         }
def fotos(base):
    fs = sorted(glob.glob(f"capturas/{base}.jpg")) + sorted(glob.glob(f"capturas/{base}b.jpg")) + sorted(glob.glob(f"capturas/{base}_*.jpg"))
    return [f for f in fs if not re.match(r"capturas/CU-\d+_p\d+_", f) or f.startswith(f"capturas/{base}_")]
def captura(base, leyenda):
    fs = fotos(base)
    if not fs:
        return r"\captura{%s}" % (NOTAS.get(base) or leyenda)
    return "\n".join(r"\foto{%s}" % f[:-4] for f in fs)
def es_sistema(p): return p.startswith(("El sistema", "Se ", "Al guardar, el sistema"))

def cap(t): return t[:1].upper() + t[1:]
def minus(t): return t[:1].lower() + t[1:] if not t.startswith(("CU", "PDF")) else t

# ---------- Documento A: casos de prueba en tabla ----------
A = [r"\input{macros}", r"\chapter{Introducción}",
     "Este documento reúne las pruebas de los diecinueve casos de uso del Sistema de Obras. Cada caso de prueba sale de un flujo de la especificación: el flujo principal se prueba una vez con datos correctos, recorriendo cada paso hasta llegar a las postcondiciones, y cada flujo alternativo se prueba provocando a propósito la situación que lo dispara. Así cada flujo descrito tiene al menos un caso de prueba y se mantiene la trazabilidad entre lo especificado y lo probado.",
     "",
     "Las pruebas se hacen en el sitio publicado sobre una obra de prueba que tenga contrato, catálogo de conceptos y programa de obra, con una cuenta por cada rol (Superintendente, Supervisor, Residente, Directivo y Administrador) asignada a esa obra. Quien ejecuta la prueba sigue los pasos, marca el resultado obtenido y anota cualquier diferencia con lo esperado; un caso se da por bueno solo si se cumple todo el resultado esperado.",
     "", r"\begin{xltabular}{\linewidth}{@{}>{\sffamily\bfseries\color{guinda}}lXcc@{}}",
     r"\caption{Casos de prueba por caso de uso}\label{tab:resumen}\\\toprule",
     r"\normalfont\sffamily\bfseries CU & \sffamily\bfseries Caso de uso & \sffamily\bfseries Principal & \sffamily\bfseries Alternativos\\\midrule\endfirsthead",
     r"\bottomrule\endfoot"]
tot = 0
for c in cus:
    A.append(f"{c['id']} & {c['nom']} & 1 & {len(c['alt'])}\\\\"); tot += len(c['alt'])
A += [r"\midrule\multicolumn{2}{@{}l}{\sffamily\bfseries Total} & %d & %d\\" % (len(cus), tot), r"\end{xltabular}", "", r"\chapter{Casos de prueba}"]
for c in cus:
    n = c["id"][3:]
    A += [r"\section{%s · %s}" % (c["id"], c["nom"]),
          f"\\textbf{{Actores:}} {c['act']}. {c['desc']} \\textbf{{Requerimientos:}} {c['rf']}.", ""]
    pre = " ".join(cap(p).rstrip(".") + "." for p in c["pre"])
    A += [r"\caso{P-%s-01}{%s}{Flujo principal}" % (n, c["id"]),
          "{Comprobar que %s se realiza completo con datos correctos.}" % minus(c["nom"]),
          "{%s}" % pre,
          "{" + "\n ".join(r"\item " + p for p in c["fp"]) + "}",
          "{Datos válidos de la obra de prueba.}",
          "{" + " ".join(cap(p).rstrip(".") + "." for p in c["post"]) + "}", r"\evidencia", captura(f"{c['id']}_p{len(c['fp'])}", "evidencia"), ""]
    for k, a in enumerate(c["alt"], 2):
        et, tit, txt = alt_partes(a)
        flujo = f"Alternativo {et} · {tit}" if et else f"Alternativo · {tit}"
        paso = f"En el paso {et[:-1]} del flujo principal, provocar la situación: {minus(tit)}." if et else f"Durante el flujo principal, provocar la situación: {minus(tit)}."
        A += [r"\caso{P-%s-%02d}{%s}{%s}" % (n, k, c["id"], flujo),
              "{Comprobar que el sistema responde correctamente cuando ocurre: %s.}" % minus(tit),
              "{%s}" % pre,
              "{\\item Iniciar el flujo principal de %s.\n \\item %s\n \\item Observar la respuesta del sistema.}" % (c["id"], paso),
              "{Datos que provocan la situación del flujo alternativo.}",
              "{%s}" % cap(txt), r"\evidencia", captura(f"{c['id']}_" + ("a" + et if et else slug(tit)), "evidencia"), ""]
pathlib.Path("casos_prueba.tex").write_text("\n".join(A))

# ---------- Documento B: formato del documento de pruebas realizadas ----------
B = [r"\input{macros}", r"\chapter*{Propósito}\addcontentsline{toc}{chapter}{Propósito}",
     "El presente documento reúne el plan y los casos de prueba con los que se verifica el funcionamiento del Sistema Web para la Administración, Supervisión y Seguimiento de Obras Públicas. Su finalidad es comprobar que el sistema implementado cumple lo definido en el Documento de Especificación: los 19 casos de uso (CU-01 a CU-19), las reglas de negocio y los requerimientos funcionales y no funcionales que los sustentan.",
     "", "La estrategia de pruebas se organiza por caso de uso. Cada uno se traduce en un conjunto de escenarios que recorren su flujo principal, sus flujos alternativos y la verificación de sus precondiciones y postcondiciones. De esta forma se mantiene la trazabilidad entre lo especificado, lo implementado y lo probado.",
     "", r"\chapter*{Alcance}\addcontentsline{toc}{chapter}{Alcance}", r"\textbf{Dentro del alcance:}",
     r"\begin{itemize}\item Pruebas funcionales de los casos de uso CU-01 a CU-19.\item Pruebas de reglas de negocio y de cálculo.\item Pruebas de permisos y restricciones por rol.\item Pruebas de validación de datos, de archivos (formatos y tamaños permitidos) y de integridad en la base de datos.\end{itemize}",
     r"\chapter{Casos de uso por probar}"]
inc = {"CU-01":1,"CU-02":1,"CU-03":1,"CU-04":1,"CU-05":1,"CU-06":1,"CU-07":1,"CU-09":1,"CU-10":1,"CU-13":1,"CU-14":1,"CU-15":1,
       "CU-08":2,"CU-16":2,"CU-17":2,"CU-11":3,"CU-12":3,"CU-18":3,"CU-19":3}
for i in (1, 2, 3):
    B.append(r"\section{Incremento no. %d}" % i)
    for c in [c for c in cus if inc[c["id"]] == i]:
        B += [r"\subsection{%s %s}" % (c["id"], c["nom"]), c["raw"], ""]
        fp = c["fp"]
        for j, p in enumerate(fp, 1):
            if es_sistema(p):
                res = "Se verifica que " + minus(p).rstrip(".") + "."
                B += [r"\paso{Paso %d. %s}" % (j, p), r"\esperado{%s}" % res]
            else:
                sig = fp[j] if j < len(fp) and es_sistema(fp[j]) else None
                res = cap(sig) if sig else "El sistema acepta la acción y continúa con el siguiente paso."
                B += [r"\paso{Paso %d. %s}" % (j, p), r"\esperado{%s}" % res]
            B += [captura(f"{c['id']}_p{j}", f"{c['id']}, paso {j}"), ""]
        for a in c["alt"]:
            et, tit, txt = alt_partes(a)
            B += [r"\paso{Alternativo%s %s.}" % (" " + et + "." if et else ":", cap(tit)),
                  "Se provoca la situación del flujo alternativo durante el flujo principal.",
                  r"\esperado{%s}" % cap(txt), captura(f"{c['id']}_" + ("a" + et if et else slug(tit)), f"{c['id']}, alternativo {et or minus(tit)}"), ""]
pathlib.Path("pruebas_realizadas.tex").write_text("\n".join(B))
print(len(cus), tot)
