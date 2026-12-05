# CT KRAOS — BOT COMPLETO
# Requisitos: Python 3.10+ e discord.py 2.x
# Instalar: py -m pip install -U discord.py
#
# Antes de executar:
# 1) Cria a aplicação/bot no Discord Developer Portal.
# 2) Ativa "Server Members Intent" em Bot > Privileged Gateway Intents.
# 3) Convida o bot com os âmbitos "bot" e "applications.commands".
# 4) Permissões: Gerir canais, Gerir cargos, Ver canais, Enviar mensagens,
#    Ler histórico, Usar comandos de aplicação, Incorporar ligações.
# 5) Coloca o cargo do bot acima dos cargos que ele vai atribuir.
#
# O bot cria/atualiza a estrutura prevista sem apagar canais existentes.
# Os painéis são publicados/atualizados através de /publicar_paineis.
# Token pedido de forma oculta no arranque; nunca o partilhes.

import asyncio
import os
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
GUILD_ID_TEXT = os.getenv("GUILD_ID", "").strip()
if not TOKEN:
    raise RuntimeError("Falta a variável de ambiente DISCORD_BOT_TOKEN no Render.")
if not GUILD_ID_TEXT:
    raise RuntimeError("Falta a variável de ambiente GUILD_ID no Render.")
try:
    GUILD_ID = int(GUILD_ID_TEXT)
except ValueError as exc:
    raise RuntimeError("A variável GUILD_ID tem de conter o ID numérico do servidor Discord.") from exc

# Altera estes textos se quiseres personalizar o regulamento.
REGULAMENTO_TEXTO = (
    "📜 **REGULAMENTO OFICIAL — CT KRAOS**\n\n"
    "1. Respeitar todos os membros, adversários e equipa técnica.\n"
    "2. Não são permitidos insultos, discriminação, ameaças, assédio ou toxicidade.\n"
    "3. Cumprir horários, convocatórias e decisões desportivas da equipa técnica.\n"
    "4. Comunicar antecipadamente faltas e indisponibilidades.\n"
    "5. Jogar em equipa, respeitar posições, táticas e instruções do treinador.\n"
    "6. Não divulgar conversas, estratégias ou informação privada do clube.\n"
    "7. A direção pode aplicar medidas proporcionais em caso de incumprimento.\n\n"
    "Lê o regulamento. Quando estiveres pronto, carrega em **ACEITO O REGULAMENTO**."
)

ROLE_NAMES = [
    "👑 Presidente", "⚽ Diretor Desportivo", "🧠 Treinador Principal",
    "🧩 Treinador Adjunto", "🎖️ Capitão", "⚽ Jogador CT KRAOS",
    "📜 Em Integração", "📝 Candidato",
]
STAFF_NAMES = ROLE_NAMES[:4]
TEAM_NAMES = ROLE_NAMES[:6]
CANDIDATE_ROLE = "📝 Candidato"
INTEGRATION_ROLE = "📜 Em Integração"
PLAYER_ROLE = "⚽ Jogador CT KRAOS"

CATEGORY_CHANNELS = {
    "01 — RECRUTAMENTO": [
        ("text", "📋・candidatura-ao-clube"),
        ("text", "🎟️・marcar-entrevista"),
    ],
    "02 — INTEGRAÇÃO": [
        ("text", "📜・regulamento-oficial"),
        ("text", "✅・aceitação-do-regulamento"),
    ],
    "03 — BALNEÁRIO": [
        ("text", "📢・informações-do-clube"),
        ("text", "👥・plantel"),
        ("text", "💬・chat-da-equipa"),
        ("text", "❓・dúvidas"),
        ("text", "📅・calendário-e-treinos"),
        ("text", "📣・convocatórias"),
        ("text", "🏆・competições-e-resultados"),
        ("voice", "🎮・sala-de-treino"),
        ("voice", "🔊・sala-de-jogo"),
    ],
    "04 — DIREÇÃO": [
        ("text", "🛡️・chat-da-direção"),
        ("text", "📋・reuniões"),
        ("text", "⚖️・decisões"),
        ("text", "📈・avaliação-de-jogadores"),
        ("text", "📝・avaliação-de-candidatos"),
        ("text", "👥・gestão-do-plantel"),
        ("voice", "🎙️・sala-da-staff"),
    ],
    "05 — ENTREVISTAS PRIVADAS": [],
}

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)
guild_obj = discord.Object(id=GUILD_ID)

