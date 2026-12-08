from collections import Counter
import datetime
import io
import json
import os
from pathlib import Path
import textwrap
import pymupdf
from PIL import Image, ImageDraw, ImageFont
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
DIA_SEMANA = HOJE.weekday()

DIAS_NOMES = {
    6: "Domingo",
    0: "Segunda-feira",
    1: "Terça-feira",
    2: "Quarta-feira",
    3: "Quinta-feira",
    4: "Sexta-feira",
    5: "Sábado",
}

PALETAS = {
    "ja": {"bg_top": (8, 47, 73), "bg_bot": (7, 17, 32), "accent": (252, 209, 22), "card": (15, 29, 51)},
    "azul": {"bg_top": (12, 74, 110), "bg_bot": (8, 24, 44), "accent": (56, 189, 248), "card": (14, 38, 66)},
    "verde": {"bg_top": (6, 78, 59), "bg_bot": (5, 28, 22), "accent": (74, 222, 128), "card": (10, 46, 37)},
    "roxo": {"bg_top": (59, 7, 100), "bg_bot": (24, 8, 44), "accent": (216, 180, 254), "card": (42, 14, 72)},
    "dourado": {"bg_top": (113, 63, 18), "bg_bot": (32, 18, 6), "accent": (253, 224, 71), "card": (66, 36, 12)},
}

# Defina aqui a cor padrão do trimestre caso não esteja no banco nem detectada no PDF:
COR_PADRAO_TRIMESTRE = os.environ.get("COR_TRIMESTRE", "ja").strip().lower()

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
    return ""


def extrair_cor_predominante_pdf(doc: pymupdf.Document) -> str:
    """Identifica a cor dominante da capa do PDF para mapear na paleta do trimestre."""
    try:
        pix = doc[0].get_pixmap(dpi=40)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).resize((60, 60))
        contagem = Counter()
        for r, g, b in img.getdata():
            if (r > 225 and g > 225 and b > 225) or (r < 30 and g < 30 and b < 30):
                continue
            if g > r + 25 and g > b + 20:
                contagem["verde"] += 1
            elif r > 140 and b > 140 and g < 110:
                contagem["roxo"] += 1
            elif r > 180 and g > 130 and b < 90:
                contagem["dourado"] += 1
            elif b > r + 35:
                contagem["azul"] += 1
        if contagem:
            cor_top = contagem.most_common(1)[0][0]
            print(f"🎨 Cor detectada no PDF do trimestre: {cor_top}")
            return cor_top
    except Exception:
        pass
    return COR_PADRAO_TRIMESTRE if COR_PADRAO_TRIMESTRE in PALETAS else "ja"


def extrair_texto_e_cor_pdf() -> tuple[str, str]:
    txt_file = PASTA_ENTRADA / "licao.txt"
    if txt_file.exists():
        return txt_file.read_text(encoding="utf-8"), COR_PADRAO_TRIMESTRE

    pdf_url = buscar_pdf_mensal_url()
    if pdf_url:
        try:
            resp = requests.get(pdf_url, timeout=45)
            resp.raise_for_status()
            doc = pymupdf.open(stream=resp.content, filetype="pdf")
            print("📄 PDF trimestral/mensal carregado do Supabase.")
            cor = extrair_cor_predominante_pdf(doc)
            return "\n".join(page.get_text() for page in doc), cor
        except Exception as exc:
            print(f"⚠️ Falha ao baixar PDF do Supabase: {exc}")

    pdf_file = PASTA_ENTRADA / "licao.pdf"
    if pdf_file.exists():
        doc = pymupdf.open(str(pdf_file))
        print("📄 PDF local licao_semana/licao.pdf carregado.")
        cor = extrair_cor_predominante_pdf(doc)
        return "\n".join(page.get_text() for page in doc), cor

    return "", COR_PADRAO_TRIMESTRE


