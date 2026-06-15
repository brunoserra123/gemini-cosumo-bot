import os
import json
import threading
import requests
import asyncio
from datetime import datetime, timezone
import discord
from discord.ext import commands
import gradio as gr

# Configurações do Supabase
SUPABASE_URL = "https://wvkrapfxljlcfgxyzmbv.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind2a3JhcGZ4bGpsY2ZneHl6bWJ2Iiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc4MDQxODEyMCwiZXhwIjoyMDk1OTk0MTIwfQ.QorMhJL2-QhcIjElZtVGDmtFALVVsdU3kj80NdLRc9o"

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def load_token():
    # Tenta ler das variáveis de ambiente (necessário para Hugging Face)
    token = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token.strip():
        # Fallback para o arquivo config.json local
        config = load_config()
        token = config.get("DISCORD_BOT_TOKEN", "")
    return token.strip()

# Inicializa o Bot do Discord
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

bot_status = "Iniciando..."
bot_user = "Desconectado"

def format_timestamp(ts_str):
    try:
        ts_clean = ts_str.replace("T", " ").split(".")[0].replace("Z", "")
        dt = datetime.strptime(ts_clean, "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%d/%m/%Y %H:%M:%S")
    except Exception:
        return ts_str

def get_usage_summary(show_last_calls=False):
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}"
    }

    try:
        now = datetime.now(timezone.utc)
        first_day_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        first_day_str = first_day_of_month.strftime("%Y-%m-%dT%H:%M:%SZ")

        # 1. Buscar chamadas com sucesso do mês atual
        monthly_url = f"{SUPABASE_URL}/rest/v1/usage_log?status=eq.SUCCESS&timestamp=gte.{first_day_str}"
        monthly_response = requests.get(monthly_url, headers=headers, timeout=10)
        if monthly_response.status_code != 200:
            return f"Erro ao acessar Supabase: HTTP {monthly_response.status_code}"
        monthly_data = monthly_response.json()

        # 2. Buscar falhas do mês atual
        failures_url = f"{SUPABASE_URL}/rest/v1/usage_log?status=neq.SUCCESS&timestamp=gte.{first_day_str}"
        failures_response = requests.get(failures_url, headers=headers, timeout=10)
        failures_data = failures_response.json() if failures_response.status_code == 200 else []

        # 3. Buscar histórico recente (últimas 5)
        last_calls_url = f"{SUPABASE_URL}/rest/v1/usage_log?order=id.desc&limit=5"
        last_calls_response = requests.get(last_calls_url, headers=headers, timeout=10)
        last_calls_data = last_calls_response.json() if last_calls_response.status_code == 200 else []

        # Processar métricas
        month_calls = len(monthly_data)
        month_tokens = sum(row.get("total_tokens") or 0 for row in monthly_data)
        month_cost = sum(float(row.get("cost") or 0.0) for row in monthly_data)
        month_failures = len(failures_data)

        # Filtrar hoje
        day_calls = 0
        day_cost = 0.0
        for row in monthly_data:
            try:
                ts_raw = row["timestamp"].replace("Z", "+00:00")
                ts_dt = datetime.fromisoformat(ts_raw)
                if ts_dt >= today_start:
                    day_calls += 1
                    day_cost += float(row.get("cost") or 0.0)
            except Exception:
                pass

        # Resumo por modelo
        models_breakdown = {}
        for row in monthly_data:
            model = row.get("model", "Desconhecido").replace("models/", "")
            cost = float(row.get("cost") or 0.0)
            if model not in models_breakdown:
                models_breakdown[model] = {"calls": 0, "cost": 0.0}
            models_breakdown[model]["calls"] += 1
            models_breakdown[model]["cost"] += cost

        # Configurações de exibição em Reais (BRL)
        usd_to_brl = 5.60
        config = load_config()
        limite_brl = config.get("LIMITE_MENSAL_REAL", 20.00)

        custo_mes_brl = month_cost * usd_to_brl
        custo_dia_brl = day_cost * usd_to_brl

        pct = (custo_mes_brl / limite_brl) * 100 if limite_brl > 0 else 0
        pct_clamped = min(pct, 100.0)
        
        if pct_clamped >= 90:
            filled_emoji = "🟥"
            embed_color = discord.Color.red()
        elif pct_clamped >= 70:
            filled_emoji = "🟨"
            embed_color = discord.Color.orange()
        else:
            filled_emoji = "🟩"
            embed_color = discord.Color.green()
            
        blocks = int(pct_clamped / 10)
        bar = (filled_emoji * blocks) + ("⬜" * (10 - blocks))

        embed = discord.Embed(
            title="📊 Meu Consumo do Gemini (Nuvem)",
            color=embed_color,
            description="Status do consumo da API do seu assistente."
        )
        
        embed.add_field(name="📅 Consumo de Hoje", value=f"• **{day_calls}** perguntas\n• **R$ {custo_dia_brl:.4f}**", inline=True)
        embed.add_field(name="🗓️ Consumo do Mês", value=f"• **{month_calls}** perguntas\n• **R$ {custo_mes_brl:.4f}**", inline=True)
        embed.add_field(name="⚠️ Falhas (Mês)", value=f"• **{month_failures}** erros", inline=True)
        
        embed.add_field(
            name=f"📈 Limite Mensal Usado ({pct:.1f}%)",
            value=f"`{bar}`\n**R$ {custo_mes_brl:.2f}** gastos de **R$ {limite_brl:.2f}** planejados",
            inline=False
        )
        
        if last_calls_data:
            last_ts = format_timestamp(last_calls_data[0]["timestamp"])
            model_name = last_calls_data[0]["model"].replace("models/", "")
            embed.add_field(name="🕒 Última pergunta respondida", value=f"**{last_ts}** ({model_name})", inline=False)
        
        if models_breakdown:
            breakdown_text = ""
            for model_name, data in models_breakdown.items():
                m_cost_brl = data["cost"] * usd_to_brl
                breakdown_text += f"• **{model_name}**: {data['calls']} perguntas | R$ {m_cost_brl:.4f}\n"
            embed.add_field(name="🤖 Resumo por Modelo (Mês)", value=breakdown_text, inline=False)

        if show_last_calls and last_calls_data:
            history_text = ""
            for i, row in enumerate(last_calls_data, 1):
                status_icon = "🟢" if row["status"] == "SUCCESS" else "🔴"
                ts = format_timestamp(row["timestamp"])
                m_name = row["model"].replace("models/", "")
                r_cost_brl = float(row.get("cost") or 0.0) * usd_to_brl
                history_text += f"{status_icon} **{ts}** - {m_name}\n  └ Custo: R$ {r_cost_brl:.4f} (${float(row.get('cost') or 0.0):.6f} USD)\n"
            embed.add_field(name="📋 Histórico Recente (Últimas 5)", value=history_text, inline=False)
            
        return embed
    except Exception as e:
        return f"Erro ao processar logs do Supabase: {e}"

