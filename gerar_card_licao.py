import datetime
import io
import json
import os
from pathlib import Path
import re
import textwrap
import unicodedata
from PIL import Image, ImageDraw, ImageFont
import requests

PASTA_ENTRADA = Path("licao_semana")
PASTA_SAIDA = Path("cards_licao")
ARQUIVO_JSON_SEMANA = PASTA_ENTRADA / "planejamento_semana.json"

PASTA_ENTRADA.mkdir(parents=True, exist_ok=True)
PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

FUSO_BR = datetime.timezone(datetime.timedelta(hours=-3))
HOJE = datetime.datetime.now(FUSO_BR)
DATA_HOJE_ISO = HOJE.strftime("%Y-%m-%d")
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

STOPWORDS_PT = {
    "a", "o", "as", "os", "de", "da", "do", "das", "dos", "em", "no", "na",
    "nos", "nas", "por", "para", "com", "sem", "sob", "sobre", "entre", "ate",
    "que", "se", "nao", "mais", "mas", "como", "quando", "onde", "qual", "quem",
    "uma", "um", "uns", "umas", "ele", "ela", "eles", "elas", "seu", "sua",
    "seus", "suas", "nosso", "nossa", "este", "esta", "isso", "isto", "aquele",
    "pelo", "pela", "pelos", "pelas", "ao", "aos", "foi", "era", "sao", "ser",
    "ter", "tem", "ja", "tambem", "muito", "pode", "assim", "entao", "pois",
}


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


def _normalizar(txt: str) -> str:
  nfkd = unicodedata.normalize("NFKD", txt.lower())
  return "".join(c for c in nfkd if not unicodedata.combining(c))


def resumir_texto_objetivo(
    texto: str, contexto_tema: str = "", max_chars: int = 210
) -> str:
  """Seleciona a(s) frase(s) mais impactante(s) e objetiva(s) do texto longo sem cortar palavras."""
  limpo = re.sub(r"\s+", " ", (texto or "")).strip()
  if not limpo:
    return ""
  if len(limpo) <= max_chars:
    return limpo

  frases = [
      f.strip()
      for f in re.split(r"(?<=[.!?])\s+", limpo)
      if len(f.strip()) >= 20
  ]
  if not frases:
    corte = limpo[:max_chars].rsplit(" ", 1)[0]
    return corte.rstrip(",;:") + "..."

  palavras_tema = {
      w
      for w in re.findall(r"[a-z]{4,}", _normalizar(contexto_tema))
      if w not in STOPWORDS_PT
  }
  todas_palavras = [
      w
      for w in re.findall(r"[a-z]{4,}", _normalizar(limpo))
      if w not in STOPWORDS_PT
  ]
  freq = {}
  for w in todas_palavras:
    freq[w] = freq.get(w, 0) + 1

  melhor_frase = frases[0]
  melhor_score = -1.0

  for idx, frase in enumerate(frases):
    palavras_f = [
        w
        for w in re.findall(r"[a-z]{4,}", _normalizar(frase))
        if w not in STOPWORDS_PT
    ]
    if not palavras_f:
      continue

    score = sum(freq.get(w, 0) for w in palavras_f) / (len(palavras_f) ** 0.7)
    # Bônus se tiver palavras do tema do dia/semana
    score += sum(2.5 for w in palavras_f if w in palavras_tema)
    # Bônus leve para frases conclusivas ou com aspas/destaque
    if '"' in frase or "“" in frase:
      score += 1.5
    if idx == len(frases) - 1:
      score += 1.0
    # Penaliza frases longas demais para o card
    if len(frase) > max_chars:
      score *= 0.45

    if score > melhor_score:
      melhor_score = score
      melhor_frase = frase

  if len(melhor_frase) <= max_chars:
    # Tenta anexar a próxima frase curta se ainda couber confortavelmente
    idx_m = frases.index(melhor_frase)
    if idx_m + 1 < len(frases):
      combinada = f"{melhor_frase} {frases[idx_m + 1]}"
      if len(combinada) <= max_chars:
        return combinada
    return melhor_frase

  corte = melhor_frase[:max_chars].rsplit(" ", 1)[0]
  return corte.rstrip(",;:") + "..."


def buscar_registro_licao_diaria(data_iso: str) -> dict | None:
  if not supabase_ativo():
    return None
  try:
    url = f"{SUPABASE_URL}/rest/v1/licao_diaria?data_publicacao=eq.{data_iso}&select=*"
    r = requests.get(url, headers=sb_headers(), timeout=20)
    r.raise_for_status()
    rows = r.json()
    if rows:
      return rows[0]
  except Exception as exc:
    print(f"⚠️ Erro ao consultar licao_diaria ({data_iso}): {exc}")
  return None