def staff_member(member: discord.Member) -> bool:
    return member.guild_permissions.administrator or any(
        role.name in STAFF_NAMES for role in member.roles
    )

def role_by_name(guild, name):
    return discord.utils.get(guild.roles, name=name)

async def ensure_role(guild, name):
    role = role_by_name(guild, name)
    # Migra o cargo antigo sem criar um duplicado.
    if role is None and name == "⚽ Jogador CT KRAOS":
        old_role = role_by_name(guild, "⚽ Jogador CTKRAOS")
        if old_role is not None:
            role = await old_role.edit(name=name, reason="Correção do nome oficial CT KRAOS")
    if role is None:
        role = await guild.create_role(name=name, reason="Configuração CT KRAOS")
    return role

async def ensure_category(guild, name, overwrites):
    category = discord.utils.get(guild.categories, name=name)
    if category is None:
        category = await guild.create_category(name=name, overwrites=overwrites)
    else:
        await category.edit(overwrites=overwrites)
    return category

def overwrites_for(guild, roles, access):
    everyone = guild.default_role
    if access == "public":
        return {everyone: discord.PermissionOverwrite(view_channel=True)}
    result = {everyone: discord.PermissionOverwrite(view_channel=False)}
    if access == "integration":
        names = STAFF_NAMES + [INTEGRATION_ROLE]
    elif access == "team":
        names = TEAM_NAMES
    elif access == "staff":
        names = STAFF_NAMES
    elif access == "tickets":
        names = STAFF_NAMES
    else:
        names = STAFF_NAMES
    for name in names:
        role = roles.get(name)
        if role:
            result[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                connect=True, speak=True
            )
    return result

async def get_text_channel(guild, name):
    return discord.utils.get(guild.text_channels, name=name)

async def ensure_structure(guild):
    roles = {}
    for name in ROLE_NAMES:
        roles[name] = await ensure_role(guild, name)

    access_map = {
        "01 — RECRUTAMENTO": "public",
        "02 — INTEGRAÇÃO": "integration",
        "03 — BALNEÁRIO": "team",
        "04 — DIREÇÃO": "staff",
        "05 — ENTREVISTAS PRIVADAS": "tickets",
    }
    categories = {}
    for cat_name, specs in CATEGORY_CHANNELS.items():
        cat = await ensure_category(
            guild, cat_name, overwrites_for(guild, roles, access_map[cat_name])
        )
        categories[cat_name] = cat
        for kind, channel_name in specs:
            existing = discord.utils.get(guild.channels, name=channel_name)
            if existing is None:
                if kind == "voice":
                    await guild.create_voice_channel(channel_name, category=cat)
                else:
                    await guild.create_text_channel(channel_name, category=cat)
            else:
                await existing.edit(category=cat, sync_permissions=True)

    # Recrutamento aberto a todos; ticket/canais de direção são privados.
    return roles, categories

async def set_member_role(member, add_name=None, remove_names=()):
    if add_name:
        role = role_by_name(member.guild, add_name)
        if role and role not in member.roles:
            await member.add_roles(role, reason="Progressão de recrutamento CT KRAOS")
    remove = [r for r in member.roles if r.name in remove_names]
    if remove:
        await member.remove_roles(*remove, reason="Progressão de recrutamento CT KRAOS")

