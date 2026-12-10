import os
import time
import discord
import json
import re
from datetime import timedelta
from discord.ext import commands
from collections import defaultdict, deque
from io import BytesIO
from pathlib import Path
from datetime import datetime


# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("TOKEN")
PANEL_CHANNEL_ID = 1579264689333084231 #salon
STAFF_ROLE_ID = 1579340323505573990
LOG_CHANNEL_ID = 1579339873922457660
VERIFICATION_ROLE_ID = 1578830999180021893
VERIFICATION_DATA_PATH = Path(__file__).parent / "verification_message.json"

BANNER_PATH = Path(__file__).parent / "banner.png"

# Catégories Discord dans lesquelles créer les tickets
TICKET_CATEGORIES = {
    "support": {
        "label": "General support",
        "description": "Need help ?",
        "emoji": "🎫",
        "category_id": 1579340005153972334
    },
    "report": {
        "label": "Report a member",
        "description": "Report a problem",
        "emoji": "🚨",
        "category_id": 1579340005153972334
    },
    "partnership": {
        "label": "Partnership",
        "description": "Submit a partnership request",
        "emoji": "🤝",
        "category_id": 1579340005153972334
    },
    "other": {
        "label": "Other request",
        "description": "Another request",
        "emoji": "📩",
        "category_id": 1579340005153972334
    }
}


# ==================================================
# INITIALISATION
# ==================================================

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

bot = commands.Bot(
    command_prefix="+",
    intents=intents
)


# ==================================================
# OUTILS
# ==================================================

def is_staff(member):

    return any(
        role.id == STAFF_ROLE_ID
        for role in member.roles
    )


def get_ticket_data(channel):

    data = {}

    if not channel.topic:
        return data

    for item in channel.topic.split("|"):

        if "=" in item:

            key, value = item.split("=", 1)
            data[key] = value

    return data


def make_ticket_topic(owner, category, claimed="none", status="open"):

    return (
        f"ticket_owner={owner}|"
        f"ticket_category={category}|"
        f"ticket_claimed={claimed}|"
        f"ticket_status={status}"
    )


async def find_existing_ticket(guild, member_id):

    for channel in guild.text_channels:

        data = get_ticket_data(channel)

        if (
            data.get("ticket_owner") == str(member_id)
            and data.get("ticket_status") == "open"
        ):
            return channel

    return None


# ==================================================
# TRANSCRIPTION
# ==================================================

async def send_transcript(channel):

    log_channel = channel.guild.get_channel(LOG_CHANNEL_ID)

    if log_channel is None:

        try:
            log_channel = await channel.guild.fetch_channel(
                LOG_CHANNEL_ID
            )
        except discord.HTTPException:
            print("Salon de logs introuvable.")
            return

    lines = []

    async for message in channel.history(
        limit=None,
        oldest_first=True
    ):

        date = message.created_at.strftime(
            "%d/%m/%Y à %H:%M:%S"
        )

        content = message.content or "[Message sans texte]"

        lines.append(
            f"[{date}] {message.author} : {content}"
        )

        for attachment in message.attachments:

            lines.append(
                f"Pièce jointe : {attachment.url}"
            )

        for embed in message.embeds:

            if embed.title:
                lines.append(f"Titre : {embed.title}")

            if embed.description:
                lines.append(f"Description : {embed.description}")

    transcript = "\n".join(lines)

    file = discord.File(
        BytesIO(transcript.encode("utf-8")),
        filename=f"{channel.name}-transcript.txt"
    )

    await log_channel.send(
        content=f"**Transcription du ticket :** {channel.name}",
        file=file
    )


# ==================================================
# BOUTON : PRENDRE EN CHARGE
# ==================================================

class ClaimButton(discord.ui.Button):

    def __init__(self):

        super().__init__(
            label="Prendre en charge",
            emoji="🙋",
            style=discord.ButtonStyle.primary,
            custom_id="ticket:claim"
        )

    async def callback(self, interaction):

        if not is_staff(interaction.user):

            return await interaction.response.send_message(
                "Cette action est réservée au staff.",
                ephemeral=True
            )

        channel = interaction.channel
        data = get_ticket_data(channel)

        if data.get("ticket_status") != "open":

            return await interaction.response.send_message(
                "Ce ticket est déjà fermé.",
                ephemeral=True
            )

        if data.get("ticket_claimed", "none") != "none":

            return await interaction.response.send_message(
                "⚠️ Ce ticket est déjà pris en charge.",
                ephemeral=True
            )

        owner = data.get("ticket_owner")
        category = data.get("ticket_category")

        await channel.edit(
            topic=make_ticket_topic(
                owner,
                category,
                claimed=interaction.user.id
            )
        )

        await interaction.response.send_message(
            f"🙋 {interaction.user.mention} prend en charge ce ticket."
        )