def buscar_contexto_semana(hoje_dt: datetime.datetime) -> dict:
  """Busca tema_semana e tema_cor cadastrados em qualquer dia da mesma semana (domingo a sábado)."""
  if not supabase_ativo():
    return {}
  # Calcula o domingo desta semana
  dias_desde_domingo = (hoje_dt.weekday() + 1) % 7
  domingo = (hoje_dt - datetime.timedelta(days=dias_desde_domingo)).strftime(
      "%Y-%m-%d"
  )
  sabado = (
      hoje_dt + datetime.timedelta(days=(6 - dias_desde_domingo))
  ).strftime("%Y-%m-%d")
  try:
    url = (
        f"{SUPABASE_URL}/rest/v1/licao_diaria"
        f"?data_publicacao=gte.{domingo}&data_publicacao=lte.{sabado}"
        f"&order=data_publicacao.asc&select=tema_semana,tema_cor"
    )
    r = requests.get(url, headers=sb_headers(), timeout=20)
    r.raise_for_status()
    for row in r.json():
      ts = (row.get("tema_semana") or "").strip()
      tc = (row.get("tema_cor") or "").strip().lower()
      if ts and ts.upper() not in ("LIÇÃO JOVEM", "ESTUDO DA SEMANA"):
        return {"tema_semana": ts, "tema_cor": tc}
  except Exception as exc:
    print(f"⚠️ Erro ao buscar contexto da semana: {exc}")
  return {}


def ler_planejamento_local(data_iso: str) -> dict | None:
  if not ARQUIVO_JSON_SEMANA.exists():
    return None
  try:
    dados = json.loads(ARQUIVO_JSON_SEMANA.read_text(encoding="utf-8"))
    dias = dados.get("dias", {})
    if data_iso in dias:
      item = dict(dias[data_iso])
      item.setdefault("tema_semana", dados.get("tema_semana", ""))
      item.setdefault("tema_cor", dados.get("tema_cor", COR_PADRAO_TRIMESTRE))
      return item
  except Exception as exc:
    print(f"⚠️ Erro ao ler planejamento_semana.json: {exc}")
  return None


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