class CandidateModal(discord.ui.Modal, title="Candidatura — CT KRAOS"):
    nome = discord.ui.TextInput(label="Nome do jogador", max_length=80)
    ea_id = discord.ui.TextInput(label="ID EA", max_length=80)
    idade = discord.ui.TextInput(label="Idade", placeholder="Indica a tua idade", max_length=3)
    posicao = discord.ui.TextInput(label="Posição principal", max_length=50)
    secundarias = discord.ui.TextInput(label="Posições secundárias", max_length=100, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if guild is None:
            return await interaction.followup.send("Este formulário só funciona no servidor.", ephemeral=True)

        cat = discord.utils.get(guild.categories, name="05 — ENTREVISTAS PRIVADAS")
        if cat is None:
            cat = await guild.create_category("05 — ENTREVISTAS PRIVADAS")

        bot_member = guild.me
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            bot_member: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True,
                read_message_history=True
            ),
        }
        for role_name in STAFF_NAMES:
            role = role_by_name(guild, role_name)
            if role:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )

        safe_name = "".join(c.lower() if c.isalnum() else "-" for c in interaction.user.name)
        safe_name = "-".join(part for part in safe_name.split("-") if part)[:35] or "candidato"
        channel = await guild.create_text_channel(
            name=f"candidatura-{safe_name}", category=cat, overwrites=overwrites,
            topic=f"Candidatura de {interaction.user} | ID {interaction.user.id}"
        )
        # O Discord não permite que o bot atribua cargos ao proprietário do servidor.
        # O proprietário mantém acesso ao ticket e a candidatura continua normalmente.
        if interaction.user.id != guild.owner_id:
            await set_member_role(interaction.user, CANDIDATE_ROLE)

        embed = discord.Embed(
            title="Nova candidatura — CT KRAOS",
            description=f"Candidato: {interaction.user.mention}\nID Discord: `{interaction.user.id}`",
            color=discord.Color.blue()
        )
        embed.add_field(name="Nome do jogador", value=str(self.nome), inline=False)
        embed.add_field(name="ID EA", value=str(self.ea_id), inline=True)
        embed.add_field(name="Idade", value=str(self.idade), inline=True)
        embed.add_field(name="Posição principal", value=str(self.posicao), inline=True)
        embed.add_field(name="Posições secundárias", value=str(self.secundarias) or "Não indicado", inline=False)
        embed.set_footer(text="A direção pode aprovar, rejeitar ou pedir marcação de entrevista.")
        await channel.send(
            content=(f"{interaction.user.mention} A tua candidatura foi recebida. "
                     "A direção irá analisá-la. Se for aprovada, aparecerá aqui a opção para marcar entrevista.") ,
            embed=embed
        )

        staff_channel = await get_text_channel(guild, "📝・avaliação-de-candidatos")
        if staff_channel is None:
            staff_channel = await guild.create_text_channel(
                "📝・avaliação-de-candidatos",
                category=discord.utils.get(guild.categories, name="04 — DIREÇÃO")
            )
        staff_embed = discord.Embed(
            title="Candidatura para avaliação — CT KRAOS",
            description=(f"Candidato: {interaction.user.mention}\n"
                         f"Nome: **{self.nome}** | ID EA: **{self.ea_id}**\n"
                         f"Idade: **{self.idade}** | Posição: **{self.posicao}**\n"
                         f"Secundárias: **{self.secundarias or 'Não indicado'}**\n"
                         f"[Abrir canal privado da candidatura](https://discord.com/channels/{guild.id}/{channel.id})"),
            color=discord.Color.gold()
        )
        staff_embed.set_footer(text=f"ticket_id={channel.id}")
        await staff_channel.send(embed=staff_embed, view=ApplicationStaffView())
        await interaction.followup.send(
            f"Candidatura enviada! A direção continuará o processo em {channel.mention}.",
            ephemeral=True
        )