def filtrar_trecho_do_dia(texto_completo: str, nome_dia: str, data_br: str) -> str:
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
            return resultado[:550]

    return " ".join(linhas)[:550]


def carregar_fonte(tamanho: int, negrito: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidatos = (
        ["C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
        if negrito
        else ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    )
    for caminho in candidatos:
        if Path(caminho).exists():
            return ImageFont.truetype(caminho, tamanho)
    return ImageFont.load_default()


def gerar_imagem_ia(tema_resumido: str, nome_dia: str) -> bytes:
    prompt = (
        f"Photorealistic warm cinematic Christian photography and editorial art for a Bible study ({nome_dia}): {tema_resumido[:220]}. "
        "Open leather Bible on a wooden table at golden sunrise light, peaceful nature landscape, "
        "realistic photography style, high detail, warm golden and deep navy tones, "
        "strictly no anime, no cartoon, no manga, no illustration faces, no text, no letters, no watermark."
    )
    url = (
        f"https://image.pollinations.ai/prompt/{requests.utils.quote(prompt)}"
        f"?width=960&height=640&model=flux&nologo=true&seed={HOJE.strftime('%Y%m%d')}"
    )
    print(f"🎨 Gerando arte editorial para {nome_dia} ({DATA_HOJE_ISO})...")
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    return resp.content


def montar_card_stories(arte_bytes: bytes, texto_dia: str, nome_dia: str, data_br: str, chave_cor: str) -> bytes:
    paleta = PALETAS.get(chave_cor, PALETAS["ja"])
    W, H = 1080, 1920
    canvas = Image.new("RGB", (W, H), paleta["bg_bot"])
    draw = ImageDraw.Draw(canvas)

    # Fundo degradê vertical
    for y in range(H):
        t = y / H
        r = int(paleta["bg_top"][0] * (1 - t) + paleta["bg_bot"][0] * t)
        g = int(paleta["bg_top"][1] * (1 - t) + paleta["bg_bot"][1] * t)
        b = int(paleta["bg_top"][2] * (1 - t) + paleta["bg_bot"][2] * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    # Moldura externa dourada/destaque
    draw.rounded_rectangle([36, 36, W - 36, H - 36], radius=44, outline=paleta["accent"], width=5)

    f_tag = carregar_fonte(34, negrito=True)
    f_titulo = carregar_fonte(58, negrito=True)
    f_sub = carregar_fonte(36, negrito=True)
    f_corpo = carregar_fonte(38, negrito=False)
    f_rodape = carregar_fonte(34, negrito=True)

    # Cabeçalho
    draw.text((80, 88), "CONEXÃO JOVEM • JA", fill=paleta["accent"], font=f_tag)
    draw.text((80, 142), f"{nome_dia.upper()} • {data_br}", fill=(255, 255, 255), font=f_titulo)
    draw.line([(80, 224), (W - 80, 224)], fill=paleta["accent"], width=3)

    # Arte central com cantos arredondados
    arte = Image.open(io.BytesIO(arte_bytes)).convert("RGB").resize((920, 600), Image.Resampling.LANCZOS)
    mask = Image.new("L", (920, 600), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, 920, 600], radius=32, fill=255)
    canvas.paste(arte, (80, 260), mask)
    draw.rounded_rectangle([80, 260, 1000, 860], radius=32, outline=paleta["accent"], width=3)

    # Caixa de texto da lição
    draw.rounded_rectangle([80, 900, W - 80, 1730], radius=32, fill=paleta["card"], outline=paleta["accent"], width=2)
    draw.text((120, 935), "ESTUDO DA LIÇÃO DE HOJE", fill=paleta["accent"], font=f_sub)

    texto_limpo = " ".join(texto_dia.split())
    linhas = textwrap.wrap(texto_limpo, width=38)[:13]
    y_txt = 1005
    for linha in linhas:
        draw.text((120, y_txt), linha, fill=(241, 245, 249), font=f_corpo)
        y_txt += 52

    # Rodapé
    draw.text((W // 2, 1805), "@jovensiasdvarzea • Portal Conexão Jovem", fill=paleta["accent"], font=f_rodape, anchor="mm")

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def enviar_card_supabase(data_iso: str, img_bytes: bytes, texto_dia: str, nome_dia: str, chave_cor: str, reg_existente: dict | None) -> None:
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

        dados_registro = {
            "card_gerado_url": public_url,
            "tema_semana": "LIÇÃO JOVEM",
            "dia_label": nome_dia.upper(),
            "tema_dia": f"Estudo de {nome_dia}",
            "texto_chave": texto_dia[:200],
            "versiculo": texto_dia[:500],
            "tema_cor": chave_cor,
            "atualizado_em": agora_iso,
        }

        if reg_existente and reg_existente.get("id"):
            patch_url = f"{SUPABASE_URL}/rest/v1/licao_diaria?id=eq.{reg_existente['id']}"
            requests.patch(patch_url, headers=db_headers, json=dados_registro, timeout=20).raise_for_status()
        else:
            db_headers["Prefer"] = "resolution=merge-duplicates"
            post_url = f"{SUPABASE_URL}/rest/v1/licao_diaria?on_conflict=data_publicacao"
            dados_registro["data_publicacao"] = data_iso
            requests.post(post_url, headers=db_headers, json=dados_registro, timeout=20).raise_for_status()

        print(f"☁️ Card Stories enviado ao bucket '{STORAGE_BUCKET}': {public_url}")
    except Exception as exc:
        detalhe = getattr(getattr(exc, "response", None), "text", "")
        print(f"⚠️ Falha ao salvar card no Supabase: {exc} | Detalhe: {detalhe}")


def main() -> None:
    nome_dia = DIAS_NOMES[DIA_SEMANA]
    print(f"📅 Data: {DATA_HOJE_ISO} ({nome_dia}) | Bucket: {STORAGE_BUCKET}")
    reg_sb = buscar_registro_licao_diaria(DATA_HOJE_ISO)
    destino = PASTA_SAIDA / "card_hoje.png"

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
            enviar_card_supabase(DATA_HOJE_ISO, img_bytes, "Tirinha de Sábado", nome_dia, "ja", reg_sb)
            print("✅ Sábado: tirinha_sabado.png aplicada em cards_licao/card_hoje.png.")
        else:
            print("⚠️ Sábado: envie a tirinha pelo admin ou coloque em licao_semana/tirinha_sabado.png.")
        return

    cor_trimestre = (reg_sb or {}).get("tema_cor") or COR_PADRAO_TRIMESTRE
    texto_dia = ler_texto_por_data(DATA_HOJE_ISO, reg_sb)

    if not texto_dia:
        texto_dia = ler_foto_ocr_por_data(DATA_HOJE_ISO, reg_sb)

    if not texto_dia:
        base, cor_pdf = extrair_texto_e_cor_pdf()
        if not (reg_sb and reg_sb.get("tema_cor")):
            cor_trimestre = cor_pdf
        if base.strip():
            texto_dia = filtrar_trecho_do_dia(base, nome_dia, DATA_HOJE_BR)

    if not texto_dia:
        print("⚠️ Nenhuma fonte encontrada para hoje.")
        return

    arte_bytes = gerar_imagem_ia(texto_dia, nome_dia)
    card_final_bytes = montar_card_stories(arte_bytes, texto_dia, nome_dia, DATA_HOJE_BR, cor_trimestre)
    destino.write_bytes(card_final_bytes)
    print(f"✅ Card Stories salvo em {destino} (cor: {cor_trimestre})")
    enviar_card_supabase(DATA_HOJE_ISO, card_final_bytes, texto_dia, nome_dia, cor_trimestre, reg_sb)


if __name__ == "__main__":
    main()