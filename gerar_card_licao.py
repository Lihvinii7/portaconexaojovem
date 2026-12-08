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

LEGADO_CORES = {
    "ja": "#FCD116",
    "azul": "#38BDF8",
    "verde": "#4ADE80",
    "roxo": "#C084FC",
    "dourado": "#FBBF24",
}

COR_PADRAO_TRIMESTRE = os.environ.get("COR_TRIMESTRE", "#FCD116").strip()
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


def _hex_para_rgb(
    cor_str: str, fallback: tuple[int, int, int] = (252, 209, 22)
) -> tuple[int, int, int]:
  s = (cor_str or "").strip()
  if s.lower() in LEGADO_CORES:
    s = LEGADO_CORES[s.lower()]
  if s and not s.startswith("#"):
    s = f"#{s}"
  if re.fullmatch(r"#[0-9a-fA-F]{6}", s):
    return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))
  return fallback


def _escala_rgb(
    rgb: tuple[int, int, int], fator: float
) -> tuple[int, int, int]:
  return tuple(max(0, min(255, int(c * fator))) for c in rgb)


def resolver_paleta(cor_valor: str) -> dict:
  accent = _hex_para_rgb(cor_valor, _hex_para_rgb(COR_PADRAO_TRIMESTRE))
  highlight = (
      (252, 209, 22) if accent != (252, 209, 22) else (255, 255, 255)
  )
  return {
      "bg_top": _escala_rgb(accent, 0.24),
      "bg_bot": _escala_rgb(accent, 0.08),
      "accent": accent,
      "highlight": highlight,
      "panel": _escala_rgb(accent, 0.16),
  }


def resumir_texto_objetivo(
    texto: str, contexto_tema: str = "", max_chars: int = 230
) -> str:
  limpo = re.sub(r"\s+", " ", (texto or "")).strip()
  if not limpo:
    return ""
  if len(limpo) <= max_chars:
    return limpo

  frases = [
      f.strip()
      for f in re.split(r"(?<=[.!?])\s+", limpo)
      if len(f.strip()) >= 18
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
    score += sum(2.5 for w in palavras_f if w in palavras_tema)
    if '"' in frase or "“" in frase:
      score += 1.5
    if idx == len(frases) - 1:
      score += 1.0
    if len(frase) > max_chars:
      score *= 0.45

    if score > melhor_score:
      melhor_score = score
      melhor_frase = frase

  if len(melhor_frase) <= max_chars:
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
  if not supabase_ativo():
    return {}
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
        f"&order=data_publicacao.asc&select=tema_semana,tema_cor,fundo_ilustracao_url"
    )
    r = requests.get(url, headers=sb_headers(), timeout=20)
    r.raise_for_status()
    tema_sem = ""
    cor_sem = ""
    fundo_sem = ""
    for row in r.json():
      if not tema_sem and (row.get("tema_semana") or "").strip():
        ts = str(row["tema_semana"]).strip()
        if ts.upper() not in ("LIÇÃO JOVEM", "ESTUDO DA SEMANA"):
          tema_sem = ts
      if not cor_sem and (row.get("tema_cor") or "").strip():
        cor_sem = str(row["tema_cor"]).strip()
      if not fundo_sem and (row.get("fundo_ilustracao_url") or "").strip():
        fundo_sem = str(row["fundo_ilustracao_url"]).strip()
    return {
        "tema_semana": tema_sem,
        "tema_cor": cor_sem,
        "fundo_semana_url": fundo_sem,
    }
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
      item.setdefault(
          "fundo_ilustracao_url", dados.get("fundo_ilustracao_url", "")
      )
      return item
  except Exception as exc:
    print(f"⚠️ Erro ao ler planejamento_semana.json: {exc}")
  return None


