from collections import Counter
import datetime
import io
import json
import os
from pathlib import Path
import re
import textwrap
from PIL import Image, ImageDraw, ImageFont
import pymupdf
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
DATA_CURTA_BR = f"{HOJE.day}/{HOJE.month}"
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
    "ja": {
        "bg_top": (4, 24, 58),
        "bg_bot": (3, 13, 34),
        "accent": (34, 211, 238),
        "highlight": (252, 209, 22),
        "panel": (8, 28, 66),
    },
    "azul": {
        "bg_top": (7, 45, 86),
        "bg_bot": (4, 18, 40),
        "accent": (56, 189, 248),
        "highlight": (250, 204, 21),
        "panel": (10, 36, 72),
    },
    "verde": {
        "bg_top": (6, 62, 48),
        "bg_bot": (4, 24, 19),
        "accent": (52, 211, 153),
        "highlight": (253, 224, 71),
        "panel": (9, 44, 35),
    },
    "roxo": {
        "bg_top": (49, 10, 86),
        "bg_bot": (20, 6, 38),
        "accent": (192, 132, 252),
        "highlight": (253, 224, 71),
        "panel": (36, 12, 66),
    },
    "dourado": {
        "bg_top": (88, 48, 12),
        "bg_bot": (28, 15, 5),
        "accent": (251, 191, 36),
        "highlight": (255, 255, 255),
        "panel": (54, 29, 9),
    },
}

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
  if (
      reg_sb
      and reg_sb.get("arquivo_url")
      and reg_sb.get("tipo_entrada") != "tirinha_sabado"
  ):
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
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).resize(
        (60, 60)
    )
    contagem = Counter()
    for r, g, b in img.get_flattened_data():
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


def filtrar_trecho_do_dia(
    texto_completo: str, nome_dia: str, data_br: str
) -> str:
  linhas = [l.strip() for l in texto_completo.splitlines() if l.strip()]
  if not linhas:
    return ""

  marcadores_dia = [d.lower() for d in DIAS_NOMES.values() if d != nome_dia]

  for usar_apenas_data in (True, False):
    capturando = False
    trecho = []
    for linha in linhas:
      low = linha.lower()
      bate_inicio = (
          (data_br in low)
          if usar_apenas_data
          else ((data_br in low) or (nome_dia.lower() in low))
      )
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


def _extrair_referencia_biblica(texto: str) -> tuple[str, str]:
  """Busca uma referência bíblica no texto e separa do restante."""
  padrao_ref = (
      r"\b(?:Gênesis|Êxodo|Levítico|Números|Deuteronômio|Josué|Juízes|Rute|"
      r"1\s*Samuel|2\s*Samuel|1\s*Reis|2\s*Reis|1\s*Crônicas|2\s*Crônicas|"
      r"Esdras|Neemias|Ester|Jó|Salmos|Provérbios|Eclesiastes|Cantares|"
      r"Isaías|Jeremias|Lamentações|Ezequiel|Daniel|Oséias|Joel|Amós|"
      r"Obadias|Jonas|Miquéias|Naum|Habacuque|Sofonias|Ageu|Zacarias|Malaquias|"
      r"Mateus|Marcos|Lucas|João|Atos|Romanos|1\s*Coríntios|2\s*Coríntios|"
      r"Gálatas|Efésios|Filipenses|Colossenses|1\s*Tessalonicenses|"
      r"2\s*Tessalonicenses|1\s*Timóteo|2\s*Timóteo|Tito|Filemom|Hebreus|"
      r"Tiago|1\s*Pedro|2\s*Pedro|1\s*João|2\s*João|3\s*João|Judas|Apocalipse|"
      r"Gn|Êx|Lv|Nm|Dt|Js|Jz|Rt|1Sm|2Sm|1Rs|2Rs|1Cr|2Cr|Ed|Ne|Et|Sl|Pv|Ec|Ct|"
      r"Is|Jr|Lm|Ez|Dn|Os|Jl|Am|Ob|Jn|Mq|Na|Hc|Sf|Ag|Zc|Ml|Mt|Mc|Lc|Jo|At|Rm|"
      r"1Co|2Co|Gl|Ef|Fp|Cl|1Ts|2Ts|1Tm|2Tm|Tt|Fm|Hb|Tg|1Pe|2Pe|1Jo|2Jo|3Jo|Jd|Ap)"
      r"\s+\d{1,3}:\d{1,3}(?:[-–]\d{1,3})?"
  )
  m = re.search(padrao_ref, texto, flags=re.IGNORECASE)
  if not m:
    return "", texto

  ref = m.group(0).upper()
  inicio_frase = max(0, texto.rfind(".", 0, m.start()) + 1)
  fim_frase = texto.find(".", m.end())
  fim_frase = len(texto) if fim_frase == -1 else fim_frase + 1
  trecho_biblico = texto[inicio_frase:fim_frase].strip()
  restante = (
      f"{texto[:inicio_frase]} {texto[fim_frase:]}".strip()
      if len(texto) - (fim_frase - inicio_frase) > 60
      else texto
  )
  restante = re.sub(r"\s{2,}", " ", restante)
  return f"{ref} — {trecho_biblico}", restante


