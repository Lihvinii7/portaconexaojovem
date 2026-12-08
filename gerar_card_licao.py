import datetime
import io
import json
import os
from pathlib import Path
import pymupdf
from PIL import Image
import requests

PASTA_ENTRADA = Path("licao_semana")
PASTA_FOTOS_DATA = PASTA_ENTRADA / "fotos_data"
PASTA_SAIDA = Path("cards_licao")
ARQUIVO_JSON_DATAS = PASTA_ENTRADA / "entradas_por_data.json"

PASTA_ENTRADA.mkdir(parents=True, exist_ok=True)
PASTA_FOTOS_DATA.mkdir(parents=True, exist_ok=True)
PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

FUSO_BR = datetime.timezone(datetime.timedelta(hours=-3))
HOJE = datetime.datetime.now(FUSO_BR)
DATA_HOJE_ISO = HOJE.strftime("%Y-%m-%d")
DATA_HOJE_BR = HOJE.strftime("%d/%m")
DIA_SEMANA = HOJE.weekday()  # 0=Seg ... 5=Sáb, 6=Dom

DIAS_NOMES = {
    6: "Domingo",
    0: "Segunda-feira",
    1: "Terça-feira",
    2: "Quarta-feira",
    3: "Quinta-feira",
    4: "Sexta-feira",
    5: "Sábado",
}

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    or os.environ.get("SUPABASE_ANON_KEY")
    or ""
)
STORAGE_BUCKET = os.environ.get("STORAGE_BUCKET", "fotos-membros")


def supabase_ativo() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def sb_headers(json_content: bool = True) -> dict:
    h = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
    }
    if json_content:
        h["Content-Type"] = "application/json"
    return h


def buscar_registro_licao_diaria(data_iso: str) -> dict | None:
    if not supabase_ativo():
        return None
    for coluna in ("data_publicacao", "data_ref"):
        try:
            url = f"{SUPABASE_URL}/rest/v1/licao_diaria?{coluna}=eq.{data_iso}&select=*"
            r = requests.get(url, headers=sb_headers(), timeout=20)
            if r.status_code == 400:
                continue
            r.raise_for_status()
            rows = r.json()
            if rows:
                return rows[0]
        except Exception as exc:
            detalhe = getattr(getattr(exc, "response", None), "text", "")
            print(f"⚠️ Erro ao consultar licao_diaria ({coluna}): {exc} | {detalhe}")
    return None


def buscar_pdf_mensal_url() -> str:
    if not supabase_ativo():
        return ""
    try:
        url = f"{SUPABASE_URL}/rest/v1/licao_config?id=eq.1&select=pdf_mensal_url"
        r = requests.get(url, headers=sb_headers(), timeout=20)
        r.raise_for_status()
        rows = r.json()
        if rows and rows[0].get("pdf_mensal_url"):
            return str(rows[0]["pdf_mensal_url"]).strip()
    except Exception as exc:
        print(f"⚠️ Erro ao consultar licao_config no Supabase: {exc}")
    return ""


def ocr_bytes_imagem(img_bytes: bytes) -> str:
    try:
        import pytesseract
        img = Image.open(io.BytesIO(img_bytes))
        texto = pytesseract.image_to_string(img, lang="por")
        return (texto or "").strip()
    except Exception:
        return ""


def ler_texto_por_data(data_iso: str, reg_sb: dict | None) -> str:
    """1) Busca texto cadastrado para a data YYYY-MM-DD."""
    if reg_sb:
        for campo in ("texto_base", "texto_chave", "versiculo", "tema_dia"):
            if reg_sb.get(campo):
                return str(reg_sb[campo]).strip()

    if ARQUIVO_JSON_DATAS.exists():
        try:
            dados = json.loads(ARQUIVO_JSON_DATAS.read_text(encoding="utf-8"))
            txt = str(dados.get(data_iso, "")).strip()
            if txt:
                return txt
        except Exception as exc:
            print(f"⚠️ Erro ao ler entradas_por_data.json: {exc}")
    return ""


def ler_foto_ocr_por_data(data_iso: str, reg_sb: dict | None) -> str:
    """2) Extrai texto de foto da lição para a data via OCR."""
    if reg_sb and reg_sb.get("arquivo_url") and reg_sb.get("tipo_entrada") != "tirinha_sabado":
        try:
            resp = requests.get(reg_sb["arquivo_url"], timeout=30)
            resp.raise_for_status()
            txt = ocr_bytes_imagem(resp.content)
            if txt:
                print("📷 Texto extraído via OCR da imagem do Supabase.")
                return txt
        except Exception as exc:
            print(f"⚠️ Falha no OCR da foto do Supabase: {exc}")

    for ext in [".png", ".jpg", ".jpeg", ".webp"]:
        candidato = PASTA_FOTOS_DATA / f"{data_iso}{ext}"
        if candidato.exists():
            txt = ocr_bytes_imagem(candidato.read_bytes())
            if txt:
                print(f"📷 Texto extraído via OCR de {candidato.name}")
                return txt
            print(f"⚠️ {candidato.name} encontrada, mas pytesseract/Tesseract não está disponível.")
    return ""


def extrair_texto_pdf_ou_txt() -> str:
    """3) Lê PDF (do Supabase ou local licao_semana/licao.pdf) ou licao.txt."""
    txt_file = PASTA_ENTRADA / "licao.txt"
    if txt_file.exists():
        return txt_file.read_text(encoding="utf-8")

    pdf_url = buscar_pdf_mensal_url()
    if pdf_url:
        try:
            resp = requests.get(pdf_url, timeout=45)
            resp.raise_for_status()
            doc = pymupdf.open(stream=resp.content, filetype="pdf")
            print("📄 PDF trimestral/mensal carregado do Supabase.")
            return "\n".join(page.get_text() for page in doc)
        except Exception as exc:
            print(f"⚠️ Falha ao baixar PDF do Supabase: {exc}")

    pdf_file = PASTA_ENTRADA / "licao.pdf"
    if pdf_file.exists():
        doc = pymupdf.open(str(pdf_file))
        print("📄 PDF local licao_semana/licao.pdf carregado.")
        return "\n".join(page.get_text() for page in doc)

    return ""


def filtrar_trecho_do_dia(texto_completo: str, nome_dia: str, data_br: str) -> str:
    """Busca primeiro a data DD/MM dentro do PDF trimestral; se não achar, usa o dia da semana."""
    linhas = [l.strip() for l in texto_completo.splitlines() if l.strip()]
    if not linhas:
        return ""

    marcadores_dia = [d.lower() for d in DIAS_NOMES.values() if d != nome_dia]

    for usar_apenas_data in (True, False):
        capturando = False
        trecho = []
        for linha in linhas:
            low = linha.lower()
            bate_inicio = (data_br in low) if usar_apenas_data else ((data_br in low) or (nome_dia.lower() in low))
            if not capturando and bate_inicio:
                capturando = True
            elif capturando and any(m in low for m in marcadores_dia):
                break

            if capturando:
                trecho.append(linha)

        resultado = " ".join(trecho).strip()
        if len(resultado) >= 40:
            return resultado[:600]

    return " ".join(linhas)[:600]


def enviar_card_supabase(data_iso: str, img_bytes: bytes, tipo_entrada: str, reg_existente: dict | None) -> None:
    if not supabase_ativo():
        return
    try:
        path = f"portal/licao/cards/{data_iso}.png"
        up_url = f"{SUPABASE_URL}/storage/v1/object/{STORAGE_BUCKET}/{path}"
        headers = sb_headers(json_content=False)
        headers["Content-Type"] = "image/png"
        headers["x-upsert"] = "true"
        r = requests.post(up_url, headers=headers, data=img_bytes, timeout=30)
        r.raise_for_status()

        public_url = f"{SUPABASE_URL}/storage/v1/object/public/{STORAGE_BUCKET}/{path}"
        db_headers = sb_headers()
        agora_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

        if reg_existente and reg_existente.get("id"):
            patch_url = f"{SUPABASE_URL}/rest/v1/licao_diaria?id=eq.{reg_existente['id']}"
            payload = {"card_gerado_url": public_url, "atualizado_em": agora_iso}
            requests.patch(patch_url, headers=db_headers, json=payload, timeout=20).raise_for_status()
        else:
            db_headers["Prefer"] = "resolution=merge-duplicates"
            post_url = f"{SUPABASE_URL}/rest/v1/licao_diaria?on_conflict=data_publicacao"
            payload = {
                "data_publicacao": data_iso,
                "card_gerado_url": public_url,
                "atualizado_em": agora_iso,
            }
            requests.post(post_url, headers=db_headers, json=payload, timeout=20).raise_for_status()

        print(f"☁️ Card enviado ao bucket '{STORAGE_BUCKET}': {public_url}")
    except Exception as exc:
        detalhe = getattr(getattr(exc, "response", None), "text", "")
        print(f"⚠️ Falha ao salvar card no Supabase: {exc} | Detalhe: {detalhe}")