# ==================================================
# BOUTON : FERMER
# ==================================================

class CloseButton(discord.ui.Button):

    def __init__(self):

        super().__init__(
            label="Fermer",
            emoji="🔒",
            style=discord.ButtonStyle.secondary,
            custom_id="ticket:close"
        )

    async def callback(self, interaction):

        channel = interaction.channel
        data = get_ticket_data(channel)

        owner_id = data.get("ticket_owner")

        if data.get("ticket_status") != "open":

            return await interaction.response.send_message(
                "⚠️ Ce ticket est déjà fermé.",
                ephemeral=True
            )

        if (
            str(interaction.user.id) != owner_id
            and not is_staff(interaction.user)
        ):

            return await interaction.response.send_message(
                "Tu ne peux pas fermer ce ticket.",
                ephemeral=True
            )

        try:

            member = await channel.guild.fetch_member(
                int(owner_id)
            )

            await channel.set_permissions(
                member,
                view_channel=True,
                send_messages=False,
                read_message_history=True,
                attach_files=False
            )

        except (discord.NotFound, discord.HTTPException):

            pass

        await channel.edit(
            name=f"ferme-{channel.name}",
            topic=make_ticket_topic(
                owner_id,
                data.get("ticket_category", "other"),
                claimed=data.get("ticket_claimed", "none"),
                status="closed"
            )
        )

        await interaction.response.send_message(
            "**Ticket fermé !**\n"
            "La transcription va être enregistrée."
        )

        try:

            await send_transcript(channel)

        except discord.HTTPException as error:

            print(f"Erreur transcription : {error}")


# ==================================================
# BOUTON : SUPPRIMER
# ==================================================

class DeleteButton(discord.ui.Button):

    def __init__(self):

        super().__init__(
            label="Supprimer",
            emoji="🗑️",
            style=discord.ButtonStyle.danger,
            custom_id="ticket:delete"
        )

    async def callback(self, interaction):

        if not is_staff(interaction.user):

            return await interaction.response.send_message(
                "This action is reserved for staff",
                ephemeral=True
            )

        channel = interaction.channel
        data = get_ticket_data(channel)

        await interaction.response.send_message(
            "Suppression du ticket en cours..."
        )

        if data.get("ticket_status") == "open":

            try:
                await send_transcript(channel)
            except discord.HTTPException as error:
                print(f"Erreur transcription : {error}")

        await channel.delete(
            reason=f"Ticket supprimé par {interaction.user}"
        )


# ==================================================
# INTERFACE DE GESTION DU TICKET
# ==================================================

class TicketControls(discord.ui.LayoutView):

    def __init__(self):

        super().__init__(timeout=None)

        container = discord.ui.Container(

            discord.ui.TextDisplay(
                "# Ticket management\n\n"
                "Welcome to your support area.\n\n"
                "・ Clearly **explain** your request\n"
                "・ **Wait** for a response from **the staff**\n"
                "・ Avoid **unnecessary** messages"
            ),

            discord.ui.Separator(),

            discord.ui.TextDisplay(
                "🛠️ **Available actions**\n"
                "The staff can handle your request. "
                "or close the ticket."
            ),

            discord.ui.Separator(),

            discord.ui.ActionRow(
                ClaimButton(),
                CloseButton(),
                DeleteButton()
            )
        )

        self.add_item(container)


# ==================================================
# MENU DE SÉLECTION
# ==================================================

