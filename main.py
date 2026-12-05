"""CT KRAOS BOT — implementação nova, independente do código anterior.
Python 3.11+ | discord.py 2.5+
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from datetime import datetime
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

# ── Configuração ──────────────────────────────────────────────────────────────
TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
GUILD_ID_RAW = os.getenv("GUILD_ID", "").strip()
if not TOKEN:
    raise RuntimeError("Variável DISCORD_BOT_TOKEN em falta no Render.")
if not GUILD_ID_RAW.isdigit():
    raise RuntimeError("GUILD_ID tem de ser o ID numérico do servidor Discord.")
GUILD_ID = int(GUILD_ID_RAW)
GUILD_REF = discord.Object(id=GUILD_ID)

ROLE_NAMES = [
    "👑 Presidente", "⚽ Diretor Desportivo", "🧠 Treinador Principal",
    "🧩 Treinador Adjunto", "🎖️ Capitão", "⚽ Jogador CT KRAOS",
    "📜 Em Integração", "📝 Candidato",
]
STAFF_ROLES = ROLE_NAMES[:4]
TEAM_ROLES = ROLE_NAMES[:6]
CANDIDATE_ROLE = "📝 Candidato"
INTEGRATION_ROLE = "📜 Em Integração"
PLAYER_ROLE = "⚽ Jogador CT KRAOS"

CAT_RECRUIT = "01 — RECRUTAMENTO"
CAT_INTEGRATION = "02 — INTEGRAÇÃO"
CAT_TEAM = "03 — BALNEÁRIO"
CAT_STAFF = "04 — DIREÇÃO"
CAT_TICKETS = "05 — ENTREVISTAS PRIVADAS"
CH_APPLY = "📋・candidatura-ao-clube"
CH_INTERVIEW_INFO = "🎟️・marcar-entrevista"
CH_RULES = "📜・regulamento-oficial"
CH_RULES_ACCEPT = "✅・aceitação-do-regulamento"
CH_STAFF_CANDIDATES = "📝・avaliação-de-candidatos"

REGULAMENTO = (
    "📜 **REGULAMENTO OFICIAL — CT KRAOS**\n\n"
    "1. Respeitar todos os membros, adversários e equipa técnica.\n"
    "2. Não são permitidos insultos, discriminação, ameaças, assédio ou toxicidade.\n"
    "3. Cumprir horários, convocatórias e decisões desportivas da equipa técnica.\n"
    "4. Comunicar antecipadamente faltas e indisponibilidades.\n"
    "5. Jogar em equipa e respeitar posições, táticas e instruções do treinador.\n"
    "6. Não divulgar conversas, estratégias ou informação privada do clube.\n"
    "7. A direção pode aplicar medidas proporcionais em caso de incumprimento.\n\n"
    "Depois de leres, carrega em **ACEITO O REGULAMENTO**."
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ct-kraos")

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True


# ── Utilitários ───────────────────────────────────────────────────────────────
def get_role(guild: discord.Guild, name: str) -> Optional[discord.Role]:
    return discord.utils.get(guild.roles, name=name)


def is_staff(member: discord.Member) -> bool:
    return member.guild_permissions.administrator or any(r.name in STAFF_ROLES for r in member.roles)


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text or "candidato")[:35]


def ticket_id_from_message(message: discord.Message) -> Optional[int]:
    match = re.search(r"Canal privado:\s*<#(\d+)>", message.content or "")
    return int(match.group(1)) if match else None


async def find_text(guild: discord.Guild, name: str) -> Optional[discord.TextChannel]:
    return discord.utils.get(guild.text_channels, name=name)


async def find_category(guild: discord.Guild, name: str) -> discord.CategoryChannel:
    category = discord.utils.get(guild.categories, name=name)
    if category is None:
        category = await guild.create_category(name)
    return category


async def send_ephemeral(interaction: discord.Interaction, content: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True)
    else:
        await interaction.response.send_message(content, ephemeral=True)


# ── Views persistentes ───────────────────────────────────────────────────────
class RecruitmentView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Preencher candidatura", style=discord.ButtonStyle.success,
                       emoji="📝", custom_id="ctk:v2:apply")
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ApplicationModal())


class CandidateTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Indicar disponibilidade", style=discord.ButtonStyle.primary,
                       emoji="📅", custom_id="ctk:v2:availability")
    async def availability(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not isinstance(interaction.channel, discord.TextChannel):
            return await send_ephemeral(interaction, "Este botão só funciona no canal privado da candidatura.")
        await interaction.response.send_modal(AvailabilityModal())


class StaffApplicationView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def ticket_id(self, interaction: discord.Interaction) -> Optional[int]:
        msg = interaction.message
        if not msg or not msg.embeds:
            return None
        footer = msg.embeds[0].footer.text or ""
        match = re.fullmatch(r"ticket_id=(\d+)", footer)
        return int(match.group(1)) if match else None

    @discord.ui.button(label="Aprovar", style=discord.ButtonStyle.success,
                       emoji="✅", custom_id="ctk:v2:approve")
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            return await send_ephemeral(interaction, "Só a Direção pode aprovar candidaturas.")
        tid = self.ticket_id(interaction)
        ticket = interaction.guild.get_channel(tid) if tid else None
        if not isinstance(ticket, discord.TextChannel):
            return await send_ephemeral(interaction, "Não encontrei o canal privado desta candidatura.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        member_id = None
        if ticket.topic and "ID " in ticket.topic:
            try:
                member_id = int(ticket.topic.rsplit("ID ", 1)[1])
            except ValueError:
                pass
        member = interaction.guild.get_member(member_id) if member_id else None
        if member and member.id != interaction.guild.owner_id:
            integration = get_role(interaction.guild, INTEGRATION_ROLE)
            candidate = get_role(interaction.guild, CANDIDATE_ROLE)
            try:
                if integration:
                    await member.add_roles(integration, reason="Candidatura CT KRAOS aprovada")
                if candidate and candidate in member.roles:
                    await member.remove_roles(candidate, reason="Candidatura aprovada")
            except discord.Forbidden:
                await interaction.followup.send("Aprovação registada, mas não consegui alterar os cargos. Verifica a hierarquia do bot.", ephemeral=True)
        await ticket.send(
            "✅ **A tua candidatura foi aprovada!**\n"
            "A próxima etapa é indicar os teus dias e horários disponíveis. Carrega no botão abaixo.",
            view=CandidateTicketView()
        )
        await interaction.message.edit(content=f"✅ Candidatura aprovada por {interaction.user.mention}.", view=None)
        await interaction.followup.send("Candidatura aprovada. O candidato já pode indicar a disponibilidade.", ephemeral=True)

    @discord.ui.button(label="Rejeitar", style=discord.ButtonStyle.danger,
                       emoji="❌", custom_id="ctk:v2:reject")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            return await send_ephemeral(interaction, "Só a Direção pode rejeitar candidaturas.")
        tid = self.ticket_id(interaction)
        ticket = interaction.guild.get_channel(tid) if tid else None
        if isinstance(ticket, discord.TextChannel):
            await ticket.send("A Direção decidiu não avançar com a tua candidatura. Obrigado pelo interesse na CT KRAOS.")
        await interaction.response.edit_message(content=f"❌ Candidatura rejeitada por {interaction.user.mention}.", embed=None, view=None)


class AvailabilityStaffView(discord.ui.View):
    """Cada mensagem recebe uma vista persistente associada ao seu ticket."""
    def __init__(self, ticket_id: int):
        super().__init__(timeout=None)
        self.ticket_id = int(ticket_id)
        self.children[0].custom_id = f"ctk:v2:schedule:{self.ticket_id}"

    @discord.ui.button(label="Marcar entrevista", style=discord.ButtonStyle.primary, emoji="📅")
    async def confirm_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            return await send_ephemeral(interaction, "Só a Direção pode marcar entrevistas.")
        await interaction.response.send_modal(ScheduleInterviewModal(self.ticket_id))


class CandidateDecisionView(discord.ui.View):
    def __init__(self, ticket_id: int):
        super().__init__(timeout=None)
        self.ticket_id = int(ticket_id)
        self.children[0].custom_id = f"ctk:v2:acceptdate:{self.ticket_id}"
        self.children[1].custom_id = f"ctk:v2:declinedate:{self.ticket_id}"

    async def check_candidate(self, interaction: discord.Interaction) -> bool:
        return isinstance(interaction.channel, discord.TextChannel) and interaction.channel.id == self.ticket_id

    @discord.ui.button(label="Aceito a data", style=discord.ButtonStyle.success, emoji="✅")
    async def accept_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.check_candidate(interaction):
            return await send_ephemeral(interaction, "Esta confirmação pertence a outro canal de candidatura.")
        await interaction.response.edit_message(content=(interaction.message.content or "") + "\n\n✅ **O candidato confirmou a entrevista.**", view=None)
        staff = await find_text(interaction.guild, CH_STAFF_CANDIDATES)
        if staff:
            await staff.send(f"✅ {interaction.user.mention} confirmou a entrevista no canal {interaction.channel.mention}.")

    @discord.ui.button(label="Não posso nessa data", style=discord.ButtonStyle.danger, emoji="📩")
    async def decline_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.check_candidate(interaction):
            return await send_ephemeral(interaction, "Esta confirmação pertence a outro canal de candidatura.")
        await interaction.response.send_modal(AlternativeDateModal(self.ticket_id))


class RulesView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="ACEITO O REGULAMENTO", style=discord.ButtonStyle.success,
                       emoji="✅", custom_id="ctk:v2:accept_rules")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not isinstance(interaction.user, discord.Member):
            return await send_ephemeral(interaction, "Não consegui identificar o membro.")
        integration = get_role(interaction.guild, INTEGRATION_ROLE)
        player = get_role(interaction.guild, PLAYER_ROLE)
        candidate = get_role(interaction.guild, CANDIDATE_ROLE)
        if not integration or integration not in interaction.user.roles:
            return await send_ephemeral(interaction, "Este passo só está disponível após aprovação da Direção.")
        try:
            if player:
                await interaction.user.add_roles(player, reason="Regulamento CT KRAOS aceite")
            await interaction.user.remove_roles(integration, reason="Integração concluída")
            if candidate and candidate in interaction.user.roles:
                await interaction.user.remove_roles(candidate, reason="Integração concluída")
        except discord.Forbidden:
            return await send_ephemeral(interaction, "Não consegui atualizar os cargos. Verifica a hierarquia do bot.")
        await send_ephemeral(interaction, "✅ Regulamento aceite. Bem-vindo ao plantel CT KRAOS!")


# ── Modais ───────────────────────────────────────────────────────────────────
class ApplicationModal(discord.ui.Modal, title="Candidatura — CT KRAOS"):
    player_name = discord.ui.TextInput(label="Nome do jogador", max_length=80)
    ea_id = discord.ui.TextInput(label="ID EA", max_length=80)
    age = discord.ui.TextInput(label="Idade", placeholder="Indica a tua idade", max_length=3)
    position = discord.ui.TextInput(label="Posição principal", max_length=50)
    secondary = discord.ui.TextInput(label="Posições secundárias", required=False, max_length=100)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if guild is None:
            return await interaction.followup.send("Este formulário só funciona no servidor.", ephemeral=True)
        category = await find_category(guild, CAT_TICKETS)
        bot_member = guild.me or guild.get_member(bot.user.id)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        }
        if bot_member:
            overwrites[bot_member] = discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, read_message_history=True)
        for role_name in STAFF_ROLES:
            role = get_role(guild, role_name)
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        channel = await guild.create_text_channel(
            name=f"candidatura-{slug(interaction.user.display_name)}", category=category,
            overwrites=overwrites, topic=f"Candidatura de {interaction.user} | ID {interaction.user.id}"
        )
        candidate_role = get_role(guild, CANDIDATE_ROLE)
        if candidate_role and interaction.user.id != guild.owner_id:
            try:
                await interaction.user.add_roles(candidate_role, reason="Nova candidatura CT KRAOS")
            except discord.Forbidden:
                log.warning("Não foi possível atribuir o cargo de candidato a %s", interaction.user.id)
        embed = discord.Embed(title="Nova candidatura — CT KRAOS", color=discord.Color.blue())
        embed.description = f"Candidato: {interaction.user.mention}\nID Discord: `{interaction.user.id}`"
        embed.add_field(name="Nome do jogador", value=str(self.player_name), inline=False)
        embed.add_field(name="ID EA", value=str(self.ea_id), inline=True)
        embed.add_field(name="Idade", value=str(self.age), inline=True)
        embed.add_field(name="Posição principal", value=str(self.position), inline=True)
        embed.add_field(name="Posições secundárias", value=str(self.secondary) or "Não indicado", inline=False)
        await channel.send(f"{interaction.user.mention} recebemos a tua candidatura. A Direção irá analisá-la.", embed=embed)
        staff_channel = await find_text(guild, CH_STAFF_CANDIDATES)
        if staff_channel is None:
            staff_category = await find_category(guild, CAT_STAFF)
            staff_channel = await guild.create_text_channel(CH_STAFF_CANDIDATES, category=staff_category)
        staff_embed = discord.Embed(
            title="Candidatura para avaliação — CT KRAOS",
            description=(f"Candidato: {interaction.user.mention}\nNome: **{self.player_name}** | ID EA: **{self.ea_id}**\n"
                         f"Idade: **{self.age}** | Posição: **{self.position}**\n"
                         f"Secundárias: **{self.secondary or 'Não indicado'}**\n"
                         f"[Abrir canal privado](https://discord.com/channels/{guild.id}/{channel.id})"),
            color=discord.Color.gold()
        )
        staff_embed.set_footer(text=f"ticket_id={channel.id}")
        await staff_channel.send(embed=staff_embed, view=StaffApplicationView())
        await interaction.followup.send(f"Candidatura enviada. A Direção continuará o processo em {channel.mention}.", ephemeral=True)


class AvailabilityModal(discord.ui.Modal, title="Disponibilidade para entrevista"):
    availability = discord.ui.TextInput(label="Dias e horários disponíveis", style=discord.TextStyle.paragraph,
                                        placeholder="Ex.: terça depois das 20h; quinta entre 19h e 22h", max_length=400)

    async def on_submit(self, interaction: discord.Interaction):
        if not isinstance(interaction.channel, discord.TextChannel):
            return await send_ephemeral(interaction, "Usa este formulário no canal privado da candidatura.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        staff = await find_text(interaction.guild, CH_STAFF_CANDIDATES)
        if not staff:
            return await interaction.followup.send("Não encontrei o canal de avaliação da Direção.", ephemeral=True)
        msg = await staff.send(
            f"📅 **Pedido de disponibilidade para entrevista**\nCandidato: {interaction.user.mention}\n"
            f"Canal privado: {interaction.channel.mention}\nDisponibilidade: {self.availability}"
        )
        view = AvailabilityStaffView(interaction.channel.id)
        await msg.edit(view=view)
        bot.add_view(view, message_id=msg.id)
        await interaction.channel.send(f"📅 {interaction.user.mention}, recebemos a tua disponibilidade. A Direção irá indicar a data e a hora neste canal.")
        await interaction.followup.send("Disponibilidade enviada à Direção.", ephemeral=True)


class ScheduleInterviewModal(discord.ui.Modal, title="Marcar entrevista CT KRAOS"):
    def __init__(self, ticket_id: int):
        super().__init__()
        self.ticket_id = int(ticket_id)
        self.date = discord.ui.TextInput(label="Data", placeholder="Ex.: 12/12/2026", max_length=30)
        self.time = discord.ui.TextInput(label="Hora (Portugal continental)", placeholder="Ex.: 21:00", max_length=20)
        self.platform = discord.ui.TextInput(label="Local / plataforma", default="Sala de voz privada CT KRAOS", max_length=100)
        self.add_item(self.date)
        self.add_item(self.time)
        self.add_item(self.platform)

    async def on_submit(self, interaction: discord.Interaction):
        if not is_staff(interaction.user):
            return await send_ephemeral(interaction, "Só a Direção pode marcar entrevistas.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        ticket = guild.get_channel(self.ticket_id)
        if not isinstance(ticket, discord.TextChannel):
            return await interaction.followup.send("Não encontrei o canal privado do candidato.", ephemeral=True)
        # Descobrir o candidato pelo overwrite do ticket.
        candidate = next((target for target in ticket.overwrites
                          if isinstance(target, discord.Member) and not is_staff(target)), None)
        category = await find_category(guild, CAT_TICKETS)
        voice_name = f"entrevista-{slug(ticket.name.replace('candidatura-', ''))}"[:90]
        voice = discord.utils.get(category.voice_channels, name=voice_name)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True),
        }
        if candidate:
            overwrites[candidate] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)
        for role_name in STAFF_ROLES:
            role = get_role(guild, role_name)
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)
        if voice is None:
            voice = await guild.create_voice_channel(voice_name, category=category, overwrites=overwrites)
        else:
            await voice.edit(overwrites=overwrites)
        mention = candidate.mention if candidate else "candidato"
        confirmation = (
            f"📅 **ENTREVISTA AGENDADA — CT KRAOS**\n{mention}\n"
            f"**Data:** {self.date}\n**Hora:** {self.time}\n**Local:** {self.platform}\n"
            f"**Sala de voz:** {voice.mention}\n\nConfirma se aceitas esta data."
        )
        msg = await ticket.send(confirmation, view=CandidateDecisionView(ticket.id))
        decision_view = CandidateDecisionView(ticket.id)
        await msg.edit(view=decision_view)
        bot.add_view(decision_view, message_id=msg.id)
        await interaction.followup.send(f"Entrevista agendada. Foi criada a sala privada {voice.mention} e enviada a confirmação ao candidato.", ephemeral=True)


class AlternativeDateModal(discord.ui.Modal, title="Propor outra data"):
    def __init__(self, ticket_id: int):
        super().__init__()
        self.ticket_id = int(ticket_id)
        self.alternative = discord.ui.TextInput(label="Dias/horários alternativos", style=discord.TextStyle.paragraph,
                                                placeholder="Indica quando podes realizar a entrevista", max_length=300)
        self.add_item(self.alternative)

    async def on_submit(self, interaction: discord.Interaction):
        if not isinstance(interaction.channel, discord.TextChannel) or interaction.channel.id != self.ticket_id:
            return await send_ephemeral(interaction, "Este pedido pertence a outro canal.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        staff = await find_text(interaction.guild, CH_STAFF_CANDIDATES)
        if staff:
            await staff.send(f"📩 {interaction.user.mention} não pode na data proposta. Alternativas: **{self.alternative}**. Canal: {interaction.channel.mention}")
        await interaction.channel.send(f"📩 {interaction.user.mention}, enviámos as tuas alternativas à Direção.")
        await interaction.followup.send("Alternativas enviadas à Direção.", ephemeral=True)


# ── Bot e ciclo de vida ──────────────────────────────────────────────────────
class CTKraosBot(commands.Bot):
    async def setup_hook(self):
        # Registo único por arranque; evita sincronizações repetidas em on_ready.
        self.add_view(RecruitmentView())
        self.add_view(CandidateTicketView())
        self.add_view(StaffApplicationView())
        self.add_view(RulesView())
        try:
            synced = await self.tree.sync(guild=GUILD_REF)
            log.info("CTK V2 | comandos sincronizados: %s", ", ".join(c.name for c in synced))
        except Exception:
            log.exception("Falha ao sincronizar comandos")

    async def restore_persistent_messages(self):
        """Reaplica as vistas atuais às mensagens antigas e regista-as após reinícios."""
        guild = self.get_guild(GUILD_ID)
        if guild is None:
            try:
                guild = await self.fetch_guild(GUILD_ID)
            except discord.HTTPException:
                log.exception("Não foi possível obter o servidor para recuperar botões")
                return

        restored_candidate = 0
        restored_availability = 0
        restored_decisions = 0
        category = discord.utils.get(guild.categories, name=CAT_TICKETS)

        # 1) Atualizar mensagens antigas de aprovação nos tickets dos candidatos.
        if category:
            for channel in category.text_channels:
                try:
                    async for message in channel.history(limit=150):
                        if message.author.id != self.user.id:
                            continue
                        content = (message.content or "").casefold()
                        is_approval = (
                            "candidatura foi aprovada" in content
                            and ("disponibilidade" in content or "entrevista" in content)
                        )
                        if is_approval:
                            # Editar a mensagem substitui os custom_id antigos pelos atuais.
                            view = CandidateTicketView()
                            await message.edit(view=view)
                            restored_candidate += 1
                except discord.HTTPException:
                    log.exception("Falha ao atualizar botões de candidato no canal %s", channel.id)

        # 2) Atualizar mensagens antigas de disponibilidade no canal da Direção.
        staff = await find_text(guild, CH_STAFF_CANDIDATES)
        if staff:
            try:
                async for message in staff.history(limit=1000):
                    if message.author.id != self.user.id:
                        continue
                    if "Pedido de disponibilidade para entrevista" in (message.content or ""):
                        tid = ticket_id_from_message(message)
                        if tid and isinstance(guild.get_channel(tid), discord.TextChannel):
                            view = AvailabilityStaffView(tid)
                            # Essencial: trocar também os componentes antigos da mensagem.
                            await message.edit(view=view)
                            self.add_view(view, message_id=message.id)
                            restored_availability += 1
            except discord.HTTPException:
                log.exception("Falha a recuperar botões de disponibilidade")

        # 3) Atualizar e registar botões de confirmação de data nos tickets existentes.
        if category:
            for channel in category.text_channels:
                try:
                    async for message in channel.history(limit=150):
                        if message.author.id != self.user.id:
                            continue
                        if "ENTREVISTA AGENDADA — CT KRAOS" in (message.content or ""):
                            view = CandidateDecisionView(channel.id)
                            await message.edit(view=view)
                            self.add_view(view, message_id=message.id)
                            restored_decisions += 1
                except discord.HTTPException:
                    log.exception("Falha ao recuperar confirmações no canal %s", channel.id)

        log.info(
            "CTK V2 | botões atualizados: candidato=%s disponibilidade=%s confirmações=%s",
            restored_candidate, restored_availability, restored_decisions
        )


bot = CTKraosBot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    log.info("CTK V2 ONLINE | %s (%s)", bot.user, bot.user.id)
    if not getattr(bot, "_restored_views", False):
        await bot.restore_persistent_messages()
        bot._restored_views = True


# ── Comandos ──────────────────────────────────────────────────────────────────
@bot.tree.command(name="configurar", description="Cria os cargos e canais oficiais CT KRAOS", guild=GUILD_REF)
@app_commands.checks.has_permissions(administrator=True)
async def configurar(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    roles = {}
    for name in ROLE_NAMES:
        role = get_role(guild, name)
        if role is None:
            role = await guild.create_role(name=name, reason="Configuração CT KRAOS")
        roles[name] = role
    specs = {
        CAT_RECRUIT: [("text", CH_APPLY), ("text", CH_INTERVIEW_INFO)],
        CAT_INTEGRATION: [("text", CH_RULES), ("text", CH_RULES_ACCEPT)],
        CAT_TEAM: [("text", "📢・informações-do-clube"), ("text", "👥・plantel"),
                   ("text", "💬・chat-da-equipa"), ("text", "❓・dúvidas"),
                   ("text", "📅・calendário-e-treinos"), ("text", "📣・convocatórias"),
                   ("text", "🏆・competições-e-resultados"), ("voice", "🎮・sala-de-treino"),
                   ("voice", "🔊・sala-de-jogo")],
        CAT_STAFF: [("text", "🛡️・chat-da-direção"), ("text", "📋・reuniões"),
                    ("text", "⚖️・decisões"), ("text", "📈・avaliação-de-jogadores"),
                    ("text", CH_STAFF_CANDIDATES), ("text", "👥・gestão-do-plantel"),
                    ("voice", "🎙️・sala-da-staff")],
        CAT_TICKETS: [],
    }
    for cat_name, channels in specs.items():
        cat = await find_category(guild, cat_name)
        for kind, name in channels:
            existing = discord.utils.get(guild.channels, name=name)
            if existing:
                continue
            if kind == "voice":
                await guild.create_voice_channel(name, category=cat)
            else:
                await guild.create_text_channel(name, category=cat)
    await interaction.followup.send("Estrutura CT KRAOS criada. Não foram apagados canais existentes.", ephemeral=True)


@bot.tree.command(name="publicar_paineis", description="Publica os painéis de candidatura e regulamento", guild=GUILD_REF)
@app_commands.checks.has_permissions(administrator=True)
async def publicar_paineis(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    recruitment = await find_text(guild, CH_APPLY)
    rules = await find_text(guild, CH_RULES)
    accept = await find_text(guild, CH_RULES_ACCEPT)
    if not recruitment or not rules or not accept:
        return await interaction.followup.send("Faltam canais. Executa primeiro /configurar.", ephemeral=True)
    async def upsert(channel, marker, content, view=None):
        async for message in channel.history(limit=50):
            if message.author.id == bot.user.id and marker in (message.content or ""):
                await message.edit(content=content, view=view)
                return
        await channel.send(content, view=view)
    await upsert(recruitment, "[CTK_V2_RECRUIT]", "[CTK_V2_RECRUIT]\n⚽ **CT KRAOS — RECRUTAMENTO OFICIAL**\nPreenche a candidatura para a Direção analisar.", RecruitmentView())
    await upsert(rules, "[CTK_V2_RULES]", "[CTK_V2_RULES]\n" + REGULAMENTO)
    await upsert(accept, "[CTK_V2_RULES_ACCEPT]", "Depois de leres o regulamento, confirma a tua aceitação.", RulesView())
    await interaction.followup.send("Painéis publicados/atualizados.", ephemeral=True)


@bot.tree.command(name="recuperar_entrevistas", description="Recupera os botões dos pedidos antigos", guild=GUILD_REF)
async def recuperar_entrevistas(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        return await send_ephemeral(interaction, "Só a Direção pode executar esta ação.")
    await interaction.response.defer(ephemeral=True, thinking=True)
    staff = await find_text(interaction.guild, CH_STAFF_CANDIDATES)
    if not staff:
        return await interaction.followup.send("Não encontrei o canal de avaliação.", ephemeral=True)
    count = 0
    async for message in staff.history(limit=1000):
        if message.author.id == bot.user.id and "Pedido de disponibilidade para entrevista" in (message.content or ""):
            tid = ticket_id_from_message(message)
            if tid and isinstance(interaction.guild.get_channel(tid), discord.TextChannel):
                view = AvailabilityStaffView(tid)
                await message.edit(view=view)
                bot.add_view(view, message_id=message.id)
                count += 1
    await interaction.followup.send(f"Recuperação concluída: {count} pedidos de disponibilidade ativados.", ephemeral=True)


@bot.tree.command(name="fechar_ticket", description="Fecha o canal privado atual", guild=GUILD_REF)
async def fechar_ticket(interaction: discord.Interaction):
    channel = interaction.channel
    if not is_staff(interaction.user):
        return await send_ephemeral(interaction, "Só a Direção pode fechar tickets.")
    if not isinstance(channel, discord.TextChannel) or not channel.category or channel.category.name != CAT_TICKETS:
        return await send_ephemeral(interaction, "Este comando só funciona num ticket privado.")
    await interaction.response.send_message("Ticket fechado pela Direção. O canal será eliminado em 5 segundos.")
    import asyncio
    await asyncio.sleep(5)
    await channel.delete(reason=f"Ticket fechado por {interaction.user}")


@bot.tree.command(name="estado_bot", description="Verifica o estado do bot e os canais principais", guild=GUILD_REF)
async def estado_bot(interaction: discord.Interaction):
    if not is_staff(interaction.user):
        return await send_ephemeral(interaction, "Só a Direção pode consultar este estado.")
    guild = interaction.guild
    required = [CH_APPLY, CH_RULES, CH_RULES_ACCEPT, CH_STAFF_CANDIDATES]
    missing = [name for name in required if not discord.utils.get(guild.text_channels, name=name)]
    await send_ephemeral(interaction, "🟢 Bot ligado.\nCanais em falta: " + (", ".join(missing) if missing else "nenhum"))


@configurar.error
@publicar_paineis.error
async def admin_errors(interaction: discord.Interaction, error):
    log.exception("Erro num comando administrativo", exc_info=error)
    await send_ephemeral(interaction, f"Não foi possível concluir o comando: {type(error).__name__}. Consulta os logs do Render.")


bot.run(TOKEN)