def montar_dados_card(
    texto_raw: str,
    nome_dia: str,
    cor_trimestre: str,
    reg_sb: dict | None,
) -> dict:
  texto_limpo = re.sub(r"\s{2,}", " ", texto_raw).strip()

  tema_semana = (
      (reg_sb or {}).get("tema_semana")
      or os.environ.get("TEMA_SEMANA")
      or "ESTUDO DA SEMANA"
  ).strip()

  tema_dia = ((reg_sb or {}).get("tema_dia") or "").strip()
  if not tema_dia:
    # Remove data/dia do começo se houver, e pega um título curto
    sem_prefixo = re.sub(
        rf"^(?:{re.escape(nome_dia)}|{re.escape(DATA_HOJE_BR)}|{re.escape(DATA_CURTA_BR)})[\s,•–-]*",
        "",
        texto_limpo,
        flags=re.IGNORECASE,
    ).strip()
    palavras = sem_prefixo.split()
    tema_dia = " ".join(palavras[:5]).rstrip(".,;:") or f"Lição de {nome_dia}"

  texto_biblico, sem_biblia = _extrair_referencia_biblica(texto_limpo)
  if (reg_sb or {}).get("versiculo") and not texto_biblico:
    texto_biblico = str(reg_sb["versiculo"]).strip()

  texto_chave = ((reg_sb or {}).get("texto_chave") or "").strip()
  if not texto_chave or texto_chave == texto_biblico:
    texto_chave = sem_biblia[:230].strip()

  return {
      "tema_semana": tema_semana.upper(),
      "tema_dia": tema_dia.upper(),
      "data_label": f"{nome_dia.upper()}, {DATA_CURTA_BR}",
      "texto_chave": texto_chave,
      "texto_biblico": texto_biblico or "Leia a passagem bíblica do dia.",
      "cor_trimestre": (
          cor_trimestre if cor_trimestre in PALETAS else "ja"
      ),
      "prompt_base": f"{tema_semana} - {tema_dia} - {texto_chave[:150]}",
  }