class ConsumoView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)

    @discord.ui.button(label="Atualizar", style=discord.ButtonStyle.primary, emoji="🔄")
    async def refresh_callback(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await interaction.response.defer()
            embed = get_usage_summary(show_last_calls=False)
            if isinstance(embed, discord.Embed):
                await interaction.followup.edit_message(message_id=interaction.message.id, embed=embed, view=self)
            else:
                await interaction.followup.edit_message(message_id=interaction.message.id, content=embed, view=None)
        except Exception as e:
            print("Erro no refresh_callback:", e)

    @discord.ui.button(label="Ver Histórico", style=discord.ButtonStyle.secondary, emoji="📋")
    async def history_callback(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await interaction.response.defer()
            embed = get_usage_summary(show_last_calls=True)
            if isinstance(embed, discord.Embed):
                await interaction.followup.edit_message(message_id=interaction.message.id, embed=embed, view=self)
            else:
                await interaction.followup.edit_message(message_id=interaction.message.id, content=embed, view=None)
        except Exception as e:
            print("Erro no history_callback:", e)

@bot.event
async def on_ready():
    global bot_status, bot_user
    bot_status = "Online e Conectado"
    bot_user = str(bot.user)
    print(f"Bot conectado com sucesso como {bot.user}!")
    try:
        synced = await bot.tree.sync()
        print(f"Sincronizados {len(synced)} comandos de barra.")
    except Exception as e:
        print(f"Erro ao sincronizar comandos: {e}")

@bot.command(name="consumo")
async def consumo_prefix(ctx):
    result = get_usage_summary(show_last_calls=False)
    if isinstance(result, discord.Embed):
        await ctx.send(embed=result, view=ConsumoView())
    else:
        await ctx.send(result)

@bot.tree.command(name="consumo", description="Mostra o resumo de consumo e última utilização do Gemini")
async def consumo_slash(interaction: discord.Interaction):
    await interaction.response.defer()
    result = get_usage_summary(show_last_calls=False)
    if isinstance(result, discord.Embed):
        await interaction.followup.send(embed=result, view=ConsumoView())
    else:
        await interaction.followup.send(result)

def run_discord_bot():
    token = load_token()
    if not token:
        global bot_status
        bot_status = "Erro: Token do bot ausente!"
        print("TOKEN DO DISCORD BOT AUSENTE!")
        return
    
    # Criar um loop de eventos do asyncio para a thread separada
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    try:
        loop.run_until_complete(bot.start(token))
    except Exception as e:
        bot_status = f"Erro ao iniciar: {e}"
        print(f"Erro no bot: {e}")

# Iniciar o bot do Discord em segundo plano
threading.Thread(target=run_discord_bot, daemon=True).start()

# --- INTERFACE GRADIO PARA O HUGGING FACE ---
def get_status_info():
    # Retorna o status do bot e estatísticas básicas de consumo diretamente para a página web
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}"
    }
    
    try:
        now = datetime.now(timezone.utc)
        first_day_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        first_day_str = first_day_of_month.strftime("%Y-%m-%dT%H:%M:%SZ")
        
        monthly_url = f"{SUPABASE_URL}/rest/v1/usage_log?status=eq.SUCCESS&timestamp=gte.{first_day_str}"
        response = requests.get(monthly_url, headers=headers, timeout=5)
        if response.status_code == 200:
            data = response.json()
            total_calls = len(data)
            total_cost = sum(float(row.get("cost") or 0.0) for row in data)
            total_tokens = sum(row.get("total_tokens") or 0 for row in data)
            db_info = f"Conectado ao Supabase ({total_calls} requisições este mês, Custo: ${total_cost:.4f} USD)"
        else:
            db_info = f"Erro Supabase: HTTP {response.status_code}"
    except Exception as e:
        db_info = f"Erro de Conexão: {e}"

    status_html = f"""
    <div style="padding: 20px; border-radius: 10px; background-color: #1a1b26; color: #a9b1d6; border: 1px solid #414868;">
        <h2 style="color: #7aa2f7; margin-top: 0;">🤖 Painel do Bot do Discord</h2>
        <p><strong>Status do Bot:</strong> <span style="color: {'#9ece6a' if 'Online' in bot_status else '#f7768e'}; font-weight: bold;">{bot_status}</span></p>
        <p><strong>Usuário no Discord:</strong> <code>{bot_user}</code></p>
        <hr style="border-color: #414868;" />
        <p><strong>Status do Banco de Dados:</strong> {db_info}</p>
        <p style="font-size: 0.85em; color: #565f89;">Atualizado em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</p>
    </div>
    """
    return status_html

with gr.Blocks(title="Gemini Discord Bot") as demo:
    gr.Markdown("# ⚡ Monitor de Atividade - Bot Consumo Gemini")
    status_view = gr.HTML(value=get_status_info)
    
    refresh_btn = gr.Button("🔄 Atualizar Status")
    refresh_btn.click(fn=get_status_info, outputs=status_view)
    
    # Auto-refresh simples a cada 30 segundos
    gr.HTML("<script>setInterval(function(){ document.querySelector('button').click(); }, 30000);</script>")

if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0", server_port=7860)