def carregar_fonte(
    tamanho: int,
    negrito: bool = False,
    italico: bool = False,
    estilo: str = "sans",
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
  if estilo == "serif":
    if negrito and italico:
      candidatos = [
          "C:/Windows/Fonts/georgiab.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf",
      ]
    elif negrito:
      candidatos = [
          "C:/Windows/Fonts/georgiab.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
      ]
    elif italico:
      candidatos = [
          "C:/Windows/Fonts/georgiai.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
      ]
    else:
      candidatos = [
          "C:/Windows/Fonts/georgia.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
      ]
  else:
    if negrito and italico:
      candidatos = [
          "C:/Windows/Fonts/segoeuiz.ttf",
          "C:/Windows/Fonts/bahnschrift.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
      ]
    elif negrito:
      candidatos = [
          "C:/Windows/Fonts/bahnschrift.ttf",
          "C:/Windows/Fonts/segoeuib.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
      ]
    elif italico:
      candidatos = [
          "C:/Windows/Fonts/georgiai.ttf",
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


def baixar_fundo_personalizado(url_fundo: str) -> Image.Image | None:
  if not url_fundo:
    return None
  try:
    resp = requests.get(url_fundo, timeout=30)
    resp.raise_for_status()
    img = Image.open(io.BytesIO(resp.content)).convert("RGBA")
    return img.resize((1080, 1920), Image.Resampling.LANCZOS)
  except Exception as exc:
    print(f"⚠️ Não foi possível carregar fundo personalizado ({url_fundo}): {exc}")
    return None


def montar_card_stories(
    arte_bytes: bytes, dados: dict, fundo_img: Image.Image | None = None
) -> bytes:
  paleta = resolver_paleta(dados["cor_trimestre"])
  accent = paleta["accent"]
  highlight = paleta["highlight"]
  panel = paleta["panel"]

  W, H = 1080, 1920
  canvas = Image.new("RGB", (W, H), paleta["bg_bot"])
  draw = ImageDraw.Draw(canvas, "RGBA")

  if fundo_img is not None:
    canvas.paste(fundo_img.convert("RGB"), (0, 0))
    # Camada escura suave para garantir contraste e legibilidade sobre qualquer fundo de IA
    overlay = Image.new("RGBA", (W, H), (7, 15, 30, 148))
    canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB"), (0, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")
  else:
    for y in range(H):
      t = y / H
      r = int(paleta["bg_top"][0] * (1 - t) + paleta["bg_bot"][0] * t)
      g = int(paleta["bg_top"][1] * (1 - t) + paleta["bg_bot"][1] * t)
      b = int(paleta["bg_top"][2] * (1 - t) + paleta["bg_bot"][2] * t)
      draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

  f_tag = carregar_fonte(26, negrito=True)
  f_data = carregar_fonte(48, negrito=True)
  f_semana = carregar_fonte(36, negrito=True, estilo="serif")
  f_dia = carregar_fonte(56, negrito=True, estilo="serif")
  f_chave = carregar_fonte(40, negrito=False, estilo="serif")
  f_bib_ref = carregar_fonte(44, negrito=True, estilo="serif")
  f_bib_txt = carregar_fonte(38, italico=True, estilo="serif")
  f_insta = carregar_fonte(34, negrito=True)

  # Topo: Data à esquerda + Tema da Semana à direita
  draw.text((64, 72), dados["data_label"], fill=accent, font=f_data)
  draw.line([(64, 134), (440, 134)], fill=highlight, width=4)

  draw.text(
      (W - 64, 62), "TEMA DA SEMANA", fill=accent, font=f_tag, anchor="ra"
  )
  y_sem = 98
  for linha in textwrap.wrap(dados["tema_semana"], width=22)[:2]:
    draw.text(
        (W - 64, y_sem), linha, fill=highlight, font=f_semana, anchor="ra"
    )
    y_sem += 42

  # Tema do Dia
  draw.text((64, 212), "TEMA DO DIA", fill=accent, font=f_tag)
  y_dia = 250
  for linha in textwrap.wrap(dados["tema_dia"], width=26)[:2]:
    draw.text((64, y_dia), linha, fill=(255, 255, 255), font=f_dia)
    y_dia += 64

  # Meio: Texto-Chave maior à esquerda + Ilustração diária à direita (se não houver fundo semanal)
  draw.text((64, 418), "TEXTO-CHAVE", fill=accent, font=f_tag)
  y_chave = 462
  largura_chave = 23 if fundo_img is None else 42
  for linha in textwrap.wrap(f'“{dados["texto_chave"]}”', width=largura_chave)[:9]:
    draw.text((64, y_chave), linha, fill=(248, 250, 252), font=f_chave)
    y_chave += 54

  if fundo_img is None and arte_bytes:
    arte = (
        Image.open(io.BytesIO(arte_bytes))
        .convert("RGBA")
        .resize((490, 560), Image.Resampling.LANCZOS)
    )
    alpha = Image.new("L", (490, 560), 255)
    a_draw = ImageDraw.Draw(alpha)
    for i in range(70):
      v = int(255 * (i / 70))
      a_draw.line([(i, 0), (i, 560)], fill=v)
    for j in range(75):
      v = int(255 * (1 - j / 75))
      a_draw.line([(0, 485 + j), (490, 485 + j)], fill=v)
    arte.putalpha(alpha)
    canvas.paste(arte, (545, 418), arte)

  # Caixa inferior: Texto Bíblico maior e bem preenchido
  box_top, box_bot = 1040, 1745
  draw.rounded_rectangle(
      [64, box_top, W - 64, box_bot],
      radius=30,
      fill=(panel[0], panel[1], panel[2], 220),
      outline=(*accent, 225),
      width=3,
  )
  draw.text((104, box_top + 32), "TEXTO BÍBLICO", fill=accent, font=f_tag)

  y_bib = box_top + 82
  if dados["biblia_ref"]:
    draw.text((104, y_bib), dados["biblia_ref"], fill=highlight, font=f_bib_ref)
    y_bib += 62

  for linha in textwrap.wrap(dados["texto_biblico"], width=42)[:9]:
    draw.text((104, y_bib), linha, fill=(255, 255, 255), font=f_bib_txt)
    y_bib += 54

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
      (fonte.get("tema_cor") or "").strip()
      or ctx_semana.get("tema_cor")
      or COR_PADRAO_TRIMESTRE
  )
  fundo_url = (
      (fonte.get("fundo_ilustracao_url") or "").strip()
      or ctx_semana.get("fundo_semana_url")
      or ""
  )

  tema_dia = (fonte.get("tema_dia") or f"Lição de {nome_dia}").strip()
  texto_bruto = (
      fonte.get("texto_base") or fonte.get("texto_chave") or ""
  ).strip()
  versiculo_bruto = (fonte.get("versiculo") or "").strip()

  biblia_ref = ""
  texto_biblico = versiculo_bruto
  m_ref = re.match(
      r"^([1-3]?\s*[A-Za-zÀ-ÿ]+\s+\d{1,3}:\d{1,3}(?:[-–]\d{1,3})?)\s*[—–:-]?\s*(.*)$",
      versiculo_bruto,
  )
  if m_ref:
    biblia_ref = m_ref.group(1).upper()
    texto_biblico = m_ref.group(2).strip()

  if not texto_biblico and biblia_ref:
    texto_biblico = (
        f"Abra em {biblia_ref} e reflita na mensagem deste estudo para hoje."
    )

  resumo_chave = resumir_texto_objetivo(
      texto_bruto, contexto_tema=f"{tema_semana} {tema_dia}", max_chars=220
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

  fundo_img = baixar_fundo_personalizado(fundo_url)
  arte_bytes = b"" if fundo_img is not None else gerar_imagem_ia(
      tema_dia, dados["texto_chave"], nome_dia
  )
  card_final_bytes = montar_card_stories(arte_bytes, dados, fundo_img=fundo_img)
  destino.write_bytes(card_final_bytes)
  print(f"✅ Card Stories salvo em {destino} (cor: {cor_trimestre})")
  enviar_card_supabase(DATA_HOJE_ISO, card_final_bytes, dados, reg_sb)


if __name__ == "__main__":
  main()