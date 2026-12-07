const SUPABASE_URL = "https://nbruivedpqeqycgkaegi.supabase.co";
const SUPABASE_ANON_KEY = "sb_publishable_RiM6NG2oO2PqxYfCM33MWg_IxTXMOG3";
const STORAGE_BUCKET = "fotos-membros";
const INSTAGRAM_HANDLE = "@jovensiasdvarzea";
const INSTAGRAM_URL = "https://www.instagram.com/jovensiasdvarzea/";

const db = window.supabase.createClient(SUPABASE_URL, SUPABASE_ANON_KEY);

// Utilitário para gerar identificador único do aparelho (enquetes/intercessão)
function getDeviceId() {
  let id = localStorage.getItem("pcj_device_id");
  if (!id) {
    id = "dev_" + Math.random().toString(36).substring(2, 12) + Date.now();
    localStorage.setItem("pcj_device_id", id);
  }
  return id;
}

// Paletas disponíveis para o Card Stories da Lição
const CARD_PALETTES = {
  ja:      { nome: "JA Oficial (Azul & Ouro)", top: "#082f49", mid: "#1372B8", accent: "#FCD116", glow: "rgba(252,209,22,0.22)" },
  azul:    { nome: "Azul Ciano",               top: "#020617", mid: "#0369a1", accent: "#00e5ff", glow: "rgba(0,229,255,0.22)" },
  verde:   { nome: "Verde Esmeralda",          top: "#022c22", mid: "#047857", accent: "#34d399", glow: "rgba(52,211,153,0.22)" },
  roxo:    { nome: "Roxo Real",                top: "#1e1b4b", mid: "#5b21b6", accent: "#c084fc", glow: "rgba(192,132,252,0.22)" },
  dourado: { nome: "Dourado / Terracota",      top: "#271300", mid: "#9a3412", accent: "#fbbf24", glow: "rgba(251,191,36,0.22)" }
};

// Renderizador do Card Stories (1080x1920) em HTML5 Canvas
async function renderStoryCard(canvas, licao, customColorKey = null) {
  const ctx = canvas.getContext("2d");
  canvas.width = 1080;
  canvas.height = 1920;

  const key = customColorKey || licao.tema_cor || "ja";
  const pal = CARD_PALETTES[key] || {
    top: "#090d16",
    mid: key.startsWith("#") ? key : "#1372B8",
    accent: "#FCD116",
    glow: "rgba(252,209,22,0.2)"
  };

  // Fundo degradê
  const grad = ctx.createLinearGradient(0, 0, 1080, 1920);
  grad.addColorStop(0, pal.top);
  grad.addColorStop(0.5, pal.mid);
  grad.addColorStop(1, pal.top);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 1080, 1920);

  // Ilustração opcional à direita com fusão suave
  if (licao.fundo_ilustracao_url) {
    try {
      const img = await new Promise((res, rej) => {
        const i = new Image();
        i.crossOrigin = "anonymous";
        i.onload = () => res(i);
        i.onerror = rej;
        i.src = licao.fundo_ilustracao_url;
      });
      ctx.save();
      ctx.globalAlpha = 0.35;
      ctx.drawImage(img, 360, 620, 720, 820);
      const fade = ctx.createRadialGradient(780, 1020, 80, 780, 1020, 480);
      fade.addColorStop(0, "rgba(0,0,0,0)");
      fade.addColorStop(1, pal.top);
      ctx.fillStyle = fade;
      ctx.fillRect(340, 600, 740, 850);
      ctx.restore();
    } catch (e) { /* segue sem imagem se falhar CORS */ }
  }

  // Cabeçalho ComTexto Bíblico
  ctx.fillStyle = "#FFFFFF";
  ctx.font = "900 46px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("COMTEXTO", 70, 110);
  ctx.fillStyle = pal.accent;
  ctx.font = "700 32px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("BÍBLICO • JOVENS", 70, 152);

  // Tema da Semana (Topo Direito)
  ctx.textAlign = "right";
  ctx.fillStyle = pal.accent;
  ctx.font = "800 26px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("TEMA DA SEMANA:", 1010, 95);
  ctx.fillStyle = "#FFFFFF";
  ctx.font = "900 42px 'Segoe UI', Arial, sans-serif";
  wrapText(ctx, (licao.tema_semana || "LIÇÃO JOVEM").toUpperCase(), 1010, 145, 480, 48, "right");

  // Data do dia
  ctx.textAlign = "left";
  ctx.fillStyle = pal.accent;
  ctx.fillRect(70, 225, 340, 64);
  ctx.fillStyle = "#0F172A";
  ctx.font = "900 34px 'Segoe UI', Arial, sans-serif";
  ctx.fillText((licao.dia_label || "HOJE").toUpperCase(), 92, 269);

  // Tema do Dia
  ctx.fillStyle = pal.accent;
  ctx.font = "800 30px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("TEMA DO DIA:", 70, 365);

  ctx.fillStyle = "#FFFFFF";
  ctx.font = "900 68px 'Segoe UI', Arial, sans-serif";
  const nextY = wrapText(ctx, (licao.tema_dia || "").toUpperCase(), 70, 445, 940, 76, "left");

  // Linha divisória
  ctx.fillStyle = pal.accent;
  ctx.fillRect(70, nextY + 10, 260, 10);

  // Badge Texto-Chave
  const boxTop = nextY + 65;
  ctx.fillStyle = pal.accent;
  roundRect(ctx, 70, boxTop, 330, 56, 28, true, false);
  ctx.fillStyle = "#0F172A";
  ctx.font = "900 28px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("TEXTO-CHAVE", 112, boxTop + 38);

  // Barra lateral + Resumo com destaque nas palavras entre *asteriscos*
  ctx.fillStyle = pal.accent;
  ctx.fillRect(75, boxTop + 80, 10, 430);
  drawHighlightedParagraph(ctx, `“${licao.texto_chave || ""}”`, 115, boxTop + 125, 860, 54, "#FFFFFF", pal.accent);

  // Caixa Inferior do Versículo
  const vBoxY = 1410;
  ctx.fillStyle = "rgba(15, 23, 42, 0.72)";
  roundRect(ctx, 65, vBoxY, 950, 350, 32, true, false);
  ctx.strokeStyle = pal.accent;
  ctx.lineWidth = 6;
  roundRect(ctx, 65, vBoxY, 950, 350, 32, false, true);

  ctx.fillStyle = pal.accent;
  ctx.font = "800 28px 'Segoe UI', Arial, sans-serif";
  ctx.fillText("TEXTO BÍBLICO", 115, vBoxY + 62);

  ctx.fillStyle = "#FFFFFF";
  ctx.font = "900 54px 'Segoe UI', Arial, sans-serif";
  ctx.fillText((licao.referencia || "").toUpperCase(), 115, vBoxY + 125);

  ctx.fillStyle = "#E2E8F0";
  ctx.font = "italic 34px 'Segoe UI', Arial, sans-serif";
  wrapText(ctx, `“${licao.versiculo || ""}”`, 115, vBoxY + 185, 850, 44, "left");

  // Rodapé Instagram
  ctx.textAlign = "center";
  ctx.fillStyle = pal.accent;
  ctx.font = "900 36px 'Segoe UI', Arial, sans-serif";
  ctx.fillText(`📷 ${INSTAGRAM_HANDLE}`, 540, 1855);
  ctx.textAlign = "left";
}

