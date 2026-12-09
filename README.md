# 🌟 Portal Conexão Jovem • Ministério Jovem (JA)

Plataforma web progressiva e painel administrativo desenvolvidos para integrar a juventude da **IASD Várzea** (`@jovensiasdvarzea`), conectando estudo diário da Bíblia, Escola Sabatina, Pequenos Grupos (PG) e comunhão em tempo real.

---

## 🚀 Principais Funcionalidades

### 📱 Portal do Jovem (`index.html`)
- **Identidade & Perfil:** Auto-cadastro com foto, login rápido por nome, usuário ou e-mail e recuperação de senha.
- **Lição Diária & Stories:** Exibição automática do card diário da Lição da Escola Sabatina pronto para download ou compartilhamento direto no Instagram Stories e WhatsApp, além de acesso ao PDF da lição.
- **Desafio Relâmpago (Quiz Diário):** Pergunta diária baseada no estudo do dia valendo **+5 pontos** no ranking trimestral.
- **Chamada da Escola Sabatina & Ofertas (7me/Pix):** Apontamento semanal de estudo, presença, PG, estudo bíblico e missão, acompanhado do cartaz/QR Code de ofertas e registro **100% anônimo** do valor ofertado para fechamento da classe.
- **Central de Enquetes:** Votação em tempo real com barras de porcentagem e suporte a escolha única ou múltipla.
- **Rankings Integrados:**
  - **Escola Sabatina (Trimestral):** Destaque para o líder do trimestre (1º colocado).
  - **Pequeno Grupo (Anual):** Pódio Top 3 sincronizado com o aplicativo mobile do PG.
- **Comunidade & Oração:** Mural público ou reservado de pedidos de oração (com contador *"Estou orando"*), mural de testemunhos aprovados (+15 pts) e canal de feedback anônimo para a direção.
- **Notificações Push & Aniversariantes:** Alertas automáticos via OneSignal para lição do dia, aniversariantes, enquetes, informativos e pedidos de oração, além de lista colaborativa para encontros e cafés.

### 🛠️ Painel do Diretor (`admin.html`)
- **Planejamento Semanal da Lição:** Cadastro de domingo a sexta com geração de texto-chave assistida por IA, editor visual canvas (arrastar e redimensionar caixas e fotos) e layout exclusivo para a tirinha de sábado.
- **Gestão de Informativos & Listas:** Publicação com janela de horário/duração e controle de listas colaborativas.
- **Gerador de Artes de Aniversário:** Criação automática de cards personalizados para Instagram Stories (`1080x1920`) e WhatsApp (`1080x1350`) com publicação no portal e disparo de push.
- **Chamada Geral, Ofertas & Rankings:** Grade completa da Escola Sabatina, totalizador anônimo das ofertas por data, lançamento/reinício de pontos do PG e da ES e sorteio semanal de parceiros de oração com envio direto via WhatsApp.

---

## 🧱 Stack Tecnológica
- **Frontend:** HTML5, CSS3, JavaScript (Vanilla) e HTML5 Canvas API para geração dinâmica de cards.
- **Backend & Banco de Dados:** Supabase (PostgreSQL, RPCs, Row Level Security, Storage e Edge Functions em Deno/TypeScript).
- **Notificações Push:** OneSignal Web SDK v16 + Supabase Edge Functions.
- **Hospedagem:** Vercel.

---

## ⚙️ Estrutura do Projeto
- `index.html` — Portal principal voltado aos jovens e visitantes.
- `admin.html` — Painel administrativo restrito à liderança.
- `quiz-ao-vivo.html` — Módulo de quiz interativo ao vivo para cultos e encontros.
- `config.js` — Configurações de conexão com o Supabase e identidade do ministério.
