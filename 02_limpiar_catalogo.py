import json
import sys
from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DIR_INSUMOS = BASE_DIR / "01_insumos"
DIR_SCHEMA = BASE_DIR / "02_schema_extraido"
DIR_CONFIG = BASE_DIR / "03_config"
DIR_CONFIG.mkdir(parents=True, exist_ok=True)

# 1. Localizar y limpiar el catálogo Excel
excels = list(DIR_INSUMOS.glob("*.xlsx"))
if not excels:
    print(f"[ERROR] No se encontró ningún archivo .xlsx en: {DIR_INSUMOS}")
    sys.exit(1)

excel_path = excels[0]
print(f"[OK] Procesando Excel: {excel_path.name}")

df_raw = pd.read_excel(excel_path, sheet_name="Hoja2", header=1)

otras_vars = (
    df_raw.iloc[:, 8].dropna().astype(str).str.strip().tolist()
    if df_raw.shape[1] > 8 else []
)
rango_temporal = (
    df_raw.iloc[:, 9].dropna().astype(str).str.strip().tolist()
    if df_raw.shape[1] > 9 else []
)
metricas_numericas = (
    df_raw.iloc[:, 11].dropna().astype(str).str.strip().tolist()
    if df_raw.shape[1] > 11 else []
)

main = df_raw.iloc[:, :7].copy()
main.columns = [
    "actividad",
    "nivel_4",
    "nivel_5",
    "nivel_6",
    "ciiu",
    "personas_naturales",
    "sociedades",
]

# Eliminar filas de subtotales ("Total ...")
mask_totales = main["actividad"].astype(str).str.strip().str.startswith("Total ")
df_limpio = main[~mask_totales].copy()

# Reconstruir jerarquía CIIU (forward-fill)
for col in ["actividad", "nivel_4", "nivel_5"]:
    df_limpio[col] = df_limpio[col].ffill().fillna("Sin Info").astype(str).str.strip()

df_limpio["nivel_6"] = df_limpio["nivel_6"].fillna("Sin descripción Nivel 6").astype(str).str.strip()
df_limpio["ciiu"] = df_limpio["ciiu"].astype(str).str.strip()
df_limpio["personas_naturales"] = pd.to_numeric(df_limpio["personas_naturales"], errors="coerce").fillna(0.0)
df_limpio["sociedades"] = pd.to_numeric(df_limpio["sociedades"], errors="coerce").fillna(0.0)
df_limpio["total_referencial"] = df_limpio["personas_naturales"] + df_limpio["sociedades"]

csv_salida = DIR_CONFIG / "catalogo_ciiu_limpio.csv"
df_limpio.to_csv(csv_salida, index=False, encoding="utf-8-sig")

# 2. Leer DataModelSchema.json (tablas, columnas, relaciones, medidas DAX)
schema_file = DIR_SCHEMA / "DataModelSchema.json"
if not schema_file.exists():
    print(f"[ERROR] Falta {schema_file}. Ejecuta primero 01_extraer_pbit.py.")
    sys.exit(1)

schema = json.loads(schema_file.read_text(encoding="utf-8"))
model = schema.get("model", {})

def es_tabla_interna(nombre: str) -> bool:
    return nombre.startswith(("LocalDateTable_", "DateTableTemplate_"))

tablas_pbi = []
medidas_pbi = []

for t in model.get("tables", []):
    nombre_t = t.get("name", "")
    if es_tabla_interna(nombre_t):
        continue
    cols_visibles = [
        {
            "nombre": c.get("name"),
            "tipo": c.get("dataType", "unknown"),
        }
        for c in t.get("columns", [])
        if not c.get("isHidden", False) and not str(c.get("name", "")).startswith("RowNumber-")
    ]
    tablas_pbi.append({
        "tabla": nombre_t,
        "columnas": cols_visibles,
    })
    for m in t.get("measures", []):
        expr = m.get("expression", "")
        if isinstance(expr, list):
            expr = "\n".join(expr)
        medidas_pbi.append({
            "tabla": nombre_t,
            "medida": m.get("name"),
            "formato": m.get("formatString", ""),
            "dax": expr.strip(),
        })

relaciones_pbi = []
for r in model.get("relationships", []):
    ft = r.get("fromTable", "")
    tt = r.get("toTable", "")
    if es_tabla_interna(ft) or es_tabla_interna(tt):
        continue
    relaciones_pbi.append({
        "desde": f"{ft}[{r.get('fromColumn', '')}]",
        "hacia": f"{tt}[{r.get('toColumn', '')}]",
        "activa": r.get("isActive", True),
    })

# 3. Leer Layout_PBIR.json (páginas operativas vs excluidas + bookmarks)
pbir_file = DIR_SCHEMA / "Layout_PBIR.json"
paginas_operativas = []
paginas_excluidas = []
bookmarks_pbi = []

EXCLUIR_TITULOS = {"Prueba", "Duplicado de Posición Competitiva"}

if pbir_file.exists():
    pbir = json.loads(pbir_file.read_text(encoding="utf-8"))
    for p in pbir.get("paginas", []):
        if p.get("titulo") in EXCLUIR_TITULOS:
            paginas_excluidas.append(p)
        else:
            paginas_operativas.append(p)
    bookmarks_pbi = pbir.get("bookmarks", [])

# 4. Guardar Diccionario Semántico Maestro
diccionario = {
    "proyecto": "Market Watch - Asistente de Voz Power BI",
    "cobertura_temporal": {
        "variables": otras_vars,
        "rango": rango_temporal,
    },
    "metricas_negocio_excel": metricas_numericas,
    "segmentos_contribuyente": ["Personas Naturales", "Sociedades"],
    "macro_actividades": sorted(df_limpio["actividad"].unique().tolist()),
    "total_ciiu_unicos": int(df_limpio["ciiu"].nunique()),
    "esquema_powerbi": {
        "tablas": tablas_pbi,
        "relaciones": relaciones_pbi,
        "medidas": medidas_pbi,
        "paginas_operativas": paginas_operativas,
        "paginas_excluidas": paginas_excluidas,
        "bookmarks": bookmarks_pbi,
    },
}

json_salida = DIR_CONFIG / "diccionario_semantico.json"
with open(json_salida, "w", encoding="utf-8") as f:
    json.dump(diccionario, f, indent=2, ensure_ascii=False)

# 5. Reporte de verificación para el siguiente paso (Conector Power BI)
print("\n--- RESUMEN DICCIONARIO SEMÁNTICO ---")
print(f"CSV limpio:          {csv_salida.name} ({len(df_limpio)} códigos CIIU)")
print(f"JSON maestro:        {json_salida.name}")
print(f"Tablas de negocio:   {len(tablas_pbi)}")
print(f"Relaciones activas:  {sum(1 for r in relaciones_pbi if r['activa'])} / {len(relaciones_pbi)} totales")
print(f"Medidas DAX:         {len(medidas_pbi)}")
print(f"Páginas operativas:  {len(paginas_operativas)} (excluidas: {len(paginas_excluidas)})")
print(f"Bookmarks:           {len(bookmarks_pbi)}")

print("\n--- COLUMNAS CLAVE DE DIMENSIONES ---")
for t in tablas_pbi:
    if t["tabla"].startswith(("Dim", "Fact")):
        nombres_cols = [c["nombre"] for c in t["columnas"]]
        print(f"  {t['tabla']}: {nombres_cols}")

print("\n--- PRIMERAS 30 MEDIDAS DAX ---")
for m in medidas_pbi[:30]:
    print(f"  - [{m['medida']}]")