function wrapText(ctx, text, x, y, maxWidth, lineHeight, align = "left") {
  const words = text.split(" ");
  let line = "";
  let curY = y;
  for (let n = 0; n < words.length; n++) {
    const testLine = line + words[n] + " ";
    if (ctx.measureText(testLine).width > maxWidth && n > 0) {
      ctx.fillText(line.trim(), x, curY);
      line = words[n] + " ";
      curY += lineHeight;
    } else {
      line = testLine;
    }
  }
  ctx.fillText(line.trim(), x, curY);
  return curY + lineHeight;
}

function drawHighlightedParagraph(ctx, text, x, y, maxWidth, lineHeight, baseColor, highlightColor) {
  ctx.font = "700 40px 'Segoe UI', Arial, sans-serif";
  const tokens = text.split(/(\*[^*]+\*)/g).filter(Boolean);
  const words = [];
  tokens.forEach(tok => {
    const isHi = tok.startsWith("*") && tok.endsWith("*");
    const clean = isHi ? tok.slice(1, -1) : tok;
    clean.split(" ").forEach(w => {
      if (w) words.push({ text: w + " ", hi: isHi });
    });
  });

  let curX = x;
  let curY = y;
  words.forEach(w => {
    const wWidth = ctx.measureText(w.text).width;
    if (curX + wWidth > x + maxWidth) {
      curX = x;
      curY += lineHeight;
    }
    ctx.fillStyle = w.hi ? highlightColor : baseColor;
    ctx.fillText(w.text, curX, curY);
    curX += wWidth;
  });
}

function roundRect(ctx, x, y, width, height, radius, fill, stroke) {
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + width, y, x + width, y + height, radius);
  ctx.arcTo(x + width, y + height, x, y + height, radius);
  ctx.arcTo(x, y + height, x, y, radius);
  ctx.arcTo(x, y, x + width, y, radius);
  ctx.closePath();
  if (fill) ctx.fill();
  if (stroke) ctx.stroke();
}