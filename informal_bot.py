import discord
from discord.ext import commands, tasks
from discord.ui import Button, View, Select
import os
from datetime import datetime, timezone

# ─── Config ───────────────────────────────────────────────────────────────────
TOKEN        = os.environ["DISCORD_TOKEN"]
CHANNEL_ID   = 1034203281116901416
MAX_SLOTS    = 10
# ──────────────────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

# Aktif katılımcı listesi  { user_id: (mention_str, display_name) }
participants: dict[int, tuple[str, str]] = {}

# Gönderilen mesajın referansı
signup_message: discord.Message | None = None


# ─── Embed oluşturucu ─────────────────────────────────────────────────────────
def build_embed() -> discord.Embed:
    embed = discord.Embed(
        title="🕐 Informal Signup",
        color=discord.Color.dark_embed(),
    )
    embed.description = (
        "Click the **Join** button for join informal.\n"
        "Click the **Leave** button for leave the list.\n\n"
        "@everyone Anyone who attends the event without signup will receive a strike."
    )

    count = len(participants)
    if count == 0:
        lines = "*No participants yet.*"
    else:
        lines = "\n".join(
            f"{i}. {mention} | {uid}"
            for i, (uid, (mention, _)) in enumerate(participants.items(), 1)
        )

    embed.add_field(
        name=f"Participants ({count}/{MAX_SLOTS})",
        value=lines,
        inline=False,
    )
    return embed


# ─── Pass (yer devretme) View ─────────────────────────────────────────────────
class PassSelect(Select):
    def __init__(self, passer_id: int, guild: discord.Guild):
        self.passer_id = passer_id
        # Listede olmayan sunucu üyelerini seçenek olarak göster
        options = []
        for member in guild.members:
            if not member.bot and member.id not in participants and member.id != passer_id:
                options.append(
                    discord.SelectOption(
                        label=member.display_name,
                        value=str(member.id),
                    )
                )
                if len(options) == 25:   # Discord limiti
                    break

        if not options:
            options = [discord.SelectOption(label="No eligible members", value="none")]

        super().__init__(
            placeholder="Select a member to pass your slot to…",
            options=options,
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.send_message(
                "There are no eligible members to pass your slot to.", ephemeral=True
            )
            return

        target_id = int(self.values[0])
        target = interaction.guild.get_member(target_id)
        if target is None:
            await interaction.response.send_message("Member not found.", ephemeral=True)
            return

        # Devret
        participants.pop(self.passer_id)
        participants[target_id] = (target.mention, target.display_name)

        await update_signup_message(interaction)
        await interaction.response.send_message(
            f"✅ You have passed your slot to {target.mention}.", ephemeral=True
        )
        self.view.stop()


class PassView(View):
    def __init__(self, passer_id: int, guild: discord.Guild):
        super().__init__(timeout=60)
        self.add_item(PassSelect(passer_id, guild))


# ─── Ana View (Join / Leave / Pass) ──────────────────────────────────────────
class SignupView(View):
    def __init__(self):
        super().__init__(timeout=None)   # Kalıcı view

    # ── Join ──────────────────────────────────────────────────────────────────
    @discord.ui.button(
        label="Join",
        style=discord.ButtonStyle.success,   # Yeşil
        custom_id="informal_join",
    )
    async def join(self, interaction: discord.Interaction, button: Button):
        uid = interaction.user.id

        if uid in participants:
            await interaction.response.send_message(
                "You are already in informal list.", ephemeral=True
            )
            return

        if len(participants) >= MAX_SLOTS:
            await interaction.response.send_message(
                "Informal list is full.", ephemeral=True
            )
            return

        participants[uid] = (interaction.user.mention, interaction.user.display_name)
        await update_signup_message(interaction)
        await interaction.response.send_message(
            "✅ You have been added to the list!", ephemeral=True
        )

    # ── Leave ─────────────────────────────────────────────────────────────────
    @discord.ui.button(
        label="Leave",
        style=discord.ButtonStyle.danger,    # Kırmızı
        custom_id="informal_leave",
    )
    async def leave(self, interaction: discord.Interaction, button: Button):
        uid = interaction.user.id

        if uid not in participants:
            await interaction.response.send_message(
                "You're not on the list anyway.", ephemeral=True
            )
            return

        participants.pop(uid)
        await update_signup_message(interaction)
        await interaction.response.send_message(
            "✅ You have been removed from the list.", ephemeral=True
        )

    # ── Pass ──────────────────────────────────────────────────────────────────
    @discord.ui.button(
        label="Pass",
        style=discord.ButtonStyle.primary,   # Mavi
        custom_id="informal_pass",
    )
    async def pass_slot(self, interaction: discord.Interaction, button: Button):
        uid = interaction.user.id

        if uid not in participants:
            await interaction.response.send_message(
                "You are not on the list, so you cannot pass your slot.", ephemeral=True
            )
            return

        view = PassView(uid, interaction.guild)
        await interaction.response.send_message(
            "Who would you like to pass your slot to?", view=view, ephemeral=True
        )


# ─── Signup mesajını güncelle ─────────────────────────────────────────────────
async def update_signup_message(interaction: discord.Interaction):
    global signup_message
    if signup_message:
        await signup_message.edit(embed=build_embed(), view=SignupView())


# ─── Her saatin :30'unda yeni signup gönder ──────────────────────────────────
@tasks.loop(minutes=1)
async def check_half_hour():
    now = datetime.now(timezone.utc)
    if now.minute != 30:
        return

    channel = bot.get_channel(CHANNEL_ID)
    if channel is None:
        return

    await send_signup(channel)


# ─── Signup mesajı gönder (hem test hem de zamanlı görev tarafından kullanılır) ─
async def send_signup(channel: discord.TextChannel):
    global signup_message, participants

    if signup_message:
        try:
            await signup_message.delete()
        except discord.NotFound:
            pass

    participants = {}
    signup_message = await channel.send(
        "@everyone",
        embed=build_embed(),
        view=SignupView(),
    )


# ─── Bot hazır ───────────────────────────────────────────────────────────────
@bot.event
async def on_ready():
    print(f"✅ Bot online: {bot.user} ({bot.user.id})")
    bot.add_view(SignupView())

    # ── Başlangıç test mesajı ──────────────────────────────────────────────
    channel = bot.get_channel(CHANNEL_ID)
    if channel:
        await send_signup(channel)
        print(f"📨 Test signup message sent → #{channel.name}")
    else:
        print("⚠️  Channel not found, please check your CHANNEL_ID.")

    check_half_hour.start()


bot.run(TOKEN)