class TicketSelect(discord.ui.Select):

    def __init__(self):

        options = []

        for key, data in TICKET_CATEGORIES.items():

            options.append(
                discord.SelectOption(
                    label=data["label"],
                    description=data["description"],
                    emoji=data["emoji"],
                    value=key
                )
            )

        super().__init__(
            placeholder="Select a ticket category...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="ticket:category"
        )

    async def callback(self, interaction):

        guild = interaction.guild
        member = interaction.user

        selected = self.values[0]
        config = TICKET_CATEGORIES[selected]

        # Vérifier les tickets déjà ouverts

        existing = await find_existing_ticket(
            guild,
            member.id
        )

        if existing:

            return await interaction.response.send_message(
                f"⚠️ You already have a ticket : {existing.mention}",
                ephemeral=True
            )

        # Récupération des catégories et du rôle

        category = guild.get_channel(
            config["category_id"]
        )

        staff_role = guild.get_role(
            STAFF_ROLE_ID
        )

        if not isinstance(category, discord.CategoryChannel):

            return await interaction.response.send_message(
                "Catégorie Discord introuvable.",
                ephemeral=True
            )

        if staff_role is None:

            return await interaction.response.send_message(
                "Rôle staff introuvable.",
                ephemeral=True
            )

        # Permissions du ticket

        overwrites = {

            guild.default_role: discord.PermissionOverwrite(
                view_channel=False
            ),

            member: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True
            ),

            staff_role: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_messages=True,
                attach_files=True
            )
        }

        # Création du salon

        channel = await guild.create_text_channel(

            name=f"ticket-{member.name}".lower(),

            category=category,

            overwrites=overwrites,

            topic=make_ticket_topic(
                member.id,
                selected
            ),

            reason=f"Ticket opened by {member}"
        )

        # Message de bienvenue

        welcome_view = discord.ui.LayoutView(timeout=None)

        welcome_container = discord.ui.Container(

            discord.ui.TextDisplay(
                "# Your ticket has been created!\n\n"
                f"Yo {member.mention} !\n\n"
                f"**Category :** {config['label']}\n"
                "**Statut :** Open\n\n"
                "Describe your request below. "
                "A staff member will come to assist you"
            ),

            discord.ui.Separator(),

            discord.ui.TextDisplay(
                f"🛡️ **Support team:** {staff_role.mention}"
            )
        )

        welcome_view.add_item(welcome_container)

        await channel.send(
            view=welcome_view,
            allowed_mentions=discord.AllowedMentions(
                users=True,
                roles=True
            )
        )

        # Interface de gestion

        await channel.send(
            view=TicketControls()
        )

        await interaction.response.send_message(
            f"Your ticket has been created: {channel.mention}",
            ephemeral=True
        )


# ==================================================
# PANEL PRINCIPAL
# ==================================================

class TicketPanel(discord.ui.LayoutView):

    def __init__(self):

        super().__init__(timeout=None)

        select = TicketSelect()

        container = discord.ui.Container(

            discord.ui.TextDisplay(
                "# Support & Assistance\n\n"
                "Select the type of ticket you wish to open"
            ),

            discord.ui.Separator(),

            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    "attachment://banner.png",
                    description="Support & Assistance"
                )
            ),

            discord.ui.Separator(),

            discord.ui.ActionRow(
                select
            )
        )

        self.add_item(container)


# ==================================================
# VUES PERSISTANTES
# ==================================================

@bot.event
async def setup_hook():

    bot.add_view(TicketPanel())
    bot.add_view(TicketControls())


# ==================================================
# COMMANDE POUR PUBLIER LE PANEL
# ==================================================

@bot.command(name="tickets")
@commands.has_permissions(administrator=True)
async def tickets(ctx):

    channel = bot.get_channel(
        PANEL_CHANNEL_ID
    )

    if channel is None:

        try:
            channel = await bot.fetch_channel(
                PANEL_CHANNEL_ID
            )
        except discord.HTTPException:

            return await ctx.send(
                "Salon du panel introuvable."
            )

    if not BANNER_PATH.is_file():

        return await ctx.send(
            "Le fichier banner.png est introuvable."
        )

    file = discord.File(
        BANNER_PATH,
        filename="banner.png"
    )

    await channel.send(
        file=file,
        view=TicketPanel()
    )

    await ctx.send(
        "panel envoyé"
    )


# ==================================================
# ERREURS DE COMMANDES
# ==================================================

@tickets.error
async def tickets_error(ctx, error):

    if isinstance(error, commands.MissingPermissions):

        await ctx.send(
            "Tu dois être administrateur pour utiliser cette commande."
        )

    else:

        print(f"Erreur commande tickets : {error}")
        await ctx.send(
            "Une erreur est survenue."
        )


