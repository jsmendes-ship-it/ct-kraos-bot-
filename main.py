# CT KRAOS BOT — implementação reestruturada
# Python 3.10+ | discord.py 2.x
# Variáveis Render: DISCORD_BOT_TOKEN e GUILD_ID

import asyncio
import os
import re
import logging
import discord
from discord import app_commands
from discord.ext import commands

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('ct-kraos')

TOKEN = os.getenv('DISCORD_BOT_TOKEN', '').strip()
try:
    GUILD_ID = int(os.getenv('GUILD_ID', '').strip())
except (TypeError, ValueError):
    raise RuntimeError('A variável GUILD_ID tem de conter o ID numérico do servidor Discord.')
if not TOKEN:
    raise RuntimeError('Falta a variável DISCORD_BOT_TOKEN no Render.')

GUILD_REF = discord.Object(id=GUILD_ID)
CAT_TICKETS = '05 — ENTREVISTAS PRIVADAS'
STAFF_CHANNEL = '📝・avaliação-de-candidatos'
ROLE_STAFF = ['👑 Presidente', '⚽ Diretor Desportivo', '🧠 Treinador Principal', '🧩 Treinador Adjunto']
ROLE_TEAM = ROLE_STAFF + ['🎖️ Capitão', '⚽ Jogador CT KRAOS']
ROLE_CANDIDATE = '📝 Candidato'
ROLE_INTEGRATION = '📜 Em Integração'
ROLE_PLAYER = '⚽ Jogador CT KRAOS'

RULES = (
    '📜 **REGULAMENTO OFICIAL — CT KRAOS**\n\n'
    '1. Respeitar todos os membros, adversários e equipa técnica.\n'
    '2. Não são permitidos insultos, discriminação, ameaças, assédio ou toxicidade.\n'
    '3. Cumprir horários, convocatórias e decisões desportivas da equipa técnica.\n'
    '4. Comunicar antecipadamente faltas e indisponibilidades.\n'
    '5. Jogar em equipa, respeitar posições, táticas e instruções do treinador.\n'
    '6. Não divulgar conversas, estratégias ou informação privada do clube.\n'
    '7. A direção pode aplicar medidas proporcionais em caso de incumprimento.\n\n'
    'Lê o regulamento e confirma a aceitação no canal indicado.'
)

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True

class CTKraosBot(commands.Bot):
    async def setup_hook(self):
        # Views com custom_id fixo: botões antigos continuam ativos após reinícios.
        self.add_view(RecruitmentView())
        self.add_view(RulesView())
        self.add_view(CandidateTicketView())
        self.add_view(ApplicationReviewView())
        # Os botões de disponibilidade são encaminhados pelo evento on_interaction,
        # para não dependerem do registo de Views antigas após reinícios.
        log.info('ROUTER DE DISPONIBILIDADE ATIVO: ctk:availability_confirm')
        self.add_view(InterviewResponseView())
        try:
            synced = await self.tree.sync(guild=GUILD_REF)
            log.info('COMANDOS SINCRONIZADOS: %s | %s', len(synced), ', '.join(c.name for c in synced))
        except Exception:
            log.exception('Falha ao sincronizar comandos')

bot = CTKraosBot(command_prefix='!', intents=intents)

# ---------- Helpers ----------
def is_staff(member):
    return isinstance(member, discord.Member) and (
        member.guild_permissions.administrator or any(r.name in ROLE_STAFF for r in member.roles)
    )

def get_role(guild, name):
    return discord.utils.get(guild.roles, name=name)

def get_text(guild, name):
    return discord.utils.get(guild.text_channels, name=name)

def safe_channel_name(value):
    value = re.sub(r'[^a-z0-9-]+', '-', value.lower())
    return re.sub(r'-+', '-', value).strip('-')[:40] or 'candidato'

async def ensure_role(guild, name):
    role = get_role(guild, name)
    if role is None and name == ROLE_PLAYER:
        old = get_role(guild, '⚽ Jogador CTKRAOS')
        if old:
            role = await old.edit(name=name, reason='Uniformização do cargo CT KRAOS')
    return role or await guild.create_role(name=name, reason='Configuração CT KRAOS')