class ScheduleModal(discord.ui.Modal, title="Marcar entrevista"):
    disponibilidade = discord.ui.TextInput(
        label="Dias e horários em que estás disponível",
        style=discord.TextStyle.paragraph, max_length=400,
        placeholder="Ex.: terça depois das 20h; quinta entre 19h e 22h"
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not isinstance(interaction.channel, discord.TextChannel):
            return await interaction.response.send_message("Usa este formulário no teu canal privado.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        staff_channel = await get_text_channel(interaction.guild, "📝・avaliação-de-candidatos")
        if staff_channel:
            await staff_channel.send(
                f"📅 **Pedido de disponibilidade para entrevista**\n"
                f"Candidato: {interaction.user.mention}\n"
                f"Canal privado: {interaction.channel.mention}\n"
                f"Disponibilidade: {self.disponibilidade}",
                view=AvailabilityStaffView()
            )
        await interaction.channel.send(
            f"📅 {interaction.user.mention}, recebemos a tua disponibilidade. "
            "A direção irá confirmar a data e a hora neste canal."
        )
        await interaction.followup.send("Disponibilidade enviada à direção.", ephemeral=True)

class TicketCandidateView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Marcar entrevista", style=discord.ButtonStyle.primary, emoji="📅", custom_id="ctk:request_interview")
    async def schedule(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ScheduleModal())

class ConfirmInterviewModal(discord.ui.Modal, title="Confirmar entrevista"):
    def __init__(self, ticket_id: int):
        super().__init__()
        self.ticket_id = ticket_id
        self.data = discord.ui.TextInput(label="Data", placeholder="Ex.: 12/12/2026", max_length=30)
        self.time = discord.ui.TextInput(label="Hora (Portugal continental)", placeholder="Ex.: 21:00", max_length=20)
        self.place = discord.ui.TextInput(label="Local / plataforma", default="Discord — canal de voz CT KRAOS", max_length=100)
        self.add_item(self.data)
        self.add_item(self.time)
        self.add_item(self.place)

    async def on_submit(self, interaction: discord.Interaction):
        if not staff_member(interaction.user):
            return await interaction.response.send_message("Só a direção pode confirmar entrevistas.", ephemeral=True)
        # Acknowledge the modal immediately; channel fetch/send can take longer than 3 seconds.
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            ticket = interaction.guild.get_channel(self.ticket_id)
            if ticket is None:
                ticket = await interaction.guild.fetch_channel(self.ticket_id)
            if not isinstance(ticket, discord.TextChannel):
                return await interaction.followup.send("Não encontrei o canal privado desta candidatura.", ephemeral=True)
            await ticket.send(
                f"📅 **ENTREVISTA PROPOSTA — CT KRAOS**\n"
                f"**Data:** {self.data.value}\n**Hora:** {self.time.value}\n**Local:** {self.place.value}\n\n"
                "Por favor, responde neste canal se aceitas esta data e hora."
            )
            await interaction.followup.send("Proposta de entrevista enviada ao candidato no canal privado.", ephemeral=True)
            print(f"CTK_INTERVIEW_PROPOSAL_SENT ticket={self.ticket_id} by={interaction.user.id}")
        except Exception as exc:
            print(f"CTK_INTERVIEW_MODAL_SUBMIT_ERROR ticket={self.ticket_id}: {type(exc).__name__}: {exc}")
            await interaction.followup.send("Não foi possível enviar a proposta. Consulta os logs do bot.", ephemeral=True)


class AvailabilityStaffView(discord.ui.View):
    """Vista persistente global. Obtém o ticket a partir da mensagem clicada."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Marcar entrevista", style=discord.ButtonStyle.primary,
        emoji="📅", custom_id="ctk:availability_confirm"
    )
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Intencionalmente vazio: o evento global on_interaction trata este custom_id.
        # Assim não existem dois handlers a tentar responder à mesma interação.
        return


def ticket_id_from_availability_message(message: discord.Message):
    import re
    match = re.search(r"Canal privado:\s*<#(\d+)>", message.content or "")
    return int(match.group(1)) if match else None


class ApplicationStaffView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def get_ticket_id(self, interaction: discord.Interaction):
        if not interaction.message or not interaction.message.embeds:
            return None
        footer = interaction.message.embeds[0].footer.text or ""
        if footer.startswith("ticket_id="):
            try:
                return int(footer.split("=", 1)[1])
            except ValueError:
                return None
        return None

    @discord.ui.button(label="Aprovar candidatura", style=discord.ButtonStyle.success, custom_id="ctk:approve")
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not staff_member(interaction.user):
            return await interaction.response.send_message("Só a direção pode aprovar candidaturas.", ephemeral=True)
        ticket_id = self.get_ticket_id(interaction)
        ticket = interaction.guild.get_channel(ticket_id) if ticket_id else None
        if not isinstance(ticket, discord.TextChannel):
            return await interaction.response.send_message("Não encontrei o canal privado desta candidatura.", ephemeral=True)
        member_id = None
        if ticket.topic and "ID " in ticket.topic:
            try:
                member_id = int(ticket.topic.rsplit("ID ", 1)[1])
            except ValueError:
                pass
        member = interaction.guild.get_member(member_id) if member_id else None
        await interaction.response.defer(ephemeral=True, thinking=True)
        if member and member.id != interaction.guild.owner_id:
            try:
                await set_member_role(member, INTEGRATION_ROLE, (CANDIDATE_ROLE,))
            except discord.Forbidden:
                return await interaction.followup.send(
                    "A candidatura foi aprovada, mas não consegui atribuir o cargo Em Integração. Verifica a hierarquia e a permissão Gerir cargos.",
                    ephemeral=True
                )
        await ticket.send(
            "✅ **A tua candidatura foi aprovada!**\n"
            "A próxima etapa é marcar a entrevista. Usa o botão abaixo para indicar a tua disponibilidade.",
            view=TicketCandidateView()
        )
        await interaction.message.edit(content=f"✅ Candidatura aprovada por {interaction.user.mention}.", view=None)
        note = " O cargo Em Integração não é atribuído automaticamente à conta proprietária do servidor." if member and member.id == interaction.guild.owner_id else ""
        await interaction.followup.send("Candidatura aprovada. O candidato já pode marcar a entrevista." + note, ephemeral=True)

    @discord.ui.button(label="Rejeitar candidatura", style=discord.ButtonStyle.danger, custom_id="ctk:reject")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not staff_member(interaction.user):
            return await interaction.response.send_message("Só a direção pode rejeitar candidaturas.", ephemeral=True)
        ticket_id = self.get_ticket_id(interaction)
        ticket = interaction.guild.get_channel(ticket_id) if ticket_id else None
        if isinstance(ticket, discord.TextChannel):
            await ticket.send("A direção decidiu não avançar com a tua candidatura. Obrigado pelo teu interesse na CT KRAOS.")
        await interaction.response.edit_message(content=f"❌ Candidatura rejeitada por {interaction.user.mention}.", embed=None, view=None)


class RecruitmentPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Preencher candidatura", style=discord.ButtonStyle.success, emoji="📝", custom_id="ctk:apply")
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CandidateModal())

class RulesAcceptanceView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="ACEITO O REGULAMENTO", style=discord.ButtonStyle.success, emoji="✅", custom_id="ctk:accept_rules")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if not isinstance(member, discord.Member):
            return await interaction.response.send_message("Não foi possível identificar o membro.", ephemeral=True)
        if role_by_name(member.guild, INTEGRATION_ROLE) not in member.roles:
            return await interaction.response.send_message(
                "Este passo só está disponível a membros em integração, após aprovação da direção.",
                ephemeral=True
            )
        await set_member_role(member, PLAYER_ROLE, (INTEGRATION_ROLE, CANDIDATE_ROLE))
        await interaction.response.send_message(
            "✅ Regulamento aceite. Bem-vindo ao plantel CT KRAOS!",
            ephemeral=True
        )

async def upsert_panel(channel, marker, content, view):
    async for msg in channel.history(limit=50):
        if msg.author.id == bot.user.id and marker in (msg.content or ""):
            await msg.edit(content=content, view=view)
            return
    await channel.send(content, view=view)

_startup_views_registered = False

@bot.event
async def on_interaction(interaction: discord.Interaction):
    """Router global para o botão de marcar entrevista, incluindo mensagens antigas.

    Não depende do ViewStore/persistent view do discord.py: lê o custom_id diretamente
    da interação recebida pelo Gateway e responde ao Discord sem operações de rede prévias.
    """
    try:
        data = interaction.data or {}
        custom_id = data.get("custom_id") if isinstance(data, dict) else None
        if interaction.type != discord.InteractionType.component or custom_id != "ctk:availability_confirm":
            return

        print(f"CTK_MARK_INTERACTION_RECEIVED interaction={interaction.id} user={interaction.user.id}")
        if not staff_member(interaction.user):
            await interaction.response.send_message("Só a Direção pode marcar entrevistas.", ephemeral=True)
            return

        ticket_id = ticket_id_from_availability_message(interaction.message) if interaction.message else None
        if not ticket_id:
            await interaction.response.send_message(
                "Não consegui identificar o canal privado nesta mensagem. Confirma que é um pedido de disponibilidade.",
                ephemeral=True
            )
            print(f"CTK_MARK_NO_TICKET interaction={interaction.id}")
            return

        # send_modal must be the first acknowledgement; do not defer or fetch channels first.
        await interaction.response.send_modal(ConfirmInterviewModal(ticket_id))
        print(f"CTK_MARK_MODAL_SENT interaction={interaction.id} ticket={ticket_id}")
    except discord.InteractionResponded:
        print(f"CTK_MARK_ALREADY_ACKNOWLEDGED interaction={interaction.id}")
    except Exception as exc:
        print(f"CTK_MARK_ROUTER_ERROR interaction={interaction.id}: {type(exc).__name__}: {exc}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message("Ocorreu um erro ao abrir a marcação. A direção deve consultar os logs.", ephemeral=True)
        except Exception as response_exc:
            print(f"CTK_MARK_ERROR_RESPONSE_FAILED interaction={interaction.id}: {type(response_exc).__name__}: {response_exc}")

@bot.event
async def on_ready():
    global _startup_views_registered
    print(f"Ligado como {bot.user} ({bot.user.id})")

    # Sincroniza os comandos diretamente no servidor configurado.
    # Não consulta canais nem depende da cache do servidor durante o arranque.
    try:
        synced = await bot.tree.sync(guild=guild_obj)
        print(f"COMANDOS SINCRONIZADOS: {len(synced)}")
        print("COMANDOS: " + ", ".join(command.name for command in synced))
    except Exception as exc:
        print(f"ERRO NA SINCRONIZAÇÃO DOS COMANDOS: {type(exc).__name__}: {exc}")

    if not _startup_views_registered:
        bot.add_view(RecruitmentPanel())
        bot.add_view(ApplicationStaffView())
        bot.add_view(TicketCandidateView())
        bot.add_view(RulesAcceptanceView())
        _startup_views_registered = True
        print("VISTAS PERSISTENTES REGISTADAS: recrutamento, candidatura, ticket e regulamento")

    print("BOT PRONTO: botões de disponibilidade registados para mensagens antigas e novas.")

@bot.tree.command(name="configurar", description="Cria/atualiza a estrutura e permissões CT KRAOS", guild=guild_obj)
@app_commands.checks.has_permissions(administrator=True)
async def configurar(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    roles, cats = await ensure_structure(interaction.guild)
    await interaction.followup.send(
        "Estrutura e permissões configuradas. Não foram apagados canais existentes.",
        ephemeral=True
    )

@bot.tree.command(name="publicar_paineis", description="Publica os painéis de candidatura e regulamento", guild=guild_obj)
@app_commands.checks.has_permissions(administrator=True)
async def publicar_paineis(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    recruitment = await get_text_channel(guild, "📋・candidatura-ao-clube")
    rules = await get_text_channel(guild, "📜・regulamento-oficial")
    acceptance = await get_text_channel(guild, "✅・aceitação-do-regulamento")
    if not recruitment or not rules or not acceptance:
        return await interaction.followup.send(
            "Faltam canais. Executa primeiro /configurar.", ephemeral=True
        )
    await upsert_panel(
        recruitment, "[CTKRAOS_RECRUITMENT_PANEL]",
        "[CTKRAOS_RECRUITMENT_PANEL]\n⚽ **CT KRAOS — RECRUTAMENTO OFICIAL**\n"
        "Preenche a candidatura. A direção analisará os dados e continuará o processo de entrevista.",
        RecruitmentPanel()
    )
    await upsert_panel(
        rules, "[CTKRAOS_RULES_TEXT]", "[CTKRAOS_RULES_TEXT]\n" + REGULAMENTO_TEXTO, None
    )
    await upsert_panel(
        acceptance, "[CTKRAOS_RULES_ACCEPT]",
        "Depois de leres o regulamento, confirma a tua aceitação aqui.",
        RulesAcceptanceView()
    )
    await interaction.followup.send(
        "Painéis publicados/atualizados. O formulário de candidatura, respostas adicionais, "
        "pedido de marcação, aprovação/rejeição e aceitação do regulamento estão ativos.",
        ephemeral=True
    )


@bot.tree.command(name="recuperar_entrevistas", description="Corrige cartões antigos e ativa marcação nos pedidos de disponibilidade recebidos", guild=guild_obj)
async def recuperar_entrevistas(interaction: discord.Interaction):
    if not staff_member(interaction.user):
        return await interaction.response.send_message("Só a Direção pode executar esta ação.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = await get_text_channel(interaction.guild, "📝・avaliação-de-candidatos")
    if channel is None:
        return await interaction.followup.send("Não encontrei o canal de avaliação de candidatos.", ephemeral=True)
    availability_updated = 0
    application_fixed = 0
    missing = 0
    async for message in channel.history(limit=1000):
        if message.author.id != bot.user.id:
            continue
        content = message.content or ""
        # Pedidos antigos de disponibilidade: acrescenta o botão só aqui.
        if "Pedido de disponibilidade para entrevista" in content:
            ticket_id = ticket_id_from_availability_message(message)
            if not ticket_id:
                missing += 1
                continue
            ticket = interaction.guild.get_channel(ticket_id)
            if not isinstance(ticket, discord.TextChannel):
                missing += 1
                continue
            await message.edit(view=AvailabilityStaffView())
            availability_updated += 1
            continue
        # Cartões de candidatura: remove o botão de entrevista indevido,
        # mantendo apenas Aprovar e Rejeitar.
        if message.embeds and (message.embeds[0].title or "").startswith("Candidatura para avaliação"):
            footer = message.embeds[0].footer.text or ""
            if footer.startswith("ticket_id="):
                await message.edit(view=ApplicationStaffView())
                application_fixed += 1
    await interaction.followup.send(
        f"Correção concluída. Pedidos de disponibilidade atualizados: **{availability_updated}**. "
        f"Cartões de candidatura corrigidos (sem botão de entrevista): **{application_fixed}**."
        + (f" Não foi possível associar {missing} pedido(s) a um canal privado." if missing else ""),
        ephemeral=True
    )


@bot.tree.command(name="fechar_ticket", description="Fecha e arquiva o canal privado atual", guild=guild_obj)
@app_commands.checks.has_permissions(manage_channels=True)
async def fechar_ticket(interaction: discord.Interaction):
    channel = interaction.channel
    if not isinstance(channel, discord.TextChannel) or channel.category is None or channel.category.name != "05 — ENTREVISTAS PRIVADAS":
        return await interaction.response.send_message("Este canal não é um ticket de entrevista.", ephemeral=True)
    if not staff_member(interaction.user):
        return await interaction.response.send_message("Só a direção pode fechar tickets.", ephemeral=True)
    await interaction.response.send_message("Ticket fechado pela direção. O canal será eliminado em 5 segundos.")
    await asyncio.sleep(5)
    await channel.delete(reason=f"Ticket fechado por {interaction.user}")

@configurar.error
@publicar_paineis.error
async def admin_command_error(interaction: discord.Interaction, error):
    if interaction.response.is_done():
        await interaction.followup.send(f"Não foi possível executar: {error}", ephemeral=True)
    else:
        await interaction.response.send_message(f"Não foi possível executar: {error}", ephemeral=True)

bot.run(TOKEN)