# ==================================================
# CONNEXION
# ==================================================

@bot.event
async def on_ready():

    print("================================")
    print(f"Bot connecté : {bot.user}")
    print(f"ID : {bot.user.id}")
    print("Système de tickets opérationnel")
    print("================================")


# ==================================================
# COMMANDES STAFF
# ==================================================

def staff_only():
    async def predicate(ctx):
        if not ctx.guild:
            return False

        return any(
            role.id == STAFF_ROLE_ID
            for role in ctx.author.roles
        )

    return commands.check(predicate)


# ==================================================
# +LOCK
# ==================================================

@bot.command(name="lock")
@staff_only()
async def lock(ctx):

    channel = ctx.channel
    everyone = ctx.guild.default_role
    staff_role = ctx.guild.get_role(STAFF_ROLE_ID)

    if not isinstance(channel, discord.TextChannel):
        return await ctx.send("Salon invalide.")

    if staff_role is None:
        return await ctx.send("Rôle staff introuvable.")

    await channel.set_permissions(
        everyone,
        send_messages=False,
        reason=f"Salon verrouillé par {ctx.author}"
    )

    await channel.set_permissions(
        staff_role,
        send_messages=True,
        reason="Autorisation d'écriture du staff"
    )

    await ctx.send(
        f"**Salon verrouillé !**\n"
        f"Seul le staff peut écrire dans {channel.mention}."
    )


# ==================================================
# +UNLOCK
# ==================================================

@bot.command(name="unlock")
@staff_only()
async def unlock(ctx):

    channel = ctx.channel
    everyone = ctx.guild.default_role
    staff_role = ctx.guild.get_role(STAFF_ROLE_ID)

    if not isinstance(channel, discord.TextChannel):
        return await ctx.send("Salon invalide.")

    await channel.set_permissions(
        everyone,
        send_messages=None,
        reason=f"Salon déverrouillé par {ctx.author}"
    )

    if staff_role:
        await channel.set_permissions(
            staff_role,
            send_messages=None,
            reason="..."
        )

    await ctx.send(
        f"**Salon déverrouillé !**\n"
        f"Tout le monde peut de nouveau écrire dans {channel.mention}."
    )


# ==================================================
# +RENEW
# ==================================================

@bot.command(name="renew")
@staff_only()
async def renew(ctx):

    channel = ctx.channel

    if not isinstance(channel, discord.TextChannel):
        return await ctx.send("Salon invalide.")

    try:

        new_channel = await channel.clone(
            reason=f"Salon recréé par {ctx.author}"
        )

        await new_channel.edit(
            position=channel.position,
            category=channel.category
        )

        await channel.delete(
            reason=f"Salon renouvelé par {ctx.author}"
        )

        await new_channel.send(
            f"Salon recréé par {ctx.author.mention}"
        )

    except discord.Forbidden:

        await ctx.send(
            "Je n'ai pas les permissions nécessaires pour renouveler ce salon."
        )

    except discord.HTTPException as error:

        await ctx.send(
            f"Erreur pendant le renouvellement : {error}"
        )


# ==================================================
# OUTIL DE CONVERSION DES DURÉES
# ==================================================

def parse_duration(duration):

    match = re.fullmatch(
        r"(\d+)(s|m|h|d|w)",
        duration.lower()
    )

    if not match:
        return None

    amount = int(match.group(1))
    unit = match.group(2)

    if amount <= 0:
        return None

    units = {
        "s": timedelta(seconds=amount),
        "m": timedelta(minutes=amount),
        "h": timedelta(hours=amount),
        "d": timedelta(days=amount),
        "w": timedelta(weeks=amount)
    }

    result = units[unit]

    if result > timedelta(days=28):
        return None

    return result


# ==================================================
# +MUTE
# ==================================================