async def ensure_category(guild, name, overwrites=None):
    cat = discord.utils.get(guild.categories, name=name)
    if cat is None:
        return await guild.create_category(name, overwrites=overwrites or {})
    if overwrites is not None:
        await cat.edit(overwrites=overwrites)
    return cat

async def set_roles(member, add=None, remove=()):
    if add:
        role = get_role(member.guild, add)
        if role and role not in member.roles:
            await member.add_roles(role, reason='Progressão de recrutamento CT KRAOS')
    old = [r for r in member.roles if r.name in remove]
    if old:
        await member.remove_roles(*old, reason='Progressão de recrutamento CT KRAOS')

async def get_or_create_voice(guild, ticket, candidate):
    category = discord.utils.get(guild.categories, name=CAT_TICKETS)
    if category is None:
        category = await ensure_category(guild, CAT_TICKETS)
    voice_name = f'entrevista-{safe_channel_name(candidate.name)}'
    existing = discord.utils.get(category.voice_channels, name=voice_name)
    if existing:
        return existing
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False),
        candidate: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True, manage_channels=True),
    }
    for role_name in ROLE_STAFF:
        role = get_role(guild, role_name)
        if role:
            overwrites[role] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)
    return await guild.create_voice_channel(voice_name, category=category, overwrites=overwrites,
                                            reason=f'Sala de entrevista para {candidate}')

def resolve_ticket(guild, message):
    # Mensagem de disponibilidade contém sempre a menção textual ao canal privado.
    match = re.search(r'Canal privado:\s*<#(\d+)>', message.content or '')
    if match:
        channel = guild.get_channel(int(match.group(1)))
        if isinstance(channel, discord.TextChannel):
            return channel
    return None

async def respond_error(interaction, message):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        log.exception('Não foi possível responder à interação')