def gerar_imagem_ia(tema_dia: str, resumo_chave: str, nome_dia: str) -> bytes:
  prompt = (
      f"Dramatic biblical scene illustration for {nome_dia} about '{tema_dia}': {resumo_chave}. "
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

  for y in range(H):
    t = y / H
    r = int(paleta["bg_top"][0] * (1 - t) + paleta["bg_bot"][0] * t)
    g = int(paleta["bg_top"][1] * (1 - t) + paleta["bg_bot"][1] * t)
    b = int(paleta["bg_top"][2] * (1 - t) + paleta["bg_bot"][2] * t)
    draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

  f_tag = carregar_fonte(25, negrito=True)
  f_data = carregar_fonte(46, negrito=True)
  f_semana = carregar_fonte(36, negrito=True)
  f_dia = carregar_fonte(54, negrito=True)
  f_chave = carregar_fonte(34, negrito=False)
  f_bib_ref = carregar_fonte(38, negrito=True)
  f_bib_txt = carregar_fonte(32, italico=True)
  f_insta = carregar_fonte(32, negrito=True)

  # Topo: Data à esquerda + Tema da Semana à direita
  draw.text((64, 76), dados["data_label"], fill=accent, font=f_data)
  draw.line([(64, 136), (430, 136)], fill=highlight, width=4)

  draw.text(
      (W - 64, 66), "TEMA DA SEMANA", fill=accent, font=f_tag, anchor="ra"
  )
  y_sem = 102
  for linha in textwrap.wrap(dados["tema_semana"], width=22)[:2]:
    draw.text(
        (W - 64, y_sem), linha, fill=highlight, font=f_semana, anchor="ra"
    )
    y_sem += 40

  # Tema do Dia
  draw.text((64, 215), "TEMA DO DIA", fill=accent, font=f_tag)
  y_dia = 254
  for linha in textwrap.wrap(dados["tema_dia"], width=26)[:2]:
    draw.text((64, y_dia), linha, fill=(255, 255, 255), font=f_dia)
    y_dia += 62

  # Meio: Texto-Chave objetivo à esquerda + Imagem ilustrativa integrada à direita
  draw.text((64, 425), "TEXTO-CHAVE", fill=accent, font=f_tag)
  y_chave = 472
  for linha in textwrap.wrap(f'“{dados["texto_chave"]}”', width=25)[:10]:
    draw.text((64, y_chave), linha, fill=(241, 245, 249), font=f_chave)
    y_chave += 48

  arte = (
      Image.open(io.BytesIO(arte_bytes))
      .convert("RGBA")
      .resize((520, 620), Image.Resampling.LANCZOS)
  )
  alpha = Image.new("L", (520, 620), 255)
  a_draw = ImageDraw.Draw(alpha)
  for i in range(75):
    v = int(255 * (i / 75))
    a_draw.line([(i, 0), (i, 620)], fill=v)
  for j in range(80):
    v = int(255 * (1 - j / 80))
    a_draw.line([(0, 540 + j), (520, 540 + j)], fill=v)
  arte.putalpha(alpha)
  canvas.paste(arte, (520, 415), arte)

  # Caixa inferior: Texto Bíblico objetivo
  box_top, box_bot = 1130, 1730
  draw.rounded_rectangle(
      [64, box_top, W - 64, box_bot],
      radius=28,
      fill=(panel[0], panel[1], panel[2], 235),
      outline=(*accent, 210),
      width=3,
  )
  draw.text((104, box_top + 34), "TEXTO BÍBLICO", fill=accent, font=f_tag)

  y_bib = box_top + 82
  if dados["biblia_ref"]:
    draw.text((104, y_bib), dados["biblia_ref"], fill=highlight, font=f_bib_ref)
    y_bib += 54

  for linha in textwrap.wrap(dados["texto_biblico"], width=48)[:8]:
    draw.text((104, y_bib), linha, fill=(255, 255, 255), font=f_bib_txt)
    y_bib += 46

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
        "texto_chave": dados["texto_chave"],
        "versiculo": (
            f"{dados['biblia_ref']} — {dados['texto_biblico']}".strip(" —")
        ),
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
  reg_local = ler_planejamento_local(DATA_HOJE_ISO)
  fonte = reg_sb or reg_local
  destino = PASTA_SAIDA / "card_hoje.png"

  if DIA_SEMANA == 5:
    if fonte and (fonte.get("card_gerado_url") or fonte.get("arquivo_url")):
      img_url = fonte.get("card_gerado_url") or fonte.get("arquivo_url")
      img_bytes = requests.get(img_url, timeout=30).content
      destino.write_bytes(img_bytes)
      print("✅ Sábado: tirinha aplicada em cards_licao/card_hoje.png.")
      return

    tirinha = PASTA_ENTRADA / "tirinha_sabado.png"
    if tirinha.exists():
      img_bytes = tirinha.read_bytes()
      destino.write_bytes(img_bytes)
      print("✅ Sábado: tirinha_sabado.png aplicada em cards_licao/card_hoje.png.")
    else:
      print("⚠️ Sábado: envie a tirinha pelo admin ou coloque em licao_semana/tirinha_sabado.png.")
    return

  if not fonte:
    print(
        f"⚠️ Nenhum planejamento encontrado para {DATA_HOJE_ISO}. "
        "Cadastre a semana no admin ou em licao_semana/planejamento_semana.json."
    )
    return

  ctx_semana = buscar_contexto_semana(HOJE)
  tema_semana = (
      (fonte.get("tema_semana") or "").strip()
      or ctx_semana.get("tema_semana")
      or "ESTUDO DA SEMANA"
  )
  cor_trimestre = (
      (fonte.get("tema_cor") or "").strip().lower()
      or ctx_semana.get("tema_cor")
      or COR_PADRAO_TRIMESTRE
  )
  if cor_trimestre not in PALETAS:
    cor_trimestre = "ja"

  tema_dia = (fonte.get("tema_dia") or f"Lição de {nome_dia}").strip()
  texto_bruto = (
      fonte.get("texto_base") or fonte.get("texto_chave") or ""
  ).strip()
  versiculo_bruto = (fonte.get("versiculo") or "").strip()

  # Separa referência (ex: "AMÓS 3:7") do corpo do versículo, se vierem juntos
  biblia_ref = ""
  texto_biblico = versiculo_bruto
  m_ref = re.match(
      r"^([1-3]?\s*[A-Za-zÀ-ÿ]+\s+\d{1,3}:\d{1,3}(?:[-–]\d{1,3})?)\s*[—–:-]?\s*(.*)$",
      versiculo_bruto,
  )
  if m_ref:
    biblia_ref = m_ref.group(1).upper()
    texto_biblico = m_ref.group(2).strip() or versiculo_bruto

  resumo_chave = resumir_texto_objetivo(
      texto_bruto, contexto_tema=f"{tema_semana} {tema_dia}", max_chars=210
  )
  resumo_biblico = resumir_texto_objetivo(
      texto_biblico, contexto_tema=tema_dia, max_chars=260
  )

  dados = {
      "tema_semana": tema_semana.upper(),
      "tema_dia": tema_dia.upper(),
      "data_label": f"{nome_dia.upper()}, {DATA_CURTA_BR}",
      "texto_chave": resumo_chave or tema_dia,
      "biblia_ref": biblia_ref,
      "texto_biblico": resumo_biblico or "Leia a passagem bíblica do dia.",
      "cor_trimestre": cor_trimestre,
  }

  arte_bytes = gerar_imagem_ia(tema_dia, dados["texto_chave"], nome_dia)
  card_final_bytes = montar_card_stories(arte_bytes, dados)
  destino.write_bytes(card_final_bytes)
  print(f"✅ Card Stories salvo em {destino} (cor: {cor_trimestre})")
  enviar_card_supabase(DATA_HOJE_ISO, card_final_bytes, dados, reg_sb)


if __name__ == "__main__":
  main()