def carregar_fonte(
    tamanho: int, negrito: bool = False, italico: bool = False
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
  if negrito and italico:
    candidatos = [
        "C:/Windows/Fonts/segoeuiz.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
    ]
  elif negrito:
    candidatos = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
  elif italico:
    candidatos = [
        "C:/Windows/Fonts/segoeuii.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
    ]
  else:
    candidatos = [
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
  for caminho in candidatos:
    if Path(caminho).exists():
      return ImageFont.truetype(caminho, tamanho)
  return ImageFont.load_default()


def gerar_imagem_ia(prompt_resumo: str, nome_dia: str) -> bytes:
  prompt = (
      f"Dramatic biblical scene illustration for {nome_dia}: {prompt_resumo}. "
      "Cinematic lighting, warm golden sun rays through clouds over ancient landscape, "
      "high detail digital painting, strictly no anime, no cartoon, no text, no watermark, no letters."
  )
  url = (
      f"https://image.pollinations.ai/prompt/{requests.utils.quote(prompt)}"
      f"?width=768&height=768&model=flux&nologo=true&seed={HOJE.strftime('%Y%m%d')}"
  )
  print(f"🎨 Gerando arte ilustrativa para {nome_dia} ({DATA_HOJE_ISO})...")
  resp = requests.get(url, timeout=60)
  resp.raise_for_status()
  return resp.content


def montar_card_stories(arte_bytes: bytes, dados: dict) -> bytes:
  paleta = PALETAS.get(dados["cor_trimestre"], PALETAS["ja"])
  accent = paleta["accent"]
  highlight = paleta["highlight"]
  panel = paleta["panel"]

  W, H = 1080, 1920
  canvas = Image.new("RGB", (W, H), paleta["bg_bot"])
  draw = ImageDraw.Draw(canvas, "RGBA")

  # Fundo degradê vertical
  for y in range(H):
    t = y / H
    r = int(paleta["bg_top"][0] * (1 - t) + paleta["bg_bot"][0] * t)
    g = int(paleta["bg_top"][1] * (1 - t) + paleta["bg_bot"][1] * t)
    b = int(paleta["bg_top"][2] * (1 - t) + paleta["bg_bot"][2] * t)
    draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

  f_tag = carregar_fonte(24, negrito=True)
  f_data = carregar_fonte(44, negrito=True)
  f_semana = carregar_fonte(34, negrito=True)
  f_dia = carregar_fonte(52, negrito=True)
  f_corpo = carregar_fonte(30, negrito=False)
  f_biblia = carregar_fonte(29, italico=True)
  f_insta = carregar_fonte(30, negrito=True)

  # Topo: Data à esquerda + Tema da Semana à direita
  draw.text((64, 72), dados["data_label"], fill=accent, font=f_data)
  draw.line([(64, 130), (420, 130)], fill=highlight, width=4)

  draw.text(
      (W - 64, 64), "TEMA DA SEMANA", fill=accent, font=f_tag, anchor="ra"
  )
  y_sem = 98
  for linha in textwrap.wrap(dados["tema_semana"], width=22)[:2]:
    draw.text(
        (W - 64, y_sem), linha, fill=highlight, font=f_semana, anchor="ra"
    )
    y_sem += 38

  # Tema do Dia
  draw.text((64, 210), "TEMA DO DIA", fill=accent, font=f_tag)
  y_dia = 248
  for linha in textwrap.wrap(dados["tema_dia"], width=28)[:2]:
    draw.text((64, y_dia), linha, fill=(255, 255, 255), font=f_dia)
    y_dia += 58

  # Meio: Texto-Chave à esquerda + Imagem ilustrativa integrada à direita
  draw.text((64, 415), "TEXTO-CHAVE", fill=accent, font=f_tag)
  y_chave = 458
  for linha in textwrap.wrap(f'“{dados["texto_chave"]}”', width=28)[:11]:
    draw.text((64, y_chave), linha, fill=(241, 245, 249), font=f_corpo)
    y_chave += 42

  arte = (
      Image.open(io.BytesIO(arte_bytes))
      .convert("RGBA")
      .resize((520, 620), Image.Resampling.LANCZOS)
  )
  alpha = Image.new("L", (520, 620), 255)
  a_draw = ImageDraw.Draw(alpha)
  for i in range(65):
    v = int(255 * (i / 65))
    a_draw.line([(i, 0), (i, 620)], fill=v)
  for j in range(70):
    v = int(255 * (1 - j / 70))
    a_draw.line([(0, 550 + j), (520, 550 + j)], fill=v)
  arte.putalpha(alpha)
  canvas.paste(arte, (520, 410), arte)

  # Caixa inferior: Texto Bíblico
  box_top, box_bot = 1110, 1740
  draw.rounded_rectangle(
      [64, box_top, W - 64, box_bot],
      radius=28,
      fill=(panel[0], panel[1], panel[2], 235),
      outline=(*accent, 210),
      width=3,
  )
  draw.text((104, box_top + 32), "TEXTO BÍBLICO", fill=accent, font=f_tag)

  y_bib = box_top + 80
  for linha in textwrap.wrap(dados["texto_biblico"], width=52)[:13]:
    draw.text((104, y_bib), linha, fill=(255, 255, 255), font=f_biblia)
    y_bib += 42

  # Rodapé: Insta no fundo
  draw.text(
      (W // 2, 1825),
      "@jovensiasdvarzea",
      fill=(255, 255, 255),
      font=f_insta,
      anchor="mm",
  )

  out = io.BytesIO()
  canvas.save(out, format="PNG", optimize=True)
  return out.getvalue()


def enviar_card_supabase(
    data_iso: str, img_bytes: bytes, dados: dict, reg_existente: dict | None
) -> None:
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

    public_url = (
        f"{SUPABASE_URL}/storage/v1/object/public/{STORAGE_BUCKET}/{path}"
    )
    db_headers = sb_headers()
    agora_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    registro = {
        "card_gerado_url": public_url,
        "tema_semana": dados["tema_semana"],
        "dia_label": dados["data_label"],
        "tema_dia": dados["tema_dia"],
        "texto_chave": dados["texto_chave"][:250],
        "versiculo": dados["texto_biblico"][:500],
        "tema_cor": dados["cor_trimestre"],
        "atualizado_em": agora_iso,
    }

    if reg_existente and reg_existente.get("id"):
      patch_url = (
          f"{SUPABASE_URL}/rest/v1/licao_diaria?id=eq.{reg_existente['id']}"
      )
      requests.patch(
          patch_url, headers=db_headers, json=registro, timeout=20
      ).raise_for_status()
    else:
      db_headers["Prefer"] = "resolution=merge-duplicates"
      post_url = f"{SUPABASE_URL}/rest/v1/licao_diaria?on_conflict=data_publicacao"
      registro["data_publicacao"] = data_iso
      requests.post(
          post_url, headers=db_headers, json=registro, timeout=20
      ).raise_for_status()

    print(
        f"☁️ Card Stories enviado ao bucket '{STORAGE_BUCKET}': {public_url}"
    )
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
      dados_sab = montar_dados_card(
          "Tirinha de Sábado", nome_dia, "ja", reg_sb
      )
      enviar_card_supabase(DATA_HOJE_ISO, img_bytes, dados_sab, reg_sb)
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

  dados = montar_dados_card(texto_dia, nome_dia, cor_trimestre, reg_sb)
  arte_bytes = gerar_imagem_ia(dados["prompt_base"], nome_dia)
  card_final_bytes = montar_card_stories(arte_bytes, dados)
  destino.write_bytes(card_final_bytes)
  print(f"✅ Card Stories salvo em {destino} (cor: {dados['cor_trimestre']})")
  enviar_card_supabase(DATA_HOJE_ISO, card_final_bytes, dados, reg_sb)


if __name__ == "__main__":
  main()