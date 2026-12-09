import json
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DIR_INSUMOS = BASE_DIR / "01_insumos"
DIR_SALIDA = BASE_DIR / "02_schema_extraido"
DIR_SALIDA.mkdir(parents=True, exist_ok=True)

pbits = list(DIR_INSUMOS.glob("*.pbit"))
if not pbits:
    print(f"[ERROR] No se encontró ningún archivo .pbit en: {DIR_INSUMOS}")
    sys.exit(1)

pbit_path = pbits[0]
print(f"[OK] Procesando plantilla: {pbit_path.name}")


def decodificar_json_pbit(raw_bytes: bytes) -> dict:
    # Detecta BOM si existe; si no, prueba UTF-8 y luego UTF-16 LE
    encodings = ("utf-8-sig", "utf-8", "utf-16-le", "utf-16")
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16", "utf-16-le", "utf-8-sig", "utf-8")
    for enc in encodings:
        try:
            texto = raw_bytes.decode(enc).lstrip("\ufeff")
            return json.loads(texto)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    raise ValueError("No se pudo decodificar el archivo interno como JSON válido.")


with zipfile.ZipFile(pbit_path, "r") as zf:
    archivos_internos = zf.namelist()
    print(f"[INFO] Archivos internos detectados: {len(archivos_internos)}")

    # 1. Extraer DataModelSchema
    if "DataModelSchema" in archivos_internos:
        datos_schema = decodificar_json_pbit(zf.read("DataModelSchema"))
        with open(DIR_SALIDA / "DataModelSchema.json", "w", encoding="utf-8") as f:
            json.dump(datos_schema, f, indent=2, ensure_ascii=False)
        print("[OK] Extraído: DataModelSchema.json")

    # 2. Extraer Layout (clásico o PBIR)
    if "Report/Layout" in archivos_internos:
        datos_layout = decodificar_json_pbit(zf.read("Report/Layout"))
        with open(DIR_SALIDA / "Layout.json", "w", encoding="utf-8") as f:
            json.dump(datos_layout, f, indent=2, ensure_ascii=False)
        print("[OK] Extraído: Layout.json (formato clásico)")
    else:
        # Formato moderno PBIR
        orden_paginas = []
        if "Report/definition/pages/pages.json" in archivos_internos:
            meta_pages = decodificar_json_pbit(zf.read("Report/definition/pages/pages.json"))
            orden_paginas = meta_pages.get("pageOrder", [])

        paginas_map = {}
        for ruta in archivos_internos:
            if ruta.startswith("Report/definition/pages/") and ruta.endswith("/page.json"):
                page_data = decodificar_json_pbit(zf.read(ruta))
                page_id = page_data.get("name") or Path(ruta).parent.name
                prefijo_visuals = f"Report/definition/pages/{page_id}/visuals/"
                visuals_count = sum(
                    1 for r in archivos_internos
                    if r.startswith(prefijo_visuals) and r.endswith("/visual.json")
                )
                paginas_map[page_id] = {
                    "id": page_id,
                    "titulo": page_data.get("displayName", page_id),
                    "visuales": visuals_count,
                }

        # Ordenar páginas según pageOrder si existe
        paginas_ordenadas = []
        for pid in orden_paginas:
            if pid in paginas_map:
                paginas_ordenadas.append(paginas_map.pop(pid))
        paginas_ordenadas.extend(paginas_map.values())

        # Extraer bookmarks PBIR
        bookmarks = []
        for ruta in archivos_internos:
            if ruta.startswith("Report/definition/bookmarks/") and ruta.endswith(".bookmark.json"):
                bm_data = decodificar_json_pbit(zf.read(ruta))
                bookmarks.append({
                    "id": bm_data.get("name", Path(ruta).stem),
                    "titulo": bm_data.get("displayName", bm_data.get("name", "Sin título")),
                })

        layout_pbir = {
            "formato": "PBIR",
            "paginas": paginas_ordenadas,
            "bookmarks": bookmarks,
        }
        with open(DIR_SALIDA / "Layout_PBIR.json", "w", encoding="utf-8") as f:
            json.dump(layout_pbir, f, indent=2, ensure_ascii=False)
        print("[OK] Extraído: Layout_PBIR.json (formato PBIR)")

# 3. Resumen en consola
print("\n--- RESUMEN PBIR (PÁGINAS Y BOOKMARKS) ---")
pbir_file = DIR_SALIDA / "Layout_PBIR.json"
if pbir_file.exists():
    pbir = json.loads(pbir_file.read_text(encoding="utf-8"))
    print(f"Páginas detectadas:   {len(pbir['paginas'])}")
    for i, p in enumerate(pbir["paginas"], 1):
        print(f"  {i}. {p['titulo']} (ID: {p['id']} | {p['visuales']} visuales)")
    print(f"\nBookmarks detectados: {len(pbir['bookmarks'])}")
    for i, b in enumerate(pbir["bookmarks"], 1):
        print(f"  {i}. {b['titulo']} (ID: {b['id']})")