@bot.command(name="mute")
@staff_only()
async def mute(
    ctx,
    member: discord.Member,
    duration: str,
    *,
    reason="Aucune raison fournie"
):

    if member.bot:
        return await ctx.send(
            "Tu ne peux pas mute un bot."
        )

    if member.id == ctx.author.id:
        return await ctx.send(
            "Tu ne peux pas te mute toi-même."
        )

    if member.id == ctx.guild.owner_id:
        return await ctx.send(
            "Impossible de mute le propriétaire du serveur."
        )

    if member.top_role >= ctx.author.top_role:
        return await ctx.send(
            "Tu ne peux pas mute un membre ayant un rôle supérieur ou égal au tien."
        )

    if member.top_role >= ctx.guild.me.top_role:
        return await ctx.send(
            "Mon rôle est trop bas pour mute ce membre."
        )

    time = parse_duration(duration)

    if time is None:
        return await ctx.send(
            "Durée invalide.\n"
            "Exemples : `10s`, `10m`, `2h`, `3d`, `1w`.\n"
            "Maximum : 28 jours."
        )

    try:

        until = discord.utils.utcnow() + time

        await member.timeout(
            until,
            reason=f"{reason} | Mute par {ctx.author}"
        )

        await ctx.send(
            f"👤 Membre : {member.mention}\n"
            f"⏱️ Durée : `{duration}`\n"
            f"📝 Raison : {reason}\n"
        )

    except discord.Forbidden:

        await ctx.send(
            "Je n'ai pas la permission de mute ce membre."
        )

    except discord.HTTPException as error:

        await ctx.send(
            f"Erreur pendant le mute : {error}"
        )


# ==================================================
# GESTION DES ERREURS STAFF
# ==================================================

@lock.error
@unlock.error
@renew.error
@mute.error
async def staff_command_error(ctx, error):

    if isinstance(error, commands.CheckFailure):

        await ctx.send(
            "Cette commande est réservée au staff"
        )

    elif isinstance(error, commands.MissingRequiredArgument):

        await ctx.send(
            "`+mute <@Membre> <Durée> [Raison facultative]`"
        )

    elif isinstance(error, commands.MemberNotFound):

        await ctx.send(
            "Membre introuvable."
        )

    else:

        print(f"Erreur commande : {error}")

        await ctx.send(
            "Une erreur est survenue"
        )

# ==================================================
# PANEL DE VÉRIFICATION
# ==================================================

class VerificationPanel(discord.ui.LayoutView):

    def __init__(self):
        super().__init__(timeout=None)

        container = discord.ui.Container(

            discord.ui.TextDisplay(
                "# Verification \n\n"
                "To access all the channels, please react to the message below to gain access to the entire server and our community."
                "notre communauté.\n\n"
            ),

            discord.ui.Separator(),

            discord.ui.MediaGallery(
                discord.MediaGalleryItem(
                    "attachment://banner.png",
                    description="Vérification du serveur"
                )
            ),

            discord.ui.Separator(),

            discord.ui.TextDisplay(
                "-# Automatic verification system"
            )
        )

        self.add_item(container)


# ==================================================
# COMMANDE +VERIF
# ==================================================