# ---------- Modals ----------
class ApplicationModal(discord.ui.Modal, title='Candidatura — CT KRAOS'):
    player_name = discord.ui.TextInput(label='Nome do jogador', max_length=80)
    ea_id = discord.ui.TextInput(label='ID EA', max_length=80)
    age = discord.ui.TextInput(label='Idade', placeholder='Indica a tua idade', max_length=3)
    position = discord.ui.TextInput(label='Posição principal', max_length=50)
    secondary = discord.ui.TextInput(label='Posições secundárias', max_length=100, required=False)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if guild is None:
            return await interaction.followup.send('Este formulário só funciona no servidor.', ephemeral=True)
        try:
            category = discord.utils.get(guild.categories, name=CAT_TICKETS) or await ensure_category(guild, CAT_TICKETS)
            candidate = interaction.user
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                candidate: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            }
            if guild.me:
                overwrites[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, manage_channels=True)
            for role_name in ROLE_STAFF:
                role = get_role(guild, role_name)
                if role:
                    overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            ticket = await guild.create_text_channel(
                f'candidatura-{safe_channel_name(candidate.name)}', category=category,
                overwrites=overwrites, topic=f'CTK_CANDIDATE_ID={candidate.id}; candidatura de {candidate}'
            )
            if candidate.id != guild.owner_id:
                await set_roles(candidate, add=ROLE_CANDIDATE)
            embed = discord.Embed(title='Candidatura para avaliação — CT KRAOS', color=discord.Color.gold())
            embed.description = (
                f'Candidato: {candidate.mention}\nNome: **{self.player_name.value}** | ID EA: **{self.ea_id.value}**\n'
                f'Idade: **{self.age.value}** | Posição: **{self.position.value}**\n'
                f'Secundárias: **{self.secondary.value or "Não indicado"}**\n'
                f'[Abrir canal privado da candidatura]({ticket.jump_url})'
            )
            embed.set_footer(text=f'ticket_id={ticket.id}')
            await ticket.send(f'{candidate.mention} A tua candidatura foi recebida. A Direção irá analisá-la.')
            staff_channel = get_text(guild, STAFF_CHANNEL)
            if staff_channel:
                await staff_channel.send(embed=embed, view=ApplicationReviewView())
            await interaction.followup.send(f'Candidatura enviada. A Direção continuará o processo em {ticket.mention}.', ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send('O bot não tem permissões para criar o canal ou atribuir cargos. Verifica as permissões e a hierarquia.', ephemeral=True)
        except Exception:
            log.exception('Erro ao receber candidatura')
            await interaction.followup.send('Ocorreu um erro ao criar a candidatura. A Direção deve verificar os logs.', ephemeral=True)

class AvailabilityModal(discord.ui.Modal, title='Disponibilidade para entrevista'):
    availability = discord.ui.TextInput(label='Dias e horários disponíveis', style=discord.TextStyle.paragraph,
                                        max_length=400, placeholder='Ex.: terça depois das 20h; quinta entre 19h e 22h')
    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            staff_channel = get_text(interaction.guild, STAFF_CHANNEL)
            if staff_channel is None:
                return await interaction.followup.send('Não encontrei o canal de avaliação de candidatos.', ephemeral=True)
            await staff_channel.send(
                f'📅 **Pedido de disponibilidade para entrevista**\nCandidato: {interaction.user.mention}\n'
                f'Canal privado: {interaction.channel.mention}\nDisponibilidade: {self.availability.value}',
                view=AvailabilityReviewView()
            )
            await interaction.channel.send(f'📅 {interaction.user.mention}, recebemos a tua disponibilidade. A Direção irá propor uma data e hora neste canal.')
            await interaction.followup.send('Disponibilidade enviada à Direção.', ephemeral=True)
        except Exception:
            log.exception('Erro ao enviar disponibilidade')
            await interaction.followup.send('Não foi possível enviar a disponibilidade. A Direção foi informada nos logs.', ephemeral=True)

class ScheduleModal(discord.ui.Modal, title='Marcar entrevista'):
    date = discord.ui.TextInput(label='Data', placeholder='Ex.: 12/12/2026', max_length=30)
    time = discord.ui.TextInput(label='Hora (Portugal continental)', placeholder='Ex.: 21:00', max_length=20)
    place = discord.ui.TextInput(label='Local / plataforma', default='Sala de voz privada CT KRAOS', max_length=100)
    def __init__(self, ticket_id):
        super().__init__()
        self.ticket_id = ticket_id
    async def on_submit(self, interaction):
        # Defer imediatamente: criação de canal pode demorar mais de 3 segundos.
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            guild = interaction.guild
            ticket = guild.get_channel(self.ticket_id) if guild else None
            if not isinstance(ticket, discord.TextChannel):
                return await interaction.followup.send('Não encontrei o canal privado desta candidatura.', ephemeral=True)
            # Compatibilidade com tickets criados pelas versões anteriores do bot.
            topic = ticket.topic or ''
            candidate_id_match = re.search(r'CTK_CANDIDATE_ID=(\d+)', topic)
            if candidate_id_match is None:
                candidate_id_match = re.search(r'\bID (\d+)\b', topic)
            candidate_id = int(candidate_id_match.group(1)) if candidate_id_match else None
            candidate = guild.get_member(candidate_id) if candidate_id else None
            if candidate is None and candidate_id:
                try:
                    candidate = await guild.fetch_member(candidate_id)
                except discord.NotFound:
                    candidate = None
            if candidate is None:
                return await interaction.followup.send('Não consegui identificar o candidato neste ticket.', ephemeral=True)
            voice = await get_or_create_voice(guild, ticket, candidate)
            await ticket.send(
                f'📅 **PROPOSTA DE ENTREVISTA — CT KRAOS**\nCandidato: {candidate.mention}\n'
                f'**Data:** {self.date.value}\n**Hora:** {self.time.value}\n**Local:** {self.place.value}\n'
                f'**Sala de voz:** {voice.mention}\n\n'
                'Confirma se aceitas esta data ou pede outra data nos botões abaixo.',
                view=InterviewResponseView()
            )
            staff_channel = get_text(guild, STAFF_CHANNEL)
            if staff_channel:
                await staff_channel.send(f'📨 Proposta enviada a {candidate.mention}: **{self.date.value} às {self.time.value}**. Sala: {voice.mention}.')
            await interaction.followup.send('Proposta enviada ao candidato e sala de voz criada.', ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send('Faltam permissões para criar a sala de voz ou enviar a proposta.', ephemeral=True)
        except Exception:
            log.exception('Erro ao marcar entrevista')
            await interaction.followup.send('Não foi possível concluir a marcação. Consulta os logs do Render.', ephemeral=True)

# ---------- Persistent views ----------
class RecruitmentView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label='Preencher candidatura', style=discord.ButtonStyle.success, emoji='📝', custom_id='ctk:apply')
    async def apply(self, interaction, button):
        await interaction.response.send_modal(ApplicationModal())

class CandidateTicketView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label='Marcar entrevista', style=discord.ButtonStyle.primary, emoji='📅', custom_id='ctk:request_interview')
    async def schedule(self, interaction, button):
        # Enviar modal é a primeira operação da interação: não fazer I/O antes.
        await interaction.response.send_modal(AvailabilityModal())