def gerar_imagem_ia(tema_resumido: str, nome_dia: str) -> bytes:
    prompt = (
        f"Digital illustration for a Christian youth Bible study card ({nome_dia}) about: {tema_resumido}. "
        "Clean modern editorial illustration, warm lighting, deep navy blue (#082f49) and golden yellow (#FCD116) accents, "
        "inspiring biblical scene, centered composition, no text, no letters, no watermark."
    )
    url = (
        f"https://image.pollinations.ai/prompt/{requests.utils.quote(prompt)}"
        f"?width=800&height=450&nologo=true&seed={HOJE.strftime('%Y%m%d')}"
    )
    print(f"🎨 Gerando imagem para {nome_dia} ({DATA_HOJE_ISO})...")
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    return resp.content


def main() -> None:
    nome_dia = DIAS_NOMES[DIA_SEMANA]
    print(f"📅 Data: {DATA_HOJE_ISO} ({nome_dia}) | Bucket: {STORAGE_BUCKET}")
    reg_sb = buscar_registro_licao_diaria(DATA_HOJE_ISO)
    destino = PASTA_SAIDA / "card_hoje.png"

    # Sábado: usa a tirinha manual enviada por você
    if DIA_SEMANA == 5:
        if reg_sb and (reg_sb.get("card_gerado_url") or reg_sb.get("arquivo_url")):
            img_url = reg_sb.get("card_gerado_url") or reg_sb.get("arquivo_url")
            img_bytes = requests.get(img_url, timeout=30).content
            destino.write_bytes(img_bytes)
            print("✅ Sábado: tirinha do Supabase aplicada em cards_licao/card_hoje.png.")
            return

        tirinha = PASTA_ENTRADA / "tirinha_sabado.png"
        if tirinha.exists():
            img_bytes = tirinha.read_bytes()
            destino.write_bytes(img_bytes)
            enviar_card_supabase(DATA_HOJE_ISO, img_bytes, "tirinha_sabado", reg_sb)
            print("✅ Sábado: tirinha_sabado.png aplicada em cards_licao/card_hoje.png.")
        else:
            print("⚠️ Sábado: envie a tirinha pelo admin ou coloque em licao_semana/tirinha_sabado.png.")
        return

    tipo_usado = "pdf"
    texto_dia = ler_texto_por_data(DATA_HOJE_ISO, reg_sb)
    if texto_dia:
        tipo_usado = (reg_sb or {}).get("tipo_entrada") or "texto"

    if not texto_dia:
        texto_dia = ler_foto_ocr_por_data(DATA_HOJE_ISO, reg_sb)
        if texto_dia:
            tipo_usado = "foto_ocr"

    if not texto_dia:
        base = extrair_texto_pdf_ou_txt()
        if base.strip():
            texto_dia = filtrar_trecho_do_dia(base, nome_dia, DATA_HOJE_BR)
            tipo_usado = "pdf"

    if not texto_dia:
        print("⚠️ Nenhuma fonte encontrada para hoje (Supabase, JSON por data, foto OCR ou PDF/TXT).")
        return

    img_bytes = gerar_imagem_ia(texto_dia, nome_dia)
    destino.write_bytes(img_bytes)
    print(f"✅ Card salvo em {destino}")
    enviar_card_supabase(DATA_HOJE_ISO, img_bytes, tipo_usado, reg_sb)


if __name__ == "__main__":
    main()