@bot.command(name="verif")
@commands.has_permissions(administrator=True)
async def verif(ctx):

    if not BANNER_PATH.is_file():
        return await ctx.send(
            "Le fichier banner.png est introuvable."
        )

    file = discord.File(
        BANNER_PATH,
        filename="banner.png"
    )

    message = await ctx.send(
        file=file,
        view=VerificationPanel()
    )

    # Sauvegarder l'identifiant pour conserver
    # le fonctionnement même après un redémarrage.

    with open(VERIFICATION_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(
            {
                "message_id": message.id,
                "channel_id": ctx.channel.id,
                "guild_id": ctx.guild.id
            },
            f
        )

    await message.add_reaction("✅")

    await ctx.send("panel de verif envoyé !")


# ==================================================
# ATTRIBUTION AUTOMATIQUE DU RÔLE
# ==================================================

@bot.event
async def on_raw_reaction_add(payload):

    if payload.user_id == bot.user.id:
        return

    if str(payload.emoji) != "✅":
        return

    if not VERIFICATION_DATA_PATH.is_file():
        return

    with open(VERIFICATION_DATA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    if payload.message_id != data["message_id"]:
        return

    if payload.guild_id != data["guild_id"]:
        return

    guild = bot.get_guild(payload.guild_id)

    if guild is None:
        return

    member = guild.get_member(payload.user_id)

    if member is None:
        try:
            member = await guild.fetch_member(payload.user_id)
        except discord.NotFound:
            return

    role = guild.get_role(VERIFICATION_ROLE_ID)

    if role is None:
        print("Rôle de vérification introuvable.")
        return

    try:

        if role not in member.roles:
            await member.add_roles(
                role,
                reason="Vérification par réaction"
            )

        channel = guild.get_channel(payload.channel_id)

        if channel is not None:
            message = await channel.fetch_message(payload.message_id)

            await message.remove_reaction("✅", member)

    except discord.Forbidden:
        print(
            "Le bot n'a pas les permissions nécessaires "
            "pour attribuer le rôle ou retirer la réaction."
        )

    except discord.HTTPException as error:
        print(f"Erreur de vérification : {error}")




# ==================================================
# ANTI-SPAM / ANTI-LIENS / ANTI-PUBLICITE V2
# ==================================================

import time
from collections import defaultdict, deque

SPAM_LIMIT = 5
SPAM_TIME = 10
WARNING_COOLDOWN = 3

message_history = defaultdict(deque)
last_warning = {}

# Détecte les liens, même dans du Markdown
LINK_PATTERN = re.compile(
    r"""(?ix)
    https?://[^\s<>()]+
    | www\.[^\s<>()]+
    | discord\.gg/[^\s<>()]+
    | discord(?:app)?\.com/invite/[^\s<>()]+
    """
)

AD_KEYWORDS = [
    "rejoins mon serveur",
    "rejoignez mon serveur",
    "venez sur mon serveur",
    "mon serveur discord",
    "serveur discord",
    "pub pour mon serveur",
    "faites un tour sur",
    "abonne-toi",
    "abonnez-vous",
    "code promo",
    "promotion exclusive",
    "recrutement discord",
    "recherche des membres",
    "venez nombreux",
    "mp moi pour rejoindre"
]


@bot.listen("on_message")
async def anti_spam_system(message):

    if message.guild is None or message.author.bot:
        return

    member = message.author
    channel = message.channel
    content = message.content.strip()
    lower_content = content.lower()

    # Ignorer le staff
    if is_staff(member):
        return

    # Ignorer les commandes du bot
    if lower_content.startswith("+"):
        return

    now = time.monotonic()

    # ==========================================
    # FONCTION AVERTISSEMENT
    # ==========================================

    async def warn(text):

        key = (message.guild.id, member.id)

        if now - last_warning.get(key, 0) < WARNING_COOLDOWN:
            return

        last_warning[key] = now

        await channel.send(
            f"⚠️ {member.mention} {text}",
            delete_after=5
        )

    # ==========================================
    # DETECTION DES LIENS
    # ==========================================

    if LINK_PATTERN.search(content):

        try:
            await message.delete()
            await warn("les liens ne sont pas autorisés ici ! 🔗")

        except discord.Forbidden:
            print("ANTI-LINK : permission de suppression manquante.")

        except discord.HTTPException as error:
            print(f"ANTI-LINK : {error}")

        return

    # ==========================================
    # DETECTION PUBLICITE
    # ==========================================

    is_ad = any(
        keyword in lower_content
        for keyword in AD_KEYWORDS
    )

    if is_ad:

        try:
            await message.delete()
            await warn("la publicité est interdite sur ce serveur ! 🚫")

        except discord.Forbidden:
            print("ANTI-PUB : permission de suppression manquante.")

        except discord.HTTPException as error:
            print(f"ANTI-PUB : {error}")

        return

    # ==========================================
    # DETECTION SPAM
    # ==========================================

    key = (message.guild.id, channel.id, member.id)

    history = message_history[key]

    # Nettoyer les anciens messages
    while history and now - history[0][0] > SPAM_TIME:
        history.popleft()

    # Ajouter le message
    history.append((now, lower_content))

    # Compter les messages identiques
    identical = sum(
        1 for timestamp, previous in history
        if previous == lower_content
    )

    # Plus de 5 messages en 10 secondes
    # Ou plus de 5 messages identiques
    if len(history) > SPAM_LIMIT or identical > SPAM_LIMIT:

        try:
            await message.delete()

            await warn("calme-toi sur le spam ! 🛑")

            print(
                f"ANTI-SPAM : {member} a spammé dans #{channel.name}"
            )

        except discord.Forbidden:
            print("ANTI-SPAM : permission de suppression manquante.")

        except discord.HTTPException as error:
            print(f"ANTI-SPAM : {error}")






# ==================================================
# LANCEMENT
# ==================================================

bot.run(TOKEN)