class ApplicationReviewView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    def ticket_id(self, interaction):
        if interaction.message and interaction.message.embeds:
            footer = interaction.message.embeds[0].footer.text or ''
            m = re.search(r'ticket_id=(\d+)', footer)
            return int(m.group(1)) if m else None
        return None
    @discord.ui.button(label='Aprovar candidatura', style=discord.ButtonStyle.success, custom_id='ctk:approve')
    async def approve(self, interaction, button):
        if not is_staff(interaction.user):
            return await interaction.response.send_message('Só a Direção pode aprovar candidaturas.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            ticket = interaction.guild.get_channel(self.ticket_id(interaction)) if self.ticket_id(interaction) else None
            if not isinstance(ticket, discord.TextChannel):
                return await interaction.followup.send('Não encontrei o ticket.', ephemeral=True)
            m = re.search(r'CTK_CANDIDATE_ID=(\d+)', ticket.topic or '')
            candidate = interaction.guild.get_member(int(m.group(1))) if m else None
            if candidate and candidate.id != interaction.guild.owner_id:
                await set_roles(candidate, add=ROLE_INTEGRATION, remove=(ROLE_CANDIDATE,))
            await ticket.send('✅ **A tua candidatura foi aprovada!**\nUsa o botão abaixo para indicar a tua disponibilidade para entrevista.', view=CandidateTicketView())
            await interaction.message.edit(content=f'✅ Candidatura aprovada por {interaction.user.mention}.', view=None)
            await interaction.followup.send('Candidatura aprovada. O candidato já pode indicar a disponibilidade.', ephemeral=True)
        except Exception:
            log.exception('Erro ao aprovar candidatura')
            await interaction.followup.send('Erro ao aprovar candidatura. Consulta os logs.', ephemeral=True)
    @discord.ui.button(label='Rejeitar candidatura', style=discord.ButtonStyle.danger, custom_id='ctk:reject')
    async def reject(self, interaction, button):
        if not is_staff(interaction.user):
            return await interaction.response.send_message('Só a Direção pode rejeitar candidaturas.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            tid = self.ticket_id(interaction)
            ticket = interaction.guild.get_channel(tid) if tid else None
            if isinstance(ticket, discord.TextChannel):
                await ticket.send('A Direção decidiu não avançar com a tua candidatura. Obrigado pelo interesse na CT KRAOS.')
            await interaction.message.edit(content=f'❌ Candidatura rejeitada por {interaction.user.mention}.', embed=None, view=None)
            await interaction.followup.send('Candidatura rejeitada.', ephemeral=True)
        except Exception:
            log.exception('Erro ao rejeitar candidatura')
            await interaction.followup.send('Erro ao rejeitar candidatura. Consulta os logs.', ephemeral=True)

class AvailabilityReviewView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Marcar entrevista', style=discord.ButtonStyle.primary,
                       emoji='📅', custom_id='ctk:availability_confirm')
    async def schedule(self, interaction, button):
        # A resposta é feita pelo router on_interaction abaixo. Este callback
        # fica intencionalmente sem resposta para evitar duas respostas à mesma
        # interação quando a View existe em memória e quando a mensagem é antiga.
        log.debug('AvailabilityReviewView dispatch recebido: %s', interaction.id)
        return

class InterviewResponseView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    async def _candidate_only(self, interaction):
        topic = interaction.channel.topic or ''
        m = re.search(r'CTK_CANDIDATE_ID=(\d+)', topic)
        if not m:
            m = re.search(r'\bID (\d+)\b', topic)
        return bool(m and int(m.group(1)) == interaction.user.id)
    @discord.ui.button(label='ACEITAR ENTREVISTA', style=discord.ButtonStyle.success, emoji='✅', custom_id='ctk:interview_accept')
    async def accept(self, interaction, button):
        if not await self._candidate_only(interaction):
            return await interaction.response.send_message('Só o candidato pode responder a esta proposta.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await interaction.message.edit(content=(interaction.message.content or '') + '\n\n✅ **Candidato confirmou a entrevista.**', view=None)
            staff = get_text(interaction.guild, STAFF_CHANNEL)
            if staff:
                await staff.send(f'✅ {interaction.user.mention} **ACEITOU** a proposta de entrevista em {interaction.channel.mention}.')
            await interaction.followup.send('Entrevista aceite. A Direção foi informada.', ephemeral=True)
        except Exception:
            log.exception('Erro ao aceitar entrevista')
            await interaction.followup.send('Não foi possível registar a confirmação. Avisa a Direção.', ephemeral=True)
    @discord.ui.button(label='PEDIR OUTRA DATA', style=discord.ButtonStyle.danger, emoji='🔄', custom_id='ctk:interview_reschedule')
    async def reschedule(self, interaction, button):
        if not await self._candidate_only(interaction):
            return await interaction.response.send_message('Só o candidato pode responder a esta proposta.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await interaction.message.edit(content=(interaction.message.content or '') + '\n\n🔄 **Candidato pediu outra data.**', view=None)
            staff = get_text(interaction.guild, STAFF_CHANNEL)
            if staff:
                await staff.send(f'🔄 {interaction.user.mention} **PEDIU OUTRA DATA** para a entrevista em {interaction.channel.mention}.')
            await interaction.followup.send('Pedido enviado à Direção.', ephemeral=True)
        except Exception:
            log.exception('Erro ao pedir nova data')
            await interaction.followup.send('Não foi possível registar o pedido. Avisa a Direção.', ephemeral=True)

class RulesView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label='ACEITO O REGULAMENTO', style=discord.ButtonStyle.success, emoji='✅', custom_id='ctk:accept_rules')
    async def accept(self, interaction, button):
        member = interaction.user
        if not isinstance(member, discord.Member) or get_role(member.guild, ROLE_INTEGRATION) not in member.roles:
            return await interaction.response.send_message('Este passo só está disponível a membros em integração.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await set_roles(member, add=ROLE_PLAYER, remove=(ROLE_INTEGRATION, ROLE_CANDIDATE))
            await interaction.followup.send('✅ Regulamento aceite. Bem-vindo ao plantel CT KRAOS!', ephemeral=True)
        except Exception:
            log.exception('Erro ao atribuir cargo de jogador')
            await interaction.followup.send('Não consegui atribuir o cargo. A Direção deve verificar a hierarquia dos cargos.', ephemeral=True)

# ---------- Commands ----------
@bot.tree.command(name='configurar', description='Cria/atualiza a estrutura do servidor CT KRAOS', guild=GUILD_REF)
@app_commands.checks.has_permissions(administrator=True)
async def configurar(interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild
    try:
        roles = {}
        for name in [ '👑 Presidente', '⚽ Diretor Desportivo', '🧠 Treinador Principal', '🧩 Treinador Adjunto', '🎖️ Capitão', ROLE_PLAYER, ROLE_INTEGRATION, ROLE_CANDIDATE ]:
            roles[name] = await ensure_role(guild, name)
        everyone = guild.default_role
        configs = {
            '01 — RECRUTAMENTO': (True, []),
            '02 — INTEGRAÇÃO': (False, ROLE_STAFF + [ROLE_INTEGRATION]),
            '03 — BALNEÁRIO': (False, ROLE_TEAM),
            '04 — DIREÇÃO': (False, ROLE_STAFF),
            CAT_TICKETS: (False, ROLE_STAFF),
        }
        categories = {}
        for name, (public, role_names) in configs.items():
            ow = {everyone: discord.PermissionOverwrite(view_channel=public)}
            for role_name in role_names:
                role = roles.get(role_name)
                if role:
                    ow[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, connect=True, speak=True)
            categories[name] = await ensure_category(guild, name, ow)
        channel_specs = {
            '01 — RECRUTAMENTO': [('text','📋・candidatura-ao-clube'),('text','🎟️・marcar-entrevista')],
            '02 — INTEGRAÇÃO': [('text','📜・regulamento-oficial'),('text','✅・aceitação-do-regulamento')],
            '03 — BALNEÁRIO': [('text','📢・informações-do-clube'),('text','👥・plantel'),('text','💬・chat-da-equipa'),('text','❓・dúvidas'),('text','📅・calendário-e-treinos'),('text','📣・convocatórias'),('text','🏆・competições-e-resultados'),('voice','🎮・sala-de-treino'),('voice','🔊・sala-de-jogo')],
            '04 — DIREÇÃO': [('text','🛡️・chat-da-direção'),('text','📋・reuniões'),('text','⚖️・decisões'),('text','📈・avaliação-de-jogadores'),('text',STAFF_CHANNEL),('text','👥・gestão-do-plantel'),('voice','🎙️・sala-da-staff')],
        }
        for cat_name, specs in channel_specs.items():
            for kind, name in specs:
                existing = discord.utils.get(guild.channels, name=name)
                if existing is None:
                    if kind == 'voice':
                        await guild.create_voice_channel(name, category=categories[cat_name])
                    else:
                        await guild.create_text_channel(name, category=categories[cat_name])
                elif existing.category_id != categories[cat_name].id:
                    await existing.edit(category=categories[cat_name], reason='Organização CT KRAOS')
        await interaction.followup.send('Estrutura CT KRAOS verificada/criada. Não foram apagados canais.', ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('O bot não tem permissões para criar cargos/canais. Verifica permissões e hierarquia.', ephemeral=True)
    except Exception:
        log.exception('Erro no comando configurar')
        await interaction.followup.send('Erro ao configurar. Consulta os logs do Render.', ephemeral=True)

@bot.tree.command(name='publicar_paineis', description='Publica os painéis de candidatura e regulamento', guild=GUILD_REF)
@app_commands.checks.has_permissions(administrator=True)
async def publicar_paineis(interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        guild = interaction.guild
        recruitment = get_text(guild, '📋・candidatura-ao-clube')
        rules = get_text(guild, '📜・regulamento-oficial')
        accept = get_text(guild, '✅・aceitação-do-regulamento')
        if not all([recruitment, rules, accept]):
            return await interaction.followup.send('Faltam canais. Executa primeiro /configurar.', ephemeral=True)
        await recruitment.send('⚽ **CT KRAOS — RECRUTAMENTO OFICIAL**\nPreenche a candidatura. A Direção analisará os dados.', view=RecruitmentView())
        await rules.send(RULES)
        await accept.send('Depois de leres o regulamento, confirma a tua aceitação aqui.', view=RulesView())
        await interaction.followup.send('Painéis publicados.', ephemeral=True)
    except Exception:
        log.exception('Erro ao publicar painéis')
        await interaction.followup.send('Erro ao publicar painéis. Consulta os logs.', ephemeral=True)

@bot.tree.command(name='recuperar_entrevistas', description='Reativa botões nos pedidos de disponibilidade antigos', guild=GUILD_REF)
async def recuperar_entrevistas(interaction):
    # Reconhecer a interação é a primeira operação: não fazer verificações,
    # leituras de canais ou outras tarefas antes da resposta inicial ao Discord.
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
    except discord.NotFound:
        log.warning('Interação /recuperar_entrevistas já expirou antes do defer; não foram alteradas mensagens.')
        return
    except discord.HTTPException:
        log.exception('Falha ao reconhecer a interação /recuperar_entrevistas')
        return
    if not is_staff(interaction.user):
        return await interaction.followup.send('Só a Direção pode executar esta ação.', ephemeral=True)
    channel = get_text(interaction.guild, STAFF_CHANNEL)
    if not channel:
        return await interaction.followup.send('Não encontrei o canal de avaliação de candidatos.', ephemeral=True)
    updated = 0
    try:
        async for message in channel.history(limit=500):
            if message.author.id != bot.user.id or 'Pedido de disponibilidade para entrevista' not in (message.content or ''):
                continue
            if not re.search(r'Canal privado:\s*<#\d+>', message.content or ''):
                continue
            # As views persistentes são registadas em setup_hook. Só editar a mensagem
            # quando o botão não tem já o custom_id esperado, evitando PATCH repetidos.
            has_expected_button = any(
                getattr(component, 'custom_id', None) == 'ctk:availability_confirm'
                for row in (message.components or [])
                for component in getattr(row, 'children', [])
            )
            if not has_expected_button:
                await message.edit(view=AvailabilityReviewView())
                updated += 1
                await asyncio.sleep(0.5)
            # O evento on_interaction trata este custom_id mesmo após reinícios.
        await interaction.followup.send(
            f'Recuperação concluída. Pedidos atualizados: **{updated}**. '
            'As vistas persistentes foram associadas às mensagens encontradas.', ephemeral=True
        )
    except Exception:
        log.exception('Erro ao recuperar entrevistas')
        await interaction.followup.send(f'Falha na recuperação depois de atualizar {updated} mensagens. Consulta os logs.', ephemeral=True)

@bot.tree.command(name='fechar_ticket', description='Fecha o ticket privado atual', guild=GUILD_REF)
async def fechar_ticket(interaction):
    channel = interaction.channel
    if not is_staff(interaction.user):
        return await interaction.response.send_message('Só a Direção pode fechar tickets.', ephemeral=True)
    if not isinstance(channel, discord.TextChannel) or not channel.category or channel.category.name != CAT_TICKETS:
        return await interaction.response.send_message('Usa este comando dentro de um ticket de candidatura.', ephemeral=True)
    await interaction.response.send_message('Ticket fechado. O canal será eliminado em 5 segundos.')
    await asyncio.sleep(5)
    await channel.delete(reason=f'Ticket fechado por {interaction.user}')

@bot.event
async def on_ready():
    log.info('BOT PRONTO: %s (%s)', bot.user, bot.user.id)
    log.info('ROUTER DE BOTÕES ATIVO: ctk:availability_confirm')


@bot.listen('on_interaction')
async def route_availability_interaction(interaction):
    """Encaminha diretamente os cliques de Marcar entrevista, incluindo mensagens antigas."""
    if interaction.type is not discord.InteractionType.component:
        return
    data = interaction.data or {}
    if data.get('custom_id') != 'ctk:availability_confirm':
        return

    # Não fazer I/O antes da primeira resposta: o modal é aberto imediatamente.
    log.info('AVAILABILITY_BUTTON_EVENT_RECEIVED | user=%s | message=%s | interaction=%s',
             getattr(interaction.user, 'id', None),
             getattr(interaction.message, 'id', None), interaction.id)
    try:
        if interaction.response.is_done():
            log.warning('AVAILABILITY_BUTTON_ALREADY_ACKNOWLEDGED | interaction=%s', interaction.id)
            return
        if interaction.guild is None or interaction.message is None:
            await interaction.response.send_message('Não consegui identificar a mensagem da entrevista.', ephemeral=True)
            return
        if not is_staff(interaction.user):
            await interaction.response.send_message('Só a Direção pode marcar entrevistas.', ephemeral=True)
            return
        ticket = resolve_ticket(interaction.guild, interaction.message)
        if ticket is None:
            await interaction.response.send_message(
                'Não consegui identificar o canal privado do candidato nesta mensagem. '
                'A Direção deve executar /recuperar_entrevistas.', ephemeral=True
            )
            return
        await interaction.response.send_modal(ScheduleModal(ticket.id))
        log.info('AVAILABILITY_MODAL_OPENED | ticket=%s | user=%s | interaction=%s',
                 ticket.id, interaction.user.id, interaction.id)
    except discord.NotFound:
        log.exception('AVAILABILITY_INTERACTION_EXPIRED | interaction=%s', interaction.id)
    except discord.HTTPException:
        log.exception('AVAILABILITY_MODAL_FAILED | interaction=%s', interaction.id)
    except Exception:
        log.exception('AVAILABILITY_ROUTER_UNEXPECTED_ERROR | interaction=%s', interaction.id)
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message('Erro ao abrir a marcação. A Direção deve consultar os logs.', ephemeral=True)
        except discord.HTTPException:
            log.exception('AVAILABILITY_ROUTER_ERROR_RESPONSE_FAILED | interaction=%s', interaction.id)


@bot.event
async def on_error(event, *args, **kwargs):
    log.exception('Erro não tratado no evento %s', event)

bot.run(TOKEN, log_handler=None